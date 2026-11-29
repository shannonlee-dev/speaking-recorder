# Native components

`ta_autotune.dll` — pitch correction and live monitoring engines, built from the sibling
project `~/__dev/trap-autotune` (`src/api/ta_autotune.h`, C ABI version 8). Engines:
0 = hard tune (YIN + chromatic snap + TD-PSOLA, VER1), 1 = Classic (VER2),
2 = mode3 pro vocal chain (VER3). Version 8 adds an auto-floor noise gate in front of every engine (`ta_set_gate`, `ta_set_gate_floor_hint`, `ta_monitor_set_gate`).
Static CRT, baseline x64; no runtime dependencies.

License: MIT (same author as this project; see `LICENSE` in trap-autotune). The statically
linked Microsoft C/C++ runtime is redistributable under the Visual Studio license terms.

Refresh after changing the DSP:

```bash
(cd ~/__dev/trap-autotune && scripts/build-windows.sh) && cp ~/__dev/trap-autotune/dist/ta_autotune.dll speaking_recorder/native/
```
