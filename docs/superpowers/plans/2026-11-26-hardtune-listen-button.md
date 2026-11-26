# 하드튠 듣기 버튼 통합 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 노래 모드의 "내 목소리 듣기"와 "하드튠" 버튼을 `OFF → ON → MAX` 버튼 하나("하드튠 듣기", Ctrl+T)로 합친다.

**Architecture:** 엔진 켜기/끄기(`RecorderApp.toggle_monitor`)는 내부 도우미로 남기고, 사용자 동작은 `RecorderApp.toggle_autotune` 하나가 레벨을 바꾸면서 듣기 엔진을 켜고 끈다. 뷰는 버튼 하나(`SongView.listen_button`)와 `set_listen()`만 노출한다. `monitoring.py`·`autotune.py`·DLL은 바꾸지 않는다(이어폰 출력은 공유 모드 유지).

**Tech Stack:** Python 3.12 (Windows), Tkinter, unittest. GUI 테스트는 Windows에서만 실행된다.

**Spec:** `docs/superpowers/specs/2026-11-26-hardtune-listen-button-design.md`

## Global Constraints

- 이어폰 출력은 공유 모드 그대로(다른 앱의 반주가 같이 나와야 한다). `monitoring.py`, `autotune.py`, `native/` 변경 금지.
- 저장 테이크 튜닝은 녹음 시작 때 레벨(`tune_take`)로 — 현행 유지.
- 녹음이 엔진 마이크를 쓰는 중(`recording_via_monitor`) OFF로 바꾸면 음소거만 하고 녹음 후 정지 — 현행 유지.
- 단축키: Ctrl+T만. Ctrl+M 제거. F1 안내에 `Ctrl+T  하드튠 듣기 OFF → ON → MAX` 한 줄.
- 작업 종료 전 AGENTS.md대로 `build.bat --no-pause`로 EXE·바탕화면 링크 갱신.

## Review Focus

- 듣기 시작 실패(출력 장치 사용 중 등): 레벨이 OFF로 되돌아가고 오류창, 버튼 OFF.
- 듣기 중 장치가 빠짐(`poll`이 엔진 정지 감지): 버튼이 OFF로 돌아가 "들리는 것 = 버튼 표시"가 유지된다.
- 출력 장치 목록이 비면(`refresh_outputs`): 버튼 OFF·비활성.
- 하드튠 DLL 없음(`autotune_ready` 거짓): 버튼이 `OFF ↔ ON` 두 단계로 튠 없는 듣기만 켠다.
- 녹음 중 OFF→ON 재진입: 같은 엔진 음소거 해제(엔진 재시작으로 테이크가 끊기면 안 됨).

---

### Task 1: 하드튠 듣기 버튼 하나로 통합

**Files:**
- Modify: `speaking_recorder/ui/song_view.py` (하단 바 115–175행, `set_monitor`/`set_autotune` 242–262행)
- Modify: `speaking_recorder/ui/app.py` (액션 등록 70–80, 단축키 106–150, `update_buttons` 181–200, `refresh_outputs` 208–230, `toggle_monitor`~`toggle_autotune` 232–291, `poll` 430–435)
- Modify: `tests/test_gui.py` (song 모드 테스트 4개)
- Modify: `README.md` 25·27행, `docs/architecture.md`의 song_view 설명

**Interfaces:**
- Produces (view): `SongView.listen_button: tk.Button`; `SongView.set_listen(level: int, listening: bool, enabled: bool) -> None` — 텍스트 `{0:"OFF",1:"ON",2:"MAX"}[level]`, 단 `level == 0 and listening`(DLL 없는 폴백)이면 `"ON"`. 색은 기존 `set_autotune` 규칙(OFF `RAISED`, ON `VIOLET`, MAX `HOT`), 폴백 ON은 `GOLD`. `self.autotune_level = level` 유지(무대 그림이 씀). 액션 키 `"toggle_listen"`. `monitor_button`, `autotune_button`, `set_monitor`, `set_autotune` 삭제.
- Produces (controller): `RecorderApp.toggle_autotune() -> None` = 사용자 동작(버튼·Ctrl+T). `RecorderApp.toggle_monitor()`는 엔진 on/off 내부 도우미로 유지(시그니처 동일).

- [ ] **Step 1: 실패하는 테스트로 기존 테스트 갱신** (`tests/test_gui.py`)

`test_song_autotune_toggle_tunes_the_saved_take`: `autotune_button` → `listen_button`. 첫 Ctrl+T 뒤 추가:
```python
self.assertTrue(song.monitor_on, "ON must start listening")
```
마지막 `toggle_autotune()`(MAX→OFF) 뒤 추가: `self.assertFalse(song.monitor_on)`.
이 테스트는 출력 장치가 있어야 하므로 시작 전에 `song.outputs = [(0, "Headphones")]`, `monitor_output["values"]=["Headphones"]`, `.current(0)`, `song.update_buttons()`를 넣는다(다른 테스트와 같은 방식).

`test_song_mode_monitoring_toggles_alongside_recording`: `song.toggle_monitor()` → `song.toggle_autotune()`, `monitor_button` → `listen_button`, 기대 텍스트 `"ON"`. 장치 분리 뒤 추가:
```python
self.assertEqual(song.autotune_level, 0)
self.assertEqual(song.view.listen_button.cget("text"), "OFF")
```
(FakeAudio 환경에서 `autotune_ready`가 참이면 레벨 1, DLL이 없으면 폴백 — 둘 다 텍스트 `"ON"`.)

`test_muting_the_monitor_mid_take_keeps_the_native_capture_alive`: 첫 `toggle_monitor()` → `toggle_autotune()`; 녹음 중 끄기는 `toggle_autotune()` 두 번(ON→MAX→OFF). 기대값 그대로(`monitor_on` 거짓, `native.running` 참, 마지막 호출 `("gain", 0.0)`).

`test_song_pitch_panel_names_the_sung_note`: `song.toggle_monitor(); song.toggle_autotune()` → `song.toggle_autotune()` 한 번. 마지막 `song.toggle_monitor()` → `song.toggle_autotune()` 두 번.

새 테스트 `test_listen_start_failure_reverts_to_off`:
```python
song.outputs = [(0, "Headphones")]; ...current(0)
with patch.object(song.monitor, "start", side_effect=RuntimeError("busy")):
    song.toggle_autotune()
self.assertEqual(song.autotune_level, 0)
self.assertFalse(song.monitor_on)
self.assertEqual(song.view.listen_button.cget("text"), "OFF")
self.assertTrue(self.errors)
```
새 테스트 `test_ctrl_m_no_longer_toggles_listening`: Ctrl+M 이벤트 후 `monitor_on` 거짓.

- [ ] **Step 2: 실패 확인**

Run (WSL): `WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "$WIN\\.venv-win\\Scripts\\python.exe -m unittest discover -s $WIN\\tests"` (프로젝트 루트에서 실행되도록 `cd /d` 사용)
Expected: `listen_button` AttributeError 등으로 FAIL.

- [ ] **Step 3: 뷰 구현** (`song_view.py`)

하단 첫 줄: `"하드튠 듣기"` 라벨 + `listen_button`(command=`actions["toggle_listen"]`) 하나. `set_listen` 구현, 생성 끝에서 `self.set_listen(0, False, False)`. 상태 초기 문구: `"OFF · 원래 목소리는 오인페 Direct Monitor로"`.

- [ ] **Step 4: 컨트롤러 구현** (`ui/app.py`)

- 액션: `toggle_monitor`/`toggle_autotune` 대신 `toggle_listen=self.toggle_autotune`.
- `on_control_shortcut` 키맵에서 `77: "m"` 삭제, `run_shortcut`의 `"m"` 분기 삭제. `"t"` 분기는 `listen_button` 상태가 disabled가 아닐 때만 `toggle_autotune()`.
- `toggle_autotune()`:
  - `autotune_ready`면 `level=(autotune_level+1)%3`, `monitor.set_autotune(level, key)`(OSError → 기존 오류창 후 return), `want = level != OFF`; 아니면 `level = OFF`, `want = not monitor_on`.
  - `want != monitor_on`이면 `toggle_monitor()`.
  - 켜려 했는데 `monitor_on`이 여전히 거짓(시작 실패)이면 `autotune_level = OFF`, `monitor.set_autotune(OFF, key)`.
  - 아니면 `autotune_level = level`; `monitor_on`이면 `show_monitor_status()`.
  - `update_buttons()`.
- 엔진이 외부 이유로 꺼질 때(`poll`의 장치 분리, `refresh_outputs`의 출력 없음) 도우미 `_listening_lost(message: str)`: `monitor.stop()`, `monitor_on=False`, `autotune_level=OFF`, `monitor.set_autotune(OFF, key)`, `monitor_status.set(message)`, `update_buttons()`. 녹음 중이어도 `tune_take`는 건드리지 않는다.
- `toggle_monitor`의 끄기 문구: `"OFF · 원래 목소리는 오인페 Direct Monitor로"`.
- `show_monitor_status` 문구: `f"하드튠 듣는 중 · {path} · 지연 약 {latency} ms (추정) · 오인페 Direct Monitor는 꺼 주세요"` (레벨 0 폴백이면 앞부분 `"내 목소리 듣는 중"`).
- `update_buttons`: `view.set_listen(self.autotune_level, self.monitor_on, ready)` (`ready` = 기존 정의). `set_key`는 그대로.
- F1 안내: Ctrl+M·Ctrl+T 두 줄을 `"Ctrl+T  하드튠 듣기 OFF → ON → MAX\n"` 한 줄로.

- [ ] **Step 5: 테스트 통과 확인**

Run: Step 2와 같은 Windows 명령, 그리고 WSL `python3 -m unittest discover -s tests`
Expected: 모두 OK (WSL에서는 GUI skip).

- [ ] **Step 6: 문서**

README 25행 `(OFF → ON → MAX, Ctrl+T)` 설명에 "누르면 바로 이어폰으로 하드튠된 목소리를 듣는다(내 목소리 듣기와 통합). 원래 목소리는 오인페 Direct Monitor로" 반영, 27행의 `라이브 모니터링(Ctrl+M)`을 "하드튠 듣기 버튼이 켜는 듣기 엔진" 설명으로 바꾸고 Ctrl+M 삭제. UMC22 실측(공유 출력 약 31~33 ms, 하드튠 별도) 한 줄. `docs/architecture.md` song_view 줄에 "하드튠 듣기 버튼 하나" 반영.

- [ ] **Step 7: Windows 빌드·바탕화면 링크 갱신**

Run: `WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "$WIN\\build.bat --no-pause"`
Expected: `Installed: ...Speaking_Recorder.exe`, `Shortcut: ...Speaking Recorder.lnk` 출력. 앱이 실행 중이면 닫고 재실행.

- [ ] **Step 8: Commit** (사용자가 요청할 때)

```bash
git add speaking_recorder/ui/app.py speaking_recorder/ui/song_view.py tests/test_gui.py README.md docs/architecture.md docs/superpowers/
git commit -m "feat: merge live monitoring and hard tune into one listen button"
```
