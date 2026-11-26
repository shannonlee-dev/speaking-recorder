# 오토튠 VER2 · VER3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 실제 Auto-Tune 원리(특허 US5973252 + 매뉴얼)를 재현한 Classic 엔진을 추가하고, 노래 모드에 독립 버튼 오토튠 VER1(기존)·VER2(아이돌)·VER3(힙합)을 둔다(동시에 하나만 ON 이상).

**Architecture:** `trap-autotune`에 새 헤더 두 개(`cycle_shifter.h` 사이클 반복/드롭 리샘플러, `classic_tune.h` 검출·타깃·리튠 평활)를 추가하고 C API v6과 WASAPI 엔진에 엔진 선택·파라미터 전달을 붙인다. `hard_tune.h`(VER1)는 한 글자도 바꾸지 않는다. 앱은 프리셋 표를 `autotune.py`에 두고 `(version, level, key)`를 라이브·파일 경로에 똑같이 넘긴다.

**Tech Stack:** C++20 (g++ in WSL for tests, MSVC via `scripts/build-windows.sh` for the DLL), Python 3.12 ctypes, Tkinter, unittest.

**Spec:** `docs/superpowers/specs/2026-11-26-natural-tune-design.md` (끝의 "빌더 확인 질문에 대한 결정" 포함)

## Global Constraints

- `trap-autotune/src/dsp/hard_tune.h`, `src/pitch/yin.h` 수정 금지. VER1 출력은 오프라인·라이브 모두 비트 단위 불변.
- 오디오 스레드(`tick`/`process`/엔진 렌더 루프)에서 할당·락·I/O 금지. 버퍼는 생성자에서.
- `ta_version()` = 6. 기존 C 함수 시그니처·동작 불변.
- 프리셋 값(설계 표): VER2 ON τ35/H30/F30/무시켬/히스12c, VER2 MAX τ20/H20/F20/무시켬/12c, VER3 ON τ5/0/0/끔/3c, VER3 MAX τ0/0/0/끔/3c, eps 0.10 전부.
- 단축키 Ctrl+T/Y/U = VER1/2/3. 버튼 문구 "오토튠 VER1", "VER2", "VER3"; 무대 문구 VER2 "V E R 2 · I D O L", VER3 "V E R 3 · H I P H O P".
- trap-autotune git은 `git -c safe.directory=/home/shannon/__dev/trap-autotune ...`로 실행. 커밋은 사용자 승인 시에만.
- 사용자 녹음(스크래치패드 `analysis/audio`)은 어떤 저장소에도 넣지 않는다.
- 작업 끝에 AGENTS.md대로 `build.bat --no-pause` → `Installed:`·`Shortcut:` 확인(앱이 열려 있으면 사용자에게 닫아 달라고 요청).

## Review Focus

- 저음 남성(80–100 Hz)에서 사이클 반복/드롭 지연 톱니(최대 ~1주기)와 점프 클릭 — 하네스로 측정 후 보고(Task 1 테스트에 90 Hz 케이스).
- 숨 섞인/클리핑된 실제 입력에서 Classic 검출기의 옥타브 오류·유성 판정 깜빡임 — Task 2에 클리핑 톤 테스트, Task 3에서 7개 테이크로 옥타브 오류율 측정 보고.
- 녹음 중 다른 VER 버튼으로 전환: 테이크용 `(version, level, key)`는 녹음 시작 값 고정, 라이브 엔진 전환은 크로스페이드로 클릭 없음(Task 3 엔진, Task 5 GUI 테스트).
- 노래 도중 비트 키 변경: Classic이 다음 분석에서 새 키로 타깃을 바꾸되 리튠 평활을 거쳐 이동(Task 2 테스트).
- C6 이상 고음·70 Hz 미만: 추적 실패 → 비율 1 램프 복귀, 크래시·NaN 없음(Task 2 테스트).

---

### Task 1: CycleShifter — 특허식 사이클 반복/드롭 리샘플러 (trap-autotune)

**Files:**
- Create: `/home/shannon/__dev/trap-autotune/src/dsp/cycle_shifter.h`
- Create: `/home/shannon/__dev/trap-autotune/tests/test_classic.cpp`
- Modify: `/home/shannon/__dev/trap-autotune/scripts/test-dsp-wsl.sh` (test_classic 빌드·실행 줄 추가)

**Interfaces:**
- Produces: `class ta::CycleShifter { explicit CycleShifter(double rate); std::int64_t latency() const /* = m = 8 */; void reset(); float tick(float x, double ratio, double periodSamples); bool transparent() const; };`
  - `ratio` = 출력/입력 피치 비(1 = 그대로), `periodSamples` = 현재 입력 주기(무성음이면 0 → ratio 1 취급).
  - 원형 버퍼 쓰기 포인터 W, 부동소수 읽기 포인터 R += ratio, 16탭 윈도드 싱크 보간(카이저 또는 블랙맨), `W−R < m` → `R −= P`, `W−R > P+m` → `R += P`, 점프 시 P/8 크로스페이드.
  - 재동기화: `|1200·log2(ratio)| < 0.5`가 20 ms 이상 또는 period 0이 20 ms 이상 → 5 ms 크로스페이드로 `R = W − m`, 이후 `transparent() == true`이고 출력 = `x[n − m]` 비트 단위.

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_classic.cpp`, test_tune.cpp의 `tone`/`measureHz`/`cents`/`CHECK` 패턴 복사)
  - `shifter_ratio_one_is_a_bit_exact_delay`: 220 Hz 톤, ratio 1, period 218.18 → n ≥ 1000에서 `y[n] == x[n−8]`(정확히 같음).
  - `shifter_moves_pitch_by_ratio`: 220 Hz·90 Hz 톤에 ratio 2^(±50/1200) 1.5 s → 0.9 s 지점 measureHz 오차 |cents| < 2.
  - `shifter_cycle_jumps_do_not_click`: 위 신호에서 연속 샘플 차 최대값 ≤ 2 × 입력의 연속 샘플 차 최대값.
  - `shifter_resyncs_after_correction`: 0.5 s ratio +50c → 0.5 s ratio 1 → 마지막 0.2 s `y[n] == x[n−8]`, `transparent()` 참.
  - `shifter_noise_passes_delayed`: 가우스 노이즈, period 0 → 25 ms 이후 `y[n] == x[n−8]`.
- [ ] **Step 2: 실패 확인** — Run: `cd /home/shannon/__dev/trap-autotune && scripts/test-dsp-wsl.sh` / Expected: test_classic 컴파일 실패(`cycle_shifter.h` 없음).
- [ ] **Step 3: `cycle_shifter.h` 구현** (위 Interfaces 그대로, `-Wall -Wextra -Werror` 통과).
- [ ] **Step 4: 통과 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: 기존 test_dsp·test_tune과 test_classic 전부 PASS, 90 Hz 케이스의 지연 최대값 출력.
- [ ] **Step 5: 커밋(승인 시)** — `git -c safe.directory=$PWD add src/dsp/cycle_shifter.h tests/test_classic.cpp scripts/test-dsp-wsl.sh && git -c safe.directory=$PWD commit -m "feat: cycle repeat/drop resampling shifter"`

### Task 2: ClassicTune — 검출 · 타깃 · 리튠 평활 (trap-autotune)

**Files:**
- Create: `/home/shannon/__dev/trap-autotune/src/dsp/classic_tune.h`
- Modify: `/home/shannon/__dev/trap-autotune/tests/test_classic.cpp`

**Interfaces:**
- Consumes: `ta::CycleShifter` (Task 1).
- Produces:
  - `struct ta::ClassicParams { float retuneMs = 20, humanize = 0, flex = 0, hysteresisCents = 3, eps = 0.10f; bool ignoreVibrato = false; };`
  - `class ta::ClassicTune { explicit ClassicTune(double rate); void setParams(const ClassicParams&); void setKey(int tonic, bool minor); /* tonic<0 = 반음 */ void reset(); void process(const float* in, float* out, std::size_t n); std::int64_t latency() const; int keyTonic() const; /* 수동 키의 장조 토닉 또는 -1 */ const TuneState& state() const; };` (`TuneState`는 hard_tune.h 것을 재사용 — include만, 수정 없음)
  - 검출: 설계 "새 엔진 — 검출" 그대로(÷8 거친 탐색 `d/E` 최소, 풀레이트 ±4 lag 추적, 5샘플마다 판정, 포물선 보간, 70–1000 Hz, `d/E ≤ eps`, 에너지 하한 RMS 0.006, 실패 시 거친 탐색으로 복귀).
  - 타깃·평활: 설계 "타깃"·"리튠 평활" 그대로. 비브라토 무시 = 약 3 Hz 2차 저역으로 음 중심 추정 후 타깃 선택. Humanize 200 ms·배율 6. Flex W = W_max·(1−flex/100).

- [ ] **Step 1: 실패하는 테스트 추가** (`test_classic.cpp`)
  - `classic_detects_pitch`: 98 / 220 / 660 Hz 톤 → `state().detectedHz` 오차 < 5 cents (0.3 s 이후).
  - `classic_retune_law`: 30c 플랫 220 Hz 유지음, τ=20 → 0.3 s 시점부터 측정한 보정량이 40 ms 후 80–90 %; τ=0 → 1주기 내 목표 ±3c.
  - `classic_vibrato_passthrough`: 220 Hz ±40c·5.5 Hz, 무시 켬 → τ=20 출력 비브라토 깊이 45–70 %, τ=35 → 65–90 %, `targetHz` 변화 0회.
  - `classic_hard_vibrato_flips`: ±60c 비브라토(중심이 두 음 사이), τ=0·무시 끔 → targetHz가 두 값 사이를 오감(≥ 5회).
  - `classic_flex_leaves_far_notes`: flex 30, 45c 떨어진 유지음 → 출력 피치 = 입력 ±3c; 15c → 목표 ±3c.
  - `classic_humanize_slows_long_notes`: 2 s 유지음 30c 플랫, τ=20·H=30 → 1 s 시점 이후 새 편차(계단 +20c)에 대한 정착이 H=0보다 느림; 150 ms 짧은 음은 동일(±1c).
  - `classic_key_change_moves_smoothly`: 유지음 중 `setKey` 변경 → 타깃이 바뀌고 출력 피치가 τ 평활로 이동(한 샘플 계단 > 10c 없음).
  - `classic_out_of_range_is_safe`: 1200 Hz·50 Hz 톤, 클리핑된 220 Hz 톤(±0.3에서 자름) → 출력에 NaN 없음, 범위 밖은 지연된 원본.
- [ ] **Step 2: 실패 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: `classic_tune.h` 없음으로 컴파일 실패.
- [ ] **Step 3: `classic_tune.h` 구현.**
- [ ] **Step 4: 통과 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: 전부 PASS(측정값 출력 포함).
- [ ] **Step 5: 커밋(승인 시)** — `feat: Classic (Auto-Tune style) detector, targeting and retune smoothing`

### Task 3: C API v6 · WASAPI 엔진 · DLL · VER1 불변 게이트

**Files:**
- Modify: `/home/shannon/__dev/trap-autotune/src/api/ta_autotune.h`, `src/api/ta_autotune.cpp`
- Modify: `/home/shannon/__dev/trap-autotune/src/platform/windows/wasapi_engine.h`, `wasapi_engine.cpp` (튜너 보유 446–450행, 렌더 루프 552–568행, 생성 646행, `setTune` 687행)
- Modify: `/home/shannon/__dev/trap-autotune/tests/test_classic.cpp`
- Create (스크래치패드, 커밋 안 함): `<scratchpad>/analysis/ver1_gate.py`, `<scratchpad>/baseline/ta_autotune.dll`
- Copy: `trap-autotune/dist/ta_autotune.dll` → `/home/shannon/__dev/opic-voice-recorder/speaking_recorder/native/ta_autotune.dll`

**Interfaces:**
- Consumes: `ta::ClassicTune`, `ta::ClassicParams` (Task 2).
- Produces (C ABI, version 6):
  ```c
  typedef struct ta_classic_params { float retune_ms, humanize, flex, hysteresis_cents, eps; int32_t ignore_vibrato; } ta_classic_params;
  TA_API void ta_set_engine(ta_tuner* t, int32_t engine);              /* 0 = VER1 HardTune (기본), 1 = Classic */
  TA_API void ta_set_classic(ta_tuner* t, const ta_classic_params* p);
  TA_API void ta_monitor_set_engine(int32_t engine);
  TA_API void ta_monitor_set_classic(const ta_classic_params* p);
  ```
  - `ta_tuner`는 HardTune과 ClassicTune을 둘 다 보유, `engine`에 따라 `process`/`latency`/`state`/`key` 위임. `ta_set_key`는 둘 다에 적용.
  - 엔진 `Engine::setEngine(int)`, `Engine::setClassic(const ClassicParams&)`: 더블 버퍼 + 원자 인덱스, 오디오 스레드가 버전 변경 시 적용. 활성 엔진 튜너만 실행. 전환 시 새 튜너 `reset()` 후 5 ms 크로스페이드. `tunerLatencyFrames()`는 활성 엔진 값.

- [ ] **Step 0: 기준 DLL 백업** — `mkdir -p <scratchpad>/baseline && cp speaking_recorder/native/ta_autotune.dll <scratchpad>/baseline/` (`sha256sum`이 `trap-autotune/dist/ta_autotune.dll`과 같음을 기록).
- [ ] **Step 1: 실패하는 테스트** — `test_classic.cpp`에 `api_engine_switch`(g++에서 `ta_autotune.cpp`의 비-Windows 부분을 함께 컴파일): `ta_version()==6`; 엔진 0 출력 == `ta::HardTune` 직접 출력(비트 동일); 엔진 1 + 파라미터 → `ClassicTune` 직접 출력과 동일. `<scratchpad>/analysis/ver1_gate.py` 작성: Windows Python ctypes로 백업 DLL과 새 DLL을 각각 로드(복사본 경로 다르게), 7개 원본 테이크(`analysis/audio/*_raw.wav`)와 합성 신호를 `ta_create_ex(rate,0)`·`ta_create_ex(rate,1)`로 처리해 바이트 비교, 불일치 시 첫 차이 위치 출력, 마지막 줄 `VER1 GATE: PASS|FAIL`.
- [ ] **Step 2: 실패 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: `ta_set_engine` 미정의로 FAIL.
- [ ] **Step 3: C API·엔진 구현.**
- [ ] **Step 4: WSL 테스트 통과** — Run: `scripts/test-dsp-wsl.sh` / Expected: 전부 PASS.
- [ ] **Step 5: Windows 빌드** — Run: `scripts/build-windows.sh` / Expected: `dist/ta_autotune.dll` 생성, PE 확인 메시지.
- [ ] **Step 6: VER1 게이트** — Run: `PY=$(wslpath -w .venv-win/Scripts/python.exe)`(앱 저장소) 로 `ver1_gate.py <baseline dll> <new dll>` 실행 / Expected: `VER1 GATE: PASS`. FAIL이면 Task 3 미완료.
- [ ] **Step 7: 라이브 엔진 스모크** — Run: `scripts/run-windows.sh trap_passthrough run --in 1 --out 2 --mode exclusive --seconds 5` (기존 경로가 그대로 도는지, glitch 0) / Expected: glitches 전부 0.
- [ ] **Step 8: DLL 복사** — `cp dist/ta_autotune.dll /home/shannon/__dev/opic-voice-recorder/speaking_recorder/native/` (앱은 아직 버전 5를 요구하므로 Task 4 전까지 앱 테스트는 DLL 로드 실패 — Task 4와 같은 흐름에서 바로 이어서 진행).
- [ ] **Step 9: 커밋(승인 시)** — trap-autotune: `feat: C API v6 with Classic engine selection`

### Task 4: 앱 DLL 래퍼 · 모니터에 버전 전달

**Files:**
- Modify: `speaking_recorder/autotune.py` (ctypes 선언 100–132, `AutoTune` 142–187, `tune_file` 189, `apply_to_take` 223, `NativeMonitor.set_tune` 289)
- Modify: `speaking_recorder/monitoring.py` (`Monitor.__init__` 상태, `set_autotune`, `start`의 재적용)
- Modify: `tests/test_autotune.py`, `tests/test_monitoring.py` (`FakeNative.set_tune` 시그니처)

**Interfaces:**
- Consumes: C ABI v6 (Task 3).
- Produces:
  - `autotune.VER1, VER2, VER3 = 1, 2, 3`; `autotune.PRESETS: dict[tuple[int, int], dict]` 키 `(version, level)`, 값 `{"retune_ms", "humanize", "flex", "hysteresis_cents", "eps", "ignore_vibrato"}`(Global Constraints 값).
  - `AutoTune(rate, level=ON, key=None, live=True, version=VER1)`, `tune_file(source, destination, level=ON, key=None, chunk=1<<16, version=VER1)`, `apply_to_take(path, level=ON, key=None, version=VER1)`.
  - `NativeMonitor.set_tune(level, key, version=VER1)`: `ta_monitor_set_engine(0 if version==VER1 else 1)`, VER2/3면 `ta_monitor_set_classic(PRESETS[(version, level)])`(level 0이면 프리셋 생략), 그다음 `ta_monitor_set_tune(level, tonic, minor)`.
  - `Monitor.set_autotune(level, key=None, version=VER1)`; `Monitor.version` 속성. 실패 시 이전 값 유지(현 규칙).

- [ ] **Step 1: 실패하는 테스트**
  - `test_autotune.py` (Windows): `test_dll_is_version_6`; `test_ver1_take_matches_previous_engine` — 합성 톤 WAV를 `version=VER1`로 튠한 결과 == 기본 인자로 튠한 결과; `test_ver3_max_snaps_and_ver2_keeps_vibrato` — 220 Hz ±40c·5.5 Hz 합성 WAV: VER3 MAX 결과의 음정 표준편차 < 5c, VER2 ON 결과 > 15c(`describe_pitch` 대신 간단한 자기상관 측정 헬퍼).
  - `test_monitoring.py`: `FakeNative.set_tune(self, level, key, version=1)` 기록; `test_version_reaches_native_and_portaudio` — native 경로에서 `set_autotune(2, None, 3)` → 호출 기록에 version 3; PortAudio 경로에서 `AutoTune` 패치로 `version=3` 인자 확인; `start()` 후 재적용 시 version 유지.
- [ ] **Step 2: 실패 확인** — Run: `python3 -m unittest discover -s tests` (WSL) 및 Windows 명령 / Expected: 새 테스트 FAIL.
- [ ] **Step 3: 구현.**
- [ ] **Step 4: 통과 확인** — Run (Windows): `WIN=$(wslpath -w "$PWD"); (cd /mnt/c && cmd.exe /c "pushd $WIN && .venv-win\\Scripts\\python.exe -m unittest discover -s tests 2>&1 & popd")` / Expected: `OK`. WSL: `OK (skipped=…)`.
- [ ] **Step 5: 커밋(승인 시)** — 앱: `feat: pass autotune version and presets to the native engine`

### Task 5: 노래 모드 VER1 · VER2 · VER3 버튼

**Files:**
- Modify: `speaking_recorder/ui/song_view.py` (하단 바 115–130행 버튼, `set_listen`, 무대 문구 469–472행, 음정 패널 365행, 태그 600행)
- Modify: `speaking_recorder/ui/app.py` (액션 등록, 단축키 키맵 110행·`run_shortcut`, `toggle_listen`, `reset_tune_level`, `update_buttons`, `show_monitor_status`, `start()`의 테이크 고정, `begin_tuning`, F1 안내)
- Modify: `tests/test_gui.py`
- Modify: `README.md`, `docs/architecture.md`

**Interfaces:**
- Consumes: `autotune.VER1..VER3`, `Monitor.set_autotune(level, key, version)`, `apply_to_take(..., version)` (Task 4).
- Produces:
  - `SongView.listen_buttons: dict[int, tk.Button]` (1, 2, 3); `SongView.set_listen(version: int, level: int, listening: bool, enabled: bool)` — 켜진 버전 버튼만 색(ON VIOLET/MAX HOT, DLL 없는 폴백 GOLD), 나머지 OFF. `SongView.autotune_version` 보관(무대 문구용).
  - `RecorderApp.toggle_listen(version: int = 1)`: 다른 버전이 켜져 있거나 전부 꺼져 있으면 → 그 버전 ON(나머지 OFF); 이미 그 버전이면 ON → MAX → OFF. 듣기 켜기/끄기·실패 복귀·장치 분리 규칙은 현재 그대로(`reset_tune_level`은 레벨 0으로, 버전은 유지). `autotune_version`, `tune_version_take` 상태.
  - 단축키: 키코드 84 → "t"(VER1), 89 → "y"(VER2), 85 → "u"(VER3); 각 버튼이 disabled면 무시.

- [ ] **Step 1: 실패하는 테스트** (`test_gui.py`, ModeTests)
  - 기존 테스트의 `song.view.listen_button` → `song.view.listen_buttons[1]`(VER1 기대값·문구 그대로).
  - `test_versions_are_mutually_exclusive`: VER2 누름 → VER2 "ON", VER1·VER3 "OFF", `monitor.version == 2`; VER3 누름 → VER3 "ON", VER2 "OFF"; VER3 다시 → "MAX"; 다시 → 전부 OFF, `monitor_on` 거짓.
  - `test_ctrl_y_and_u_pick_versions`: Ctrl+Y → `autotune_version == 2`, Ctrl+U → 3.
  - `test_take_keeps_version_it_started_with`: VER3 MAX로 녹음 시작 → 녹음 중 VER2로 전환 → 종료 후 `apply_to_take` 패치 호출 인자 `version=3, level=2`.
  - `test_stage_and_status_name_the_version`: VER2 ON → 상태 문구에 "VER2", 무대 캔버스 텍스트에 "V E R 2 · I D O L".
  - `test_tuned_take_badge_is_generic`: `.raw` 사본이 있는 테이크 행 텍스트에 "튠" 포함, "하드튠" 없음.
- [ ] **Step 2: 실패 확인** — Run: Windows 테스트 명령 / Expected: 새·수정 테스트 FAIL(`listen_buttons` 없음 등).
- [ ] **Step 3: 뷰·컨트롤러 구현.** 상태 문구: VER1 기존 그대로, VER2 `"VER2 아이돌 듣는 중 · …"`, VER3 `"VER3 힙합 듣는 중 · …"`(지연·Direct Monitor 안내 부분은 공통). F1: `Ctrl+T/Y/U  오토튠 VER1/VER2/VER3 OFF → ON → MAX`.
- [ ] **Step 4: 통과 확인** — Run: Windows 전체 + WSL 전체 / Expected: `OK`.
- [ ] **Step 5: 문서** — README 노래 모드 항목에 VER1/2/3 버튼·프리셋 의미·근거(특허·매뉴얼) 한 단락, architecture.md의 song_view·autotune 줄 갱신.
- [ ] **Step 6: Windows 빌드·바탕화면 링크** — Run: `WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "$WIN\\build.bat --no-pause"` / Expected: `Installed: …Speaking_Recorder.exe`, `Shortcut: …Speaking Recorder.lnk`.
- [ ] **Step 7: 커밋(승인 시)** — 앱: `feat: autotune VER1/VER2/VER3 buttons with Classic engine`
