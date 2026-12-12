"""Read Windows Core Audio endpoint meters, mute, volume and device roles on the Tk thread."""

import ctypes as c
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

P = c.c_void_p
ole = c.WinDLL("ole32")


def guid(text):
    return (c.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def call(obj, slot, *args):
    # Windows SDK mmdeviceapi.h and endpointvolume.h, including the 3 IUnknown slots.
    table = c.cast(obj, c.POINTER(c.POINTER(P))).contents
    types = [type(arg) if isinstance(arg, (c.c_float, c.c_int)) else P for arg in args]
    result = c.WINFUNCTYPE(c.c_long, P, *types)(table[slot])(obj, *args)
    if result < 0:
        raise OSError(f"Windows Audio 0x{result & 0xffffffff:08X}")


def release(obj):
    if obj:
        call(obj, 2)


@contextmanager
def interface(parent, slot, *args):
    ptr = P()
    call(parent, slot, *args, c.byref(ptr))
    try:
        yield ptr
    finally:
        release(ptr)


def device_id(device):
    value = P()
    call(device, 5, c.byref(value))
    try:
        return c.wstring_at(value)
    finally:
        ole.CoTaskMemFree(value)


def friendly_name(device):
    # PKEY_Device_FriendlyName / VT_LPWSTR
    key = c.create_string_buffer(uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le
                                 + (14).to_bytes(4, "little"))
    value = c.create_string_buffer(24)
    with interface(device, 4, c.c_int(0)) as store:
        call(store, 5, key, value)
        try:
            return (c.wstring_at(P.from_buffer(value, 8))
                    if c.c_ushort.from_buffer(value).value == 31 else "Windows Audio")
        finally:
            ole.PropVariantClear(value)


def activate(device, iid):
    ptr = P()
    try:
        call(device, 3, guid(iid), c.c_int(23), None, c.byref(ptr))
    except OSError:
        return None
    return ptr


@dataclass
class Endpoint:
    name: str
    capture: bool
    meter: object
    volume: object
    default: bool = False
    comms: bool = False
    level: float = 0
    percent: int | None = None
    muted: bool = False

    def sample(self):
        peak, gain, mute = c.c_float(), c.c_float(), c.c_int()
        if self.meter:
            call(self.meter, 3, c.byref(peak))
        self.level = peak.value
        if self.volume:
            call(self.volume, 9, c.byref(gain))
            call(self.volume, 15, c.byref(mute))
            self.percent, self.muted = round(gain.value * 100), bool(mute.value)

    def apply(self, percent, muted):
        if not self.volume:
            raise OSError("장치 연결을 확인하세요.")
        if percent != self.percent:
            call(self.volume, 7, c.c_float(max(0, min(100, percent)) / 100), None)
        if muted != self.muted:
            call(self.volume, 14, c.c_int(muted), None)

    def close(self):
        release(self.meter)
        release(self.volume)
        self.meter = self.volume = None


class Endpoints:
    def __init__(self):
        self.items = {}
        self.enum = P()
        self.initialized = ole.CoInitializeEx(None, 2) >= 0
        result = ole.CoCreateInstance(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 1,
                                      guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),
                                      c.byref(self.enum))
        if result < 0:
            self.close()
            raise OSError("Windows Audio")

    def default_id(self, flow, role):
        try:
            with interface(self.enum, 4, c.c_int(flow), c.c_int(role)) as device:
                return device_id(device)
        except OSError:
            return None

    def refresh(self):
        seen = set()
        for flow in (1, 0):
            default, comms = self.default_id(flow, 1), self.default_id(flow, 2)
            with interface(self.enum, 3, c.c_int(flow), c.c_int(1)) as devices:
                count = c.c_uint()
                call(devices, 3, c.byref(count))
                for index in range(count.value):
                    with interface(devices, 4, c.c_int(index)) as device:
                        key = device_id(device)
                        seen.add(key)
                        if key not in self.items:
                            self.items[key] = Endpoint(
                                friendly_name(device), bool(flow),
                                activate(device, "C02216F6-8C67-4B5B-9D00-D008E73E0064"),
                                activate(device, "5CDF2C82-841E-4546-9722-0CF74078229A"))
                        row = self.items[key]
                        row.default, row.comms = key == default, key == comms
        for key in self.items.keys() - seen:
            self.items.pop(key).close()

    def sample(self):
        for key, row in list(self.items.items()):
            try:
                row.sample()
            except OSError:
                self.items.pop(key).close()

    def close(self):
        for row in self.items.values():
            row.close()
        self.items.clear()
        release(self.enum)
        self.enum = None
        if self.initialized:
            ole.CoUninitialize()
            self.initialized = False

