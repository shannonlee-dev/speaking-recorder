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


def prop(store, fmtid, pid):
    """One PROPVARIANT from an endpoint's property store: text, number or GUID, else None."""
    key = c.create_string_buffer(uuid.UUID(fmtid).bytes_le + pid.to_bytes(4, "little"))
    value = c.create_string_buffer(24)
    call(store, 5, key, value)
    try:
        kind = c.c_ushort.from_buffer(value).value
        if kind == 31:  # VT_LPWSTR
            return c.wstring_at(P.from_buffer(value, 8))
        if kind == 19:  # VT_UI4
            return c.c_uint.from_buffer(value, 8).value
        if kind == 72:  # VT_CLSID
            return str(uuid.UUID(bytes_le=c.string_at(P.from_buffer(value, 8).value, 16)))
        return None
    finally:
        ole.PropVariantClear(value)


DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"  # PKEY_Device_*: 14 friendly name, 2 description
INTERFACE = "026e516e-b814-414b-83cd-856d6fef4822"  # PKEY_DeviceInterface_FriendlyName: hardware
FORM_FACTOR = "1da5d803-d492-4edd-8c23-e0c0ffee7f0e"  # PKEY_AudioEndpoint_FormFactor
CONTAINER = "8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c"  # PKEY_Device_ContainerId: one physical device


def describe(device):
    """What Windows itself says about an endpoint, so nothing depends on parsing its name."""
    with interface(device, 4, c.c_int(0)) as store:
        return dict(name=prop(store, DEVICE, 14) or "Windows Audio",
                    description=prop(store, DEVICE, 2) or "",
                    hardware=prop(store, INTERFACE, 2) or "",
                    form=prop(store, FORM_FACTOR, 0),
                    container=prop(store, CONTAINER, 2) or "")


def friendly_name(device):
    return describe(device)["name"]


POLICY_CONFIG = "870AF99C-171D-4F9E-AF0D-E63DF40C2BC9"  # CLSID_PolicyConfigClient
IPOLICY_CONFIG = "F8679F50-850A-41CF-9C72-430F290290C8"


def set_default(key, roles=(0, 1)):
    """Make an endpoint the Windows default for eConsole and eMultimedia, as Settings does.
    IPolicyConfig is undocumented but unchanged since Windows 7 (EarTrumpet and SoundSwitch
    use it): 3 IUnknown slots and 10 methods before SetDefaultEndpoint at slot 13."""
    config = P()
    result = ole.CoCreateInstance(guid(POLICY_CONFIG), None, 1, guid(IPOLICY_CONFIG),
                                  c.byref(config))
    if result < 0:
        raise OSError(f"Windows Audio 0x{result & 0xffffffff:08X}")
    try:
        for role in roles:
            call(config, 13, c.c_wchar_p(key), c.c_int(role))
    finally:
        release(config)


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
    key: str = ""  # Windows endpoint ID
    description: str = ""  # e.g. 헤드폰, Main Left/Right, LG ULTRAGEAR
    hardware: str = ""  # e.g. JBL Tour Pro 3, 2- MiniFuse 1 Start
    form: int | None = None  # EndpointFormFactor
    container: str = ""  # same for every endpoint of one physical device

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
        # Remember what was sent: a live slider can return to the old value before the next
        # sample, and that move must still reach Windows.
        if percent != self.percent:
            call(self.volume, 7, c.c_float(max(0, min(100, percent)) / 100), None)
            self.percent = percent
        if muted != self.muted:
            call(self.volume, 14, c.c_int(muted), None)
            self.muted = muted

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
                            info = describe(device)
                            self.items[key] = Endpoint(
                                info["name"], bool(flow),
                                activate(device, "C02216F6-8C67-4B5B-9D00-D008E73E0064"),
                                activate(device, "5CDF2C82-841E-4546-9722-0CF74078229A"),
                                description=info["description"], hardware=info["hardware"],
                                form=info["form"], container=info["container"])
                        row = self.items[key]
                        row.key = key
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

