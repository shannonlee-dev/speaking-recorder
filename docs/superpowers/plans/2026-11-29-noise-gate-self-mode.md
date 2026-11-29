# 노이즈 게이트 · SELF 듣기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 노래 모드의 듣기(VER1·2·3 ON/MAX, 새 SELF)와 모든 노래 테이크 파일에 같은 자동 노이즈 게이트를 걸고, 튠 없이 내 목소리를 앱으로 듣는 SELF 버튼을 추가한다.

**Architecture:** `trap-autotune`에 `ta::fx::NoiseGate`를 만들고, `ta_tuner`(오프라인)와 WASAPI 모니터(실시간)에서 마이크 입력 직후·튠 엔진 앞에 둔다(C ABI v8). 앱은 테이크를 기존 튠 경로(임시 렌더 → `.raw/` 보관 → 교체)로 게이트+튠을 한 번에 렌더한다. SELF는 기존 "plain listening"(듣기 켜짐 + 튠 레벨 0)을 독립 버튼으로 노출한다.

**Tech Stack:** C++20 (WSL g++ 테스트, MSVC DLL `scripts/build-windows.sh`), Python 3.12 ctypes, Tkinter, unittest.

**Spec:** `docs/superpowers/specs/2026-11-29-noise-gate-self-mode-design.md`

## Global Constraints

- mode3 `fx::Expander`·`VocalChain`, `hard_tune.h`, `classic_tune.h`, `yin.h` 수정 금지. **게이트 꺼짐이면 VER1·VER2·VER3 출력이 v7 DLL과 비트 동일**(기준 DLL: 시작 전 현재 `speaking_recorder/native/ta_autotune.dll`을 `.superpowers/testdata/baseline-v7/`에 복사).
- 오디오 스레드 할당·락·I/O 금지. 게이트는 샘플 단위·인과적(블록 크기 불변), lookahead 없음, 지연 0.
- 게이트 값(스펙 1절): 검출 느림 20 ms / 빠름 5 ms RMS; 바닥 하강 τ 250 ms(언제나), 상승 2 dB/s(닫힘일 때만, 느린 검출값 이하); 바닥 범위 −80 ~ −45 dBFS, 초기 −50; 열림 = 느림 ≥ 바닥+10 또는 빠름 ≥ 바닥+14; 유지 = 열림 중 느림 ≥ 바닥+7이면 홀드 재충전; 홀드 120 ms; 닫힘 감쇠 고정 −30 dB; 게인 추종(dB 영역 1차) 열림 1 ms / 닫힘 150 ms; `reset()` = 바닥 −50, 닫힘.
- 바닥 힌트 = 테이크 20 ms 프레임 RMS(dBFS) 10번째 백분위, −80 ~ −45로 제한.
- `ta_version()` = 8; 새 함수 `ta_set_gate`, `ta_set_gate_floor_hint`, `ta_monitor_set_gate`. 기존 함수 시그니처·기본 동작 불변(게이트 기본 꺼짐).
- 캡처 탭(`ta_monitor_read`)은 게이트 전 원본.
- UI 문구: 버튼 라벨 "SELF", 단축키 Ctrl+I, 토글 라벨 "노이즈 게이트", 배지 "   ·   튠" / "   ·   게이트". SELF 상태 문구는 기존 "내 목소리 듣는 중 · … · 오인페 Direct Monitor는 꺼 주세요".
- 영어 모드 동작 불변. OFF는 지금처럼 앱 무음.
- 사용자 녹음(`Desktop/Song_Recordings`, `.superpowers/testdata/audio`)은 커밋·외부 전송 금지. 측정 결과 WAV는 스크래치패드에만.
- 브랜치: 앱 `feat/noise-gate`, DSP `feat/noise-gate`(각 main에서). trap-autotune git은 `git -c safe.directory=/home/shannon/__dev/trap-autotune …`. 커밋 트레일러 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Windows 테스트: `WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "pushd $WIN && .venv-win\Scripts\python.exe -m unittest tests.<모듈> -v"`. 끝에 AGENTS.md대로 `build.bat --no-pause` → `Installed:`·`Shortcut:` 확인(앱이 열려 있으면 닫아 달라고 보고).

## Review Focus

- 녹음 첫 0.1 s(반주 새는 소리)와 천천히 시작하는 첫음이 파일에서 잘리지 않는지 — Task 1 `soft_onset` 테스트 + Task 3 실제 테이크 측정.
- 녹음 중 게이트 토글·SELF↔VER 전환: 테이크는 시작 때 값으로 렌더되고 듣는 소리만 바뀜 — Task 5 GUI 테스트.
- 게이트만 적용된 테이크가 "튠"으로 잘못 표시되지 않고, 옛 테이크(.raw만 있음)는 "튠" — Task 3·5 테스트.
- `song-settings.json`에 `noise_gate`가 없거나 깨졌을 때 켜짐으로 시작하고 저장 폴더 설정을 잃지 않음 — Task 4 테스트.
- DLL이 v7(옛 버전)이면 게이트·튠 모두 비활성, SELF는 게이트 없는 듣기로 동작(크래시 없음) — Task 3 기존 `test_older_dll_is_unavailable_not_a_crash` 확장.

---

### Task 1: `ta::fx::NoiseGate` DSP

**Files:** Modify `/home/shannon/__dev/trap-autotune/src/dsp/vocal_fx.h` (새 클래스, Expander 아래), `/home/shannon/__dev/trap-autotune/tests/test_vocal.cpp`.

**Interfaces — Produces** (namespace `ta::fx`):
```cpp
class NoiseGate {
public:
    explicit NoiseGate(double rate);
    void reset();                       // floor -50 dBFS, closed, gain -30 dB
    void setFloorHint(double floorDb);  // clamps to [-80, -45]
    void setEnabled(bool on);           // off: gain ramps to 0 dB (1 ms rule), floor keeps tracking
    float tick(float x);
    double floorDb() const;
    double gainDb() const;              // current gain, <= 0
    bool open() const;
};
```
알고리즘은 Global Constraints 값 그대로, 샘플마다 순서: 두 검출기 → 바닥 → 열림/유지/닫힘 → 게인 추종 → 곱하기. 꺼짐(`setEnabled(false)`)에서도 검출·바닥·열림 판단은 계속 돈다(켤 때 바로 맞는 상태).

- [ ] **Step 1: 실패하는 테스트** (`test_vocal.cpp`, 기존 `CHECK`·`voice()`·`rmsDb()` 사용, 잡음은 고정 시드 가우시안)
  - `gate_cuts_steady_noise`: −65 dBFS 잡음 3 s → 마지막 1 s 출력 RMS ≤ −93 dBFS.
  - `gate_passes_voice_after_noise`: 잡음 1 s 후 −20 dBFS `voice(220)` 2 s → 목소리 시작 20 ms 이후 구간 출력/입력 차 |Δ| ≤ 0.5 dB.
  - `gate_floor_does_not_creep`: 잡음 1 s 후 −20 dBFS 목소리 30 s 연속 → 끝에서 `floorDb()` ≤ 1 s 시점 바닥 + 1 dB.
  - `gate_soft_onset`: 잡음 −60 dBFS 2 s 후 `voice` 레벨을 −55 → −30 dBFS로 200 ms 선형 램프 → 입력이 바닥+15 dB를 넘는 첫 20 ms 프레임부터 Δ ≥ −3 dB, 그 뒤 프레임 |Δ| ≤ 0.5 dB.
  - `gate_no_clicks`: 잡음 −65 + −20 dBFS 사인 버스트(300 ms 켜짐/700 ms 꺼짐 × 5) → 게인(dB)의 샘플 간 변화 최대가 열림 1 ms 1차 추종 이론값 이하, 출력에 NaN 없음.
  - `gate_disable_ramps`: 닫힌 상태에서 `setEnabled(false)` → 10 ms 안에 `gainDb()` ≥ −0.1, 중간 샘플 간 게인 점프 없음.
  - `gate_block_size_invariant`: 같은 입력을 블록 1/64/1000으로 → 출력 동일.
  - `gate_hint_clamps`: `setFloorHint(-100)` → −80, `setFloorHint(-20)` → −45.
- [ ] **Step 2: 실패 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: `NoiseGate` 미정의로 컴파일 실패.
- [ ] **Step 3: 구현** — `NoiseGate` (위 인터페이스, Global Constraints 값을 `static constexpr`로).
- [ ] **Step 4: 통과 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: 전부 PASS, 기존 Expander·체인 테스트 그대로 PASS.
- [ ] **Step 5: 커밋** — `feat: auto-floor noise gate block`

### Task 2: C ABI v8 (오프라인 tuner + 실시간 모니터)

**Files:** Modify `/home/shannon/__dev/trap-autotune/src/api/ta_autotune.h`, `src/api/ta_autotune.cpp`, `src/platform/windows/wasapi_engine.h`, `src/platform/windows/wasapi_engine.cpp`, `tests/test_classic.cpp`, `README.md`(C API 절).

**Interfaces:**
- Consumes: Task 1 `NoiseGate`.
- Produces (C):
  - `TA_API void ta_set_gate(ta_tuner* t, int32_t on);` — 기본 0. `ta_tuner::process`는 `gateOn`일 때 입력 블록을 게이트에 먼저 통과시킨 뒤 엔진에 넘긴다(게이트 꺼짐이면 게이트를 아예 거치지 않아 비트 동일).
  - `TA_API void ta_set_gate_floor_hint(ta_tuner* t, float floor_dbfs);` — `ta_reset`/`ta_set_engine`이 게이트를 `reset()`하므로 그 뒤에 부른다.
  - `TA_API void ta_monitor_set_gate(int32_t on);` — `Engine::setGate(bool)`(atomic), 렌더 스레드가 `NoiseGate::setEnabled`에 반영. `serviceRender`에서 `drift->render` 직후·`engines->process` 앞에서 `monoOut`에 게이트 적용(측정 모드 제외). 탭은 그대로 `monoIn`. 모니터 게이트는 항상 돌고 `setEnabled`로만 켜고 끈다(모니터 시작 시 꺼짐).
  - `ta_version()` = 8, 헤더 주석에 "version >= 8" 절 추가.

- [ ] **Step 1: 실패하는 테스트** (`test_classic.cpp` — `ta_autotune.cpp`를 함께 컴파일함)
  - `api_version_8`: `ta_version() == 8`.
  - `api_gate_off_is_bit_identical`: 엔진 0/1/2 각각, 같은 합성 입력을 `ta_set_gate(t,0)` tuner와 게이트 호출을 한 번도 안 한 tuner로 → 출력 동일.
  - `api_gate_only_render`: 엔진 2, `ta_set_level(t,0)`, `ta_set_gate(t,1)`, 힌트 −65 → 출력을 `ta_latency` 만큼 앞당기면 `NoiseGate`(힌트 −65)를 직접 돌린 결과와 샘플 동일.
  - `api_reset_clears_gate`: 잡음으로 바닥을 −70으로 끌어내린 뒤 `ta_reset` → 이후 동작이 새 tuner와 동일.
- [ ] **Step 2: 실패 확인** — `scripts/test-dsp-wsl.sh` FAIL.
- [ ] **Step 3: 구현** — 위 Produces.
- [ ] **Step 4: WSL 통과** — `scripts/test-dsp-wsl.sh` 전부 PASS.
- [ ] **Step 5: Windows 빌드** — `scripts/build-windows.sh` 성공(`dist/ta_autotune.dll`).
- [ ] **Step 6: 라이브 스모크** — `scripts/run-windows.sh trap_passthrough run --in 0 --out 1 --mode exclusive --seconds 5` glitch 0(장치 사용 중이면 보고만).
- [ ] **Step 7: 커밋** — `feat: C API v8 with the noise gate before every engine`

### Task 3: 앱 래퍼 · 테이크 렌더 · 처리 기록

**Files:** Modify `speaking_recorder/autotune.py`, `speaking_recorder/native/ta_autotune.dll`(첫 단계에서 Task 2 dist 복사, 그 전에 기존 DLL을 `.superpowers/testdata/baseline-v7/`로 복사), `speaking_recorder/native/README.md`(v8, 게이트 한 줄), `tests/test_autotune.py`.

**Interfaces:**
- Consumes: C ABI v8.
- Produces (`autotune.py`):
  - `DLL_VERSION = 8`; `_bind`에 새 세 함수.
  - `AutoTune(rate, level=ON, key=None, live=True, version=VER1, level_hint=None, gate=False, gate_floor_hint=None)` — 엔진·레벨·힌트 설정 뒤 `ta_set_gate`, 그다음 `ta_set_gate_floor_hint`.
  - `gate_floor_dbfs(reader, chunk=1 << 16) -> float` — 스펙 3절 힌트(20 ms 프레임 RMS 10번째 백분위, [−80, −45]), 읽은 뒤 `reader.rewind()`(`voiced_rms_dbfs`와 같은 규칙).
  - `tune_file(source, destination, level=ON, key=None, chunk=1 << 16, version=VER1, gate=False)` — `gate=True`면 힌트 계산 후 `AutoTune(..., gate=True, gate_floor_hint=…)`. `level == OFF and gate`면 엔진 2 레벨 0으로 렌더(꼬리 없음, 길이 = 원본).
  - `apply_to_take(path, level=ON, key=None, version=VER1, gate=False) -> Path` — 기존 원자적 교체 그대로, 끝에 `.raw/<이름>.json` = `{"tune": level != OFF, "gate": gate}` 기록(쓰기 실패는 무시).
  - `take_processing(path) -> str | None` — `"tune"` / `"gate"` / `None`. JSON의 `tune`이 참이면 "tune", `gate`만 참이면 "gate", JSON 없이 `.raw/` 원본만 있으면 "tune"(옛 테이크), 원본 없으면 None. `is_tuned(path)`는 `take_processing(path) is not None`으로 유지(다른 호출자 호환).
  - `NativeMonitor.set_gate(on: bool) -> None` → `ta_monitor_set_gate`.

- [ ] **Step 1: 실패하는 테스트** (`test_autotune.py`, 기존 `write_tone`/`write_voice` 사용)
  - `test_dll_is_version_8` (기존 `_7` 대체).
  - `test_gate_off_matches_v7`: 같은 합성 WAV를 VER1/VER2/VER3 ON으로, 게이트 꺼짐 결과가 baseline-v7 DLL 결과와 바이트 동일(기준 DLL 없으면 skip).
  - `test_gate_only_take_quiets_noise_and_keeps_voice`: 1 s −65 dBFS 잡음 + 1 s −20 dBFS 톤 + 1 s 잡음 WAV → `apply_to_take(level=OFF, gate=True)` → 길이 동일, 마지막 0.5 s RMS ≤ −90 dBFS, 톤 중간 0.5 s 변화 ≤ 0.5 dB, `.raw/`에 원본 바이트 동일, `take_processing() == "gate"`.
  - `test_tuned_and_gated_take_is_tune`: VER1 ON + gate → `take_processing() == "tune"`.
  - `test_legacy_raw_without_record_is_tune`: `.raw/` 원본만 → "tune"; 원본 없음 → None.
  - `test_gate_floor_hint_clamps`: 무음 WAV → −80, −30 dBFS 잡음 WAV → −45.
  - `test_older_dll_is_unavailable_not_a_crash`: v7 버전 보고 DLL을 흉내 → `available()` False(기존 테스트를 8 기준으로).
- [ ] **Step 2: 실패 확인** — Windows `tests.test_autotune` FAIL.
- [ ] **Step 3: 구현** — 위 Produces.
- [ ] **Step 4: 통과** — Windows `tests.test_autotune` 전부 PASS.
- [ ] **Step 5: 측정** — `Desktop/Song_Recordings/2026-11-2{8,9}/.raw/*.wav`를 `tune_file(level=OFF, gate=True)`로 스크래치패드에 렌더, 스펙 수용 기준(목소리 프레임 0.5 dB 초과 ≤ 0.5%, 3 dB 초과는 첫음만; 조용한 구간 중앙값 ≥ 25 dB, 힌트가 −45인 테이크 제외)을 테이크별 표로 보고. 미달이면 Task 1 값 조정 후 다시(값 변경은 스펙에도 반영).
- [ ] **Step 6: 커밋** — `feat: gate every song take with the native noise gate`

### Task 4: 모니터 게이트 · 게이트 설정 저장

**Files:** Modify `speaking_recorder/monitoring.py`, `speaking_recorder/settings.py`, `tests/test_monitoring.py`, `tests/test_recorder.py`.

**Interfaces:**
- Consumes: `AutoTune(..., gate=…)`, `NativeMonitor.set_gate`.
- Produces:
  - `Monitor.gate: bool`(기본 True), `Monitor.set_gate(on: bool) -> None` — native면 `native.set_gate(on)`, PortAudio면 tuner 재구성. `start()`는 시작 직후 `set_gate(self.gate)`를 부른다(native·PortAudio 둘 다).
  - PortAudio 경로 `set_autotune`: 레벨이 0이어도 `gate`가 참이면 `AutoTune(self.rate, OFF, key, version=VER3, gate=True)`(드라이 + 게이트) tuner를 둔다. 레벨 0 + 게이트 꺼짐이면 tuner 없음(지금과 같음). 튠 레벨이 켜진 경우 `gate=self.gate`를 같이 넘긴다.
  - `settings.py`: `save_settings(path, folder)`는 기존 JSON의 다른 키를 보존(읽기 실패 시 새로). 새 `load_noise_gate(path: Path) -> bool`(키 없음·파일 없음·형식 오류 → True), `save_noise_gate(path: Path, on: bool) -> None`(같은 원자적 쓰기, 다른 키 보존).

- [ ] **Step 1: 실패하는 테스트**
  - `test_monitoring.py`: `test_gate_reaches_native_on_start_and_change` — FakeNative에 `set_gate` 기록, `start()` 후 `[True]`, `set_gate(False)` 후 `[True, False]`; `test_portaudio_self_listening_is_gated` — 레벨 0·gate 참 → `monitor.tuner`가 있고 그 AutoTune 인자 gate=True·version=VER3·level=OFF(Fake AutoTune 주입), gate 거짓 → tuner None.
  - `test_recorder.py`: `test_noise_gate_setting_defaults_on_and_keeps_folder` — 파일 없음 → True; `save_settings` 후 `save_noise_gate(False)` → `load_settings` 폴더 유지 + `load_noise_gate` False; 그 뒤 `save_settings`(폴더 변경) → `load_noise_gate` 여전히 False; 깨진 JSON → True.
- [ ] **Step 2: 실패 확인**, **Step 3: 구현**, **Step 4: Windows `tests.test_monitoring tests.test_recorder` PASS**.
- [ ] **Step 5: 커밋** — `feat: live noise gate control and saved gate setting`

### Task 5: SELF 버튼 · 게이트 토글 · 배지 · 문서 · 배포

**Files:** Modify `speaking_recorder/ui/app.py`, `speaking_recorder/ui/song_view.py`, `tests/test_gui.py`, `README.md`, `docs/architecture.md`.

**Interfaces:**
- Consumes: `Monitor.set_gate`, `load_noise_gate`/`save_noise_gate`, `apply_to_take(..., gate=)`, `take_processing`.
- Produces:
  - UI 상수 `SELF = 0`(`ui/song_view.py`에 정의, app.py가 import; autotune.py에는 넣지 않음). `VERSION_LABELS`에 `0: "SELF"`를 VER3 **뒤**에 추가(삽입 순서 1, 2, 3, 0 → 버튼도 그 순서). `VERSION_SHORTCUTS`에 `"i": SELF`, `on_control_shortcut` keycode 맵에 `73: "i"`.
  - `RecorderApp.toggle_listen(SELF)`: 튠 DLL 유무와 상관없이 기존 "DLL 없음" 분기와 같은 규칙 — `level = OFF`, `listen = not (self.monitor_on and self.autotune_version == SELF)`; DLL이 있으면 `monitor.set_autotune(OFF, key, VER3)`을 먼저 부른다(엔진이 드라이 + 게이트가 되도록; 실패 시 기존처럼 오류 표시 후 중단). `self.autotune_version = SELF`. VER 버튼을 누르면 기존 규칙(SELF와 다른 버전이므로 그 버전 ON).
  - 버튼 표시: 기존 `set_listen`의 plain 표시(GOLD "ON")가 `version == SELF`이고 듣는 중일 때 SELF 버튼에 그대로 적용된다(코드 변경은 SELF 버튼이 MAX를 보이지 않는 것만 확인).
  - `self.autotune_version == SELF`일 때 `TUNE_NAMES`·`ENGINES`를 조회하는 곳이 없도록: 상태 문구는 레벨 0이면 이미 "내 목소리 듣는 중"; 테이크 튠은 `tune_take == OFF`라 버전을 쓰지 않음; `show_notes_in_use`는 레벨 0이면 빈 문자열.
  - 녹음 시작 때 `self.gate_take = self.noise_gate`(설정값) 고정. 테이크 종료 처리: `tune_take` 또는 `gate_take`가 참이면 `begin_tuning(path, level, key, version, gate)`; 상태 문구는 튠이면 기존 `"{이름} 적용 중…"`, 게이트만이면 `"노이즈 게이트 적용 중…"`. 영어 모드는 게이트 없음.
  - 게이트 토글: `song_view`의 듣기 음량 행 오른쪽에 체크 버튼 "노이즈 게이트"(`self.noise_gate_var`), 콜백 `actions["noise_gate"](on)` → 앱이 `monitor.set_gate(on)`, `save_noise_gate`. 시작 시 `load_noise_gate`로 초기화하고 모니터에 반영.
  - 배지: `take_processing(path)` → "tune"이면 `"   ·   튠"`, "gate"면 `"   ·   게이트"`.
  - F1 안내에 `Ctrl+I  SELF (내 목소리 듣기)` 줄, README·architecture에 SELF·게이트(위치·값 요약·파일/실시간 시작 상태 차이·탭은 원본) 설명.

- [ ] **Step 1: 실패하는 테스트** (`test_gui.py`, 기존 `song_app()`/FakeNative 사용)
  - `test_self_button_listens_without_tune`: SELF 클릭 → `monitor_on`, `monitor.autotune == 0`, SELF 버튼 텍스트 "ON", VER 버튼 모두 "OFF", 상태가 "내 목소리 듣는 중"으로 시작; 다시 클릭 → 듣기 OFF.
  - `test_self_and_versions_are_exclusive`: SELF → VER2 클릭 → VER2 "ON"·SELF "OFF"·`monitor.autotune == 1`; VER2 켜진 채 SELF → SELF "ON"·`monitor.autotune == 0`.
  - `test_ctrl_i_toggles_self`: Ctrl+I(keycode 73) → SELF 켜짐.
  - `test_gate_toggle_saves_and_reaches_monitor`: 토글 끔 → FakeNative `set_gate` 마지막 False, `load_noise_gate(config)` False; 새 앱 → 체크 해제 상태로 시작.
  - `test_take_started_with_gate_is_gated_even_if_toggled`: 게이트 켜짐에서 녹음 시작 → 녹음 중 끔 → 종료 → `apply_to_take` 호출 인자 gate=True(패치로 기록), 튠 OFF면 상태 "노이즈 게이트 적용 중…".
  - `test_badges_tell_tune_from_gate`(기존 `test_tuned_take_badge_is_generic` 확장): `.raw/` 원본 + JSON gate만 → 행 텍스트에 "게이트", JSON 없음 → "튠".
- [ ] **Step 2: 실패 확인**, **Step 3: 구현**, **Step 4: Windows 전체 `python -m unittest discover -s tests` PASS**.
- [ ] **Step 5: 문서** (F1·README·architecture).
- [ ] **Step 6: 배포** — `build.bat --no-pause` → `Installed:`·`Shortcut:` 확인.
- [ ] **Step 7: 커밋** — `feat: SELF listening, noise gate toggle and take badges`
