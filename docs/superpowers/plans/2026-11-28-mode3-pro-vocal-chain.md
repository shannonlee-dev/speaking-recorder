# mode3 (프로 보컬 체인) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** VER3 버튼을 mode3로 바꾼다 — 정리 → Classic 튠 → 프로 믹싱 → 리버브(MAX는 딜레이도) → 리미터 체인을 C++ 엔진 안에서 실시간·파일 모두 같은 처리로.

**Architecture:** `trap-autotune`에 `src/dsp/vocal_fx.h`(이펙트 블록들), `src/dsp/vocal_chain.h`(`ta::VocalChain` = 블록 + `ClassicTune` + 리버브/딜레이 + 프리셋)를 추가하고, C API v7에 엔진 2와 `ta_set_level`/`ta_set_level_hint`를 붙인다. 앱은 VER3 → 엔진 2, 파일은 기존처럼 녹음 후 같은 체인으로 오프라인 렌더(꼬리 최대 2 s), 입력 클리핑 경고를 추가한다.

**Tech Stack:** C++20 (g++ tests in WSL, MSVC DLL via `scripts/build-windows.sh`), Python 3.12 ctypes, Tkinter, unittest.

**Spec:** `docs/superpowers/specs/2026-11-28-mode3-pro-vocal-chain-design.md` (끝의 "빌더 확인 질문에 대한 결정" 포함)

## Global Constraints

- `hard_tune.h`, `src/pitch/yin.h`, `classic_tune.h`, `cycle_shifter.h` 수정 금지. VER1·VER2 출력은 오프라인·라이브 모두 이번 변경 전 DLL(`.superpowers/testdata/baseline-v6/ta_autotune.dll`)과 비트 동일.
- 오디오 경로 할당·락·I/O 금지(생성자에서 할당). 모든 블록 인과적, 샘플 단위 파라미터 스무딩(블록 크기 불변). lookahead는 출력 리미터 1 ms 하나. 체인 추가 지연 ≤ 1.5 ms(튠 지연 제외).
- `ta_version()` = 7. 기존 C 함수 시그니처·동작 불변. 엔진 번호: 0 VER1, 1 Classic(VER2), 2 mode3.
- 프리셋 값은 설계 표 그대로(체인 표 1–16, ON/MAX 표, 레벨러 −18 dBFS·±12 dB·~3 s), C++ `VocalChain` 프리셋 구조체 한곳.
- 사용자 녹음(`.superpowers/testdata/audio`)은 커밋·외부 전송 금지. 측정 보고는 t1·t6·t7(클리핑 적은 테이크).
- UI: 버튼 라벨 "VER3", 상태 "VER3 듣는 중", 무대 "V E R 3", Ctrl+U 그대로. 클리핑 경고 문구 `"입력이 너무 커요 · 오인페 GAIN을 낮춰 주세요"`.
- 브랜치: 앱 `feat/mode3`(main에서), DSP `feat/mode3-chain`(main에서). trap-autotune git은 `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/home/shannon/__dev/trap-autotune`. 커밋 트레일러 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- 작업 끝에 AGENTS.md대로 `build.bat --no-pause` → `Installed:`·`Shortcut:`(앱이 열려 있으면 사용자에게 닫아 달라고 보고).

## Review Focus

- 실제 노래의 쉬는 구간: 익스팬더·레벨러가 숨소리/잡음을 펌핑하지 않는지(레벨러는 무음에서 고정) — Task 1 테스트 + Task 3 t1·t6·t7 측정.
- 오인페 GAIN이 크게 다른 입력(−30 dBFS vs −6 dBFS 피크)에서 출력 음량 차이 ≤ 4 dB(레벨러 수렴 후) — Task 2 테스트.
- 엔진 전환(VER2 ↔ mode3, VER1 ↔ mode3) 중 클릭 없음, VER1·VER2 무전환 경로 비트 동일 — Task 3.
- 파일 꼬리: 노래가 갑자기 끝나도 리버브가 자연스럽게 사라지고 최대 2 s에서 잘림 없이 페이드 — Task 4.
- 클리핑 경고가 녹음만 할 때(듣기 OFF, PortAudio 녹음)도 뜨는지 — Task 4/5.

---

### Task 1: 이펙트 블록 (`vocal_fx.h`)

**Files:** Create `/home/shannon/__dev/trap-autotune/src/dsp/vocal_fx.h`, `/home/shannon/__dev/trap-autotune/tests/test_vocal.cpp`; Modify `scripts/test-dsp-wsl.sh` (test_vocal 빌드·실행).

**Interfaces — Produces** (namespace `ta::fx`, 모두 `float tick(float)` 또는 명시된 형태, `reset()`, 생성자 `(double rate, …)`):
`Biquad` (HPF/LPF/peak/notch/shelf 설계 정적 함수), `Expander` (노이즈 플로어 자동 추적, `gainDb()` 진단), `AutoLevel` (`setHintDb(float voicedRmsDb)`, 무음 고정), `DynamicLowShelf`, `DeEsser(lowHz, highHz, maxDb)`, `Comp1176`, `LevelerLA2A(targetGrDb)`, `Saturator` (2배 오버샘플 IIR 하프밴드), `Exciter`, `Limiter` (1 ms lookahead, `latency()` = 48 @48k). 수치는 설계 체인 표.

- [ ] **Step 1: 실패하는 테스트** (`test_vocal.cpp`, test_classic.cpp의 CHECK/톤 헬퍼 패턴)
  - `expander_reduces_noise_without_pumping`: 노이즈(−60 dBFS) 2 s → 감쇠 ≥ 10 dB, 100 ms 창 RMS 변동 ≤ 1 dB; 이어서 −20 dBFS 톤 → 감쇠 0 ±0.5 dB (attack 내).
  - `hum_notch_cuts_60hz`: 60 Hz 사인 → ≥ 20 dB 감쇠; 1 kHz ±0.5 dB (HPF+노치 직렬).
  - `deesser_cuts_sibilance_only`: 6.5 kHz 버스트 −10 dBFS → ≥ 3 dB 감쇠; 1 kHz 톤 ±0.5 dB.
  - `compressors_reduce_dynamic_range`: −6/−24 dBFS 교대 톤 → 출력 차 ≤ 입력 차 − 6 dB; NaN 없음.
  - `autolevel_converges_and_holds_in_silence`: −30 dBFS 유성 톤 6 s → 출력 −18 ±2 dBFS; 이후 무음 2 s 동안 게인 변화 ≤ 0.5 dB; `setHintDb(-30)`이면 첫 100 ms부터 ±3 dB.
  - `limiter_ceiling`: +6 dBFS 피크 신호 → 출력 |x| ≤ 0.891 (−1 dBFS), 지연 = 48.
  - `saturator_and_exciter_are_gentle`: 1 kHz −12 dBFS → THD 0.5–4 %; 무음 입력 → 출력 0(쉭 소리 없음).
  - `blocks_are_block_size_invariant`: 각 블록 체인을 1/37/480 샘플 블록으로 → 비트 동일.
- [ ] **Step 2: 실패 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: `vocal_fx.h` 없음으로 컴파일 실패.
- [ ] **Step 3: 구현.**
- [ ] **Step 4: 통과 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: 전부 PASS(측정값 출력).
- [ ] **Step 5: 커밋** — `feat: real-time vocal effect blocks for mode3`

### Task 2: `VocalChain` (체인 · 리버브 · 딜레이 · 프리셋)

**Files:** Create `/home/shannon/__dev/trap-autotune/src/dsp/vocal_chain.h`; Modify `tests/test_vocal.cpp`.

**Interfaces:** Consumes Task 1 블록, `ta::ClassicTune`/`ClassicParams`. Produces:
`class ta::VocalChain { explicit VocalChain(double rate); void setLevel(int level /*0 off-passthrough, 1 ON, 2 MAX*/); void setKey(int tonic, bool minor); void setLevelHint(float voicedRmsDb); void reset(); void process(const float* in, float* out, std::size_t n); std::int64_t latency() const; const TuneState& state() const; int keyTonic() const; };`
- 순서: HPF+DC → 험 노치 → 익스팬더 → AutoLevel → ClassicTune → 감산 EQ → 다이내믹 로우쉘프 → 디에서 A → Comp1176 → LevelerLA2A → Saturator → Exciter → 가산 EQ → 디에서 B → [센드: 디에서 → FDN 8라인 리버브 → 리턴 HPF 250/LPF 7k] (+MAX: 딜레이 250 ms·fb 20 %·HPF 300/LPF 5k·덕킹) → 합산 → 고정 메이크업 → Limiter.
- ON/MAX의 튠 값은 설계 ON/MAX 표(ON = VER2 ON 값, MAX = Retune 0/0/0/무시 끔/3c). level 0이면 출력 = 지연 보정된 입력(체인 미적용, `latency()`만큼 지연).

- [ ] **Step 1: 실패하는 테스트**
  - `chain_latency_budget`: `latency()` == ClassicTune 지연(8) + Limiter(48) ± 오버샘플 지연(≤ 16) → ≤ 72 샘플.
  - `chain_block_size_invariant`: 하모닉 톤+노이즈+치찰 합성 4 s, 블록 1/37/144/480/65536 → 비트 동일 (ON, MAX 둘 다).
  - `chain_levels_match_across_gain`: 같은 합성 노래를 −30 dBFS 피크와 −6 dBFS 피크로 → 레벨러 수렴 후(4 s 이후) 출력 RMS 차 ≤ 4 dB, 피크 ≤ −1 dBFS.
  - `chain_reverb_tail_decays`: 0.5 s 톤 후 무음 → 꼬리가 있고(200 ms 후 > −50 dBFS) 2 s 안에 −60 dBFS 아래. MAX는 250 ms 간격 딜레이 반복이 보임(자기상관 피크 250 ±2 ms).
  - `chain_tunes_pitch`: 30c 낮은 220 Hz 유지음 → ON·MAX 출력 음정이 목표 ±10c(0.5 s 이후).
  - `chain_silence_stays_silent`: 디지털 무음 → 출력 0 또는 < −90 dBFS(디노멀 없음, NaN 없음).
- [ ] **Step 2: 실패 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: `vocal_chain.h` 없음.
- [ ] **Step 3: 구현.**
- [ ] **Step 4: 통과 확인** — Run: `scripts/test-dsp-wsl.sh` / Expected: 전부 PASS.
- [ ] **Step 5: 커밋** — `feat: mode3 vocal chain with reverb, delay and presets`

### Task 3: C API v7 · 엔진 2 · DLL · 게이트 · 실제 테이크 측정

**Files:** Modify `src/api/ta_autotune.h/.cpp`, `src/dsp/engine_switch.h` (엔진 3개), `src/platform/windows/wasapi_engine.cpp/.h`, `tests/test_classic.cpp` 또는 `tests/test_vocal.cpp`; Modify `/home/shannon/__dev/opic-voice-recorder/.superpowers/testdata/ver1_gate.py` (VER2 케이스 추가, 저장소 밖).

**Interfaces:** Consumes `ta::VocalChain`. Produces (C ABI v7):
`ta_set_engine(t, 2)` = mode3; `TA_API void ta_set_level(ta_tuner*, int32_t level)` (엔진 2의 ON/MAX; 엔진 0·1에는 영향 없음); `TA_API void ta_set_level_hint(ta_tuner*, float voiced_rms_dbfs)`; `ta_monitor_set_engine(2)`, 엔진 2의 라이브 레벨은 기존 `ta_monitor_set_tune(level, tonic, minor)`의 level. `ta_latency`/`ta_state`/`ta_key`는 엔진 2 위임.

- [ ] **Step 1: 실패하는 테스트** — `api_engine2`: `ta_version()==7`; 엔진 2 + `ta_set_level(1)` 출력 == `VocalChain` 직접 출력(비트); 엔진 0·1 출력 == 이번 변경 전(기존 api_engine_switch 그대로 통과). `engine_switch` 테스트에 1↔2, 0↔2 전환 클릭 없음(샘플 계단 ≤ 2× 입력 최대 계단).
- [ ] **Step 2: 실패 확인** — `scripts/test-dsp-wsl.sh` FAIL.
- [ ] **Step 3: 구현** (엔진 2 튜너는 `start()`에서 미리 생성, 라이브는 활성 엔진만 실행).
- [ ] **Step 4: WSL 통과**, **Step 5:** `scripts/build-windows.sh` 성공.
- [ ] **Step 6: 게이트** — `ver1_gate.py`를 baseline-v6 DLL vs 새 DLL로: VER1 48케이스 + VER2(엔진 1, 4개 프리셋 값) 케이스 전부 비트 동일, 마지막 줄 `GATE: PASS`.
- [ ] **Step 7: 측정** — 새 DLL 엔진 2 ON/MAX로 t1·t6·t7 원본(`.superpowers/testdata/audio/*_raw.wav`)을 오프라인 처리(앱과 같은 청크, `ta_set_level_hint` = 앞 3 s 유성 RMS), 전후 스펙트럼 중심·5 kHz 이상 에너지 비율·LUFS(근사)·피크·무음 구간 잡음 레벨 표를 보고. 결과 WAV는 스크래치패드에만.
- [ ] **Step 8: 라이브 스모크** — `scripts/run-windows.sh trap_passthrough run --in 0 --out 1 --mode exclusive --seconds 5` glitch 0(장치 사용 중이면 보고만).
- [ ] **Step 9: 커밋** — `feat: C API v7 with the mode3 vocal chain engine`

### Task 4: 앱 래퍼 · 파일 렌더 · 클리핑 감지

**Files:** Modify `speaking_recorder/autotune.py`, `speaking_recorder/monitoring.py`, `speaking_recorder/recording.py`, `speaking_recorder/native/ta_autotune.dll`(Task 3 dist 복사 — 첫 구현 단계), `tests/test_autotune.py`, `tests/test_monitoring.py`, `tests/test_recorder.py`.

**Interfaces:** Consumes C ABI v7. Produces:
- `autotune.py`: `ta_version() == 7` 확인(버전 확인을 심볼 선언보다 먼저 — 기존 규칙); `VER3` = mode3(엔진 2), `PRESETS`의 VER3 행 삭제; `AutoTune(..., version=VER3)` → `ta_set_engine(2)` + `ta_set_level(level)`; `tune_file(..., version=VER3)`는 앞 3 s 유성 RMS(간단 에너지 게이트, −45 dBFS 이상 프레임)로 `ta_set_level_hint` 후 렌더, 끝에서 출력이 −60 dBFS 아래로 떨어질 때까지 최대 2 s 꼬리 추가(마지막 50 ms 페이드), 길이 검사는 VER3에서 `total ≤ n ≤ total + 2 s`. `NativeMonitor.set_tune(level, key, version)`: VER3이면 엔진 2(프리셋 전송 없음).
- `recording.py`: `Recorder.take_peak() -> float` (0.0–1.0, 콜백에서 청크 최대 절댓값 누적, 읽으면 0으로) — 기존 이벤트·파일 동작 불변.
- `monitoring.py`: 변화 없음 외 버전 전달(필요 시).

- [ ] **Step 1: 실패하는 테스트**
  - `test_autotune.py` (Windows): `test_dll_is_version_7`; `test_ver3_take_has_reverb_tail_and_is_mixed` — 1 s 합성 노래 WAV → 결과 길이 total < n ≤ total + 2 s, 마지막 샘플 ≈ 0, 피크 ≤ −1 dBFS; `test_ver1_and_ver2_unchanged` — 같은 WAV를 VER1/VER2로 튠한 결과가 baseline-v6 DLL 결과와 바이트 동일(테스트가 baseline DLL을 찾을 수 없으면 skip — 경로 `.superpowers/testdata/baseline-v6`).
  - `test_monitoring.py`: VER3 set_autotune → FakeNative 호출에 engine 2, classic 프리셋 없음.
  - `test_recorder.py`: `test_take_peak_reports_and_resets` — FakeAudio로 0.9 진폭 블록 → `take_peak()` ≥ 0.89, 두 번째 호출 0.0.
- [ ] **Step 2: 실패 확인**, **Step 3: 구현**, **Step 4: WSL + Windows 통과**.
- [ ] **Step 5: 커밋** — `feat: mode3 engine, mixed take rendering and input peak tracking`

### Task 5: UI · 클리핑 경고 · 문서 · 바탕화면

**Files:** Modify `speaking_recorder/ui/app.py`, `speaking_recorder/ui/song_view.py`(필요 시), `tests/test_gui.py`, `README.md`, `docs/architecture.md`.

**Interfaces:** Consumes `Recorder.take_peak()`, `Monitor.take_peak()`, VER3 = mode3.
- `poll()`: 녹음 중이면 `recorder.take_peak()`, 듣기 중이면 `monitor.take_peak()`(기존 레벨 미터 값 재사용) 중 큰 값이 ≥ 0.891(−1 dBFS)이면 `view.status`에 `"입력이 너무 커요 · 오인페 GAIN을 낮춰 주세요"`를 3 s 유지(녹음 상태 문구 위에 덮어쓰고 3 s 뒤 원래 문구로). 영어 모드도 동일(녹음 중).
- F1 안내의 Ctrl+U 줄과 README·architecture에 VER3 = mode3 프로 보컬 체인 설명(체인 순서·근거·지연·파일 꼬리·클리핑 경고).

- [ ] **Step 1: 실패하는 테스트** (`test_gui.py`) — `test_clipping_warning_shows_and_clears`: 녹음 중 fake 피크 0.95 → 상태 문구에 경고, 3 s(after 루프 진행) 뒤 "녹음 중" 복귀; 피크 0.5 → 경고 없음. `test_ver3_is_mode3`: VER3 ON → `monitor.version == 3`, FakeNative 호출 engine 2.
- [ ] **Step 2: 실패 확인**, **Step 3: 구현**, **Step 4: Windows + WSL 통과**.
- [ ] **Step 5: 문서**, **Step 6: build.bat** (`Installed:`·`Shortcut:` 확인), **Step 7: 커밋** — `feat: mode3 button, input clipping warning and docs`
