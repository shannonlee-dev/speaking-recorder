# 아키텍처와 변경 원칙

이 앱은 **로컬 녹음 엔진에 Windows 데스크톱 UI를 붙인 구조**다.
분리 기준은 줄 수보다 변경 이유다. 녹음 안정성, 파일 형식, 장치 표시 정책,
운영체제 연동, 화면 배치를 각각 독립적으로 바꿀 수 있게 한다.

## 디렉터리 구조

```text
main.py                     실행 진입점과 기존 import 호환
speaking_recorder/
├── __init__.py             GUI 없는 공개 API: Recorder, RecordingResult
├── __main__.py             python -m speaking_recorder 실행
├── app.py                  Windows 확인, DPI 설정, Tk와 sounddevice 조립
├── metadata.py             앱 이름
├── autotune.py             노래 모드 오토튠: native/ta_autotune.dll(C ABI) 래퍼, VER1(하드튠)·VER2(Classic 엔진 프리셋, PRESETS)·VER3(mode3 프로 보컬 체인, DLL 엔진 2), 테이크 튜닝·원본 .raw 보존
├── native/                 ta_autotune.dll (~/__dev/trap-autotune에서 빌드한 오토튠 DSP: HardTune·Classic·mode3 엔진 + 노이즈 게이트, C ABI v8)
├── monitoring.py           노래 모드 라이브 모니터링(녹음과 독립된 WASAPI 저지연 duplex 스트림)
├── modes.py                영어·노래 모드별 저장 폴더와 설정 파일 이름
├── recording.py            녹음 수명 주기, 작업 스레드, 이벤트
├── wav.py                  파일명 충돌 방지, PCM 기록, WAV 마무리
├── devices.py              마이크 목록 정리와 기본 장치 선택
├── settings.py             설정 읽기와 원자적 저장
├── windows.py              Known Folder, 마이크 권한, 재생, 탐색기, DPI
└── ui/
    ├── launcher.py         첫 화면 모드 선택(캔버스 애니메이션)
    ├── app.py              사용자 입력, 화면 상태, 이벤트 소비
    ├── view.py             영어 모드 위젯 소유와 화면 배치
    └── song_view.py        노래 모드 스테이지(레코드 원 버튼, 오토튠 VER1/VER2/VER3 버튼 각 OFF/ON/MAX + SELF 버튼 OFF/ON·하나만 켜짐, 노이즈 게이트 체크, Takes 목록 튠/게이트 배지). 같은 컨트롤러를 쓰며 없는 컨트롤은 None
tests/                      실제 WAV·파일 I/O, Windows GUI, 의존 경계 검사
scripts/                    아이콘 생성과 배포 ZIP 검증·생성
assets/                     앱·폴더 아이콘 원본
licenses/                   외부 구성 요소 라이선스 원문
docs/                       유지보수 문서
Speaking_Recorder.spec          버전 관리하는 EXE 빌드 명세
build.bat                   사용자가 실행하는 Windows 빌드 진입점
install-*.ps1               사용자가 실행하는 설치 진입점
build/, dist/               생성물, Git 제외
```

프로젝트 루트에서 바로 실행하고 빌드하는 현재 흐름을 유지하므로 패키지도 루트에 둔다.
패키지 배포가 필요해지면 그때 설치 메타데이터와 `src/` 전환을 함께 검토한다.

## 의존 방향

```mermaid
flowchart TD
    Entry[main.py / __main__.py] --> Bootstrap[app.py]
    Bootstrap --> UI[ui/app.py]
    Bootstrap --> Windows[windows.py]
    UI --> View[ui/view.py]
    UI --> Recorder[recording.py]
    UI --> Devices[devices.py]
    UI --> Settings[settings.py]
    UI --> Windows
    Recorder --> WAV[wav.py]
```

- `recording.py`, `wav.py`, `devices.py`, `settings.py`는 UI와 Windows 모듈을 import하지 않는다.
- `sounddevice`는 시작 지점에서 생성해 `Recorder`에 전달한다. 테스트에서는 같은 호출 형태의 가짜 오디오 장치를 전달한다.
- `view.py`는 위젯을 소유하며 전달받은 콜백만 호출한다. 녹음, 설정 저장, 스레드 생성은 하지 않는다.
- `ui/app.py`는 화면 상태와 사용자 의도를 연결한다. WAV 헤더나 PortAudio 콜백을 다루지 않는다.
- 첫 화면 `ModeLauncher`가 모드를 고르면 같은 `RecorderApp`이 그 모드의 폴더와 설정 파일로 열린다. 영어는 `Speaking_Recordings`·`settings.json`, 노래는 `Song_Recordings`·`song-settings.json`을 쓴다.
- 노래 모드 듣기는 우선 DLL의 C++ WASAPI 엔진(`autotune.NativeMonitor`)을 쓴다: 마이크 독점(가능할 때), 헤드폰 공유, 오토튠은 오디오 스레드 안에서 처리. 마이크를 독점하는 동안 녹음기는 `NativeCaptureAudio`(sounddevice와 같은 모양의 어댑터)로 엔진의 마이크 샘플을 받는다. 녹음 중 듣기를 끄면 엔진은 멈추지 않고 음소거만 하며, 녹음이 끝난 뒤 멈춘다. 엔진을 시작할 수 없으면 PortAudio 경로로 자동 전환한다.
- PortAudio 대체 경로의 듣기는 녹음 엔진과 별도 스트림이다. 이 경로의 실패·중단은 녹음과 WAV 파일에 영향을 주지 않는다. 이 경로는 마이크를 독점하지 않는다(독점하면 녹음 스트림이 막힌다). 마이크 독점은 위의 C++ 엔진만 하며, 그동안 녹음은 `NativeCaptureAudio`로 같은 엔진의 원본 샘플을 받는다.
- 노래 모드의 듣기와 오토튠은 버전별 버튼 세 개(`RecorderApp.toggle_listen(version)`, VER1 하드튠·VER2 Classic·VER3 mode3, 각 OFF/ON/MAX)이며 한 번에 하나만 켜진다. 다른 버전을 누르면 그 버전 ON, 켜진 버전을 누르면 ON → MAX → OFF. ON/MAX가 듣기 엔진을 켜고, 엔진이 스스로 멈추면 버튼은 OFF로 돌아간다(들리는 것 = 버튼 표시, 고른 버전은 유지). 원래 목소리는 오디오 인터페이스의 Direct Monitor가 맡는다. 녹음 시작 때 `(version, level, key)`를 테이크용으로 고정한다. 입력 피크(녹음 중 `Recorder.take_peak()`, 듣기 중 `Monitor.take_peak()`)가 −1 dBFS(0.891) 이상이면 `RecorderApp.check_clipping`이 상태 문구를 "입력이 너무 커요 · 오인페 GAIN을 낮춰 주세요"로 3 s 덮어쓴다(영어 모드 녹음 중 포함).
- 오토튠은 녹음 엔진을 거치지 않는다. 녹음은 항상 원본을 저장하고, 저장이 끝난 뒤 별도 스레드가 튠한 파일을 임시 파일로 만들어 검증한 다음 원본을 `.raw/`로 옮기고 교체한다. 실패하면 원본이 그대로 남는다. 실시간 듣기와 파일은 같은 DSP(블록 크기와 무관하게 동일 출력)라 VER1·VER2는 들은 소리와 저장된 소리가 같다. VER3(mode3)도 같은 체인·같은 블록 크기 불변이지만 시작 상태가 다르다: 파일 렌더는 오토 레벨을 테이크 전체의 유성 RMS(`autotune.voiced_rms_dbfs`: 90 Hz HPF, 20 ms 프레임, 95번째 백분위 프레임에서 20 dB 안쪽·−50 dBFS 이상만 파워 평균)로 시작하고, 라이브는 녹음 전부터 돌던 오토 레벨 값으로 시작한다(내릴 땐 τ 0.4 s로 빠르게, 올릴 땐 τ 3 s로 느리게 따라가 몇 초 안에 비슷해짐). 또 mode3 파일은 리버브·딜레이 꼬리를 최대 2 s 더 담는다. 듣기 대체 경로(PortAudio)의 클리핑 피크는 튠·믹스 전 원본 입력에서 잰다.
- 노이즈 게이트(`ta::fx::NoiseGate`, C ABI v8)는 마이크 입력 직후·튠 엔진 앞에 있다: 실시간은 WASAPI 엔진의 드리프트 FIFO 뒤(`ta_monitor_set_gate`, 레벨 0인 SELF에도 걸림), 파일은 `ta_tuner` 안(`ta_set_gate`). 캡처 탭(`NativeCaptureAudio`)은 게이트 전 원본이라 `.raw/` 원본은 항상 원본이다. 노래 모드 테이크는 튠 또는 게이트가 켜져 있으면 녹음 후 같은 경로(`autotune.apply_to_take`, 임시 렌더 → `.raw/` → 교체)로 처리되고, 게이트만이면 mode3 레벨 0(입력 지연 = 비트 동일) + 게이트로 렌더한다. 무엇을 적용했는지는 `.raw/<이름>.json`(`{"tune", "gate"}`)에 남기고 `autotune.take_processing`이 배지(튠/게이트)로 읽는다(기록 없는 옛 원본은 튠). 파일 렌더는 게이트 바닥을 테이크의 20 ms 프레임 RMS 10번째 백분위(−80 ~ −45 dBFS)로 시작하고 닫힌 상태로 출발하며, 실시간은 녹음 전부터 돌던 상태로 시작한다. 게이트 켜기/끄기는 `song-settings.json`의 `noise_gate`(기본 참, `settings.load_noise_gate`/`save_noise_gate`, 다른 키 보존)이고 녹음 시작 때 `gate_take`로 고정한다. SELF는 별도 엔진이 아니라 듣기 켜짐 + 튠 레벨 0(DLL이 있으면 mode3 레벨 0)이며 UI 상수 `song_view.SELF = 0`이다.
- 공용 `utils.py`나 거대한 `constants.py`를 만들지 않는다. 기능과 상수는 책임을 가진 모듈에 둔다.
- 새 추상 클래스나 계층은 실제 대체 구현이 필요해질 때 추가한다.

## 스레드와 파일 소유권

1. 오디오 콜백은 PCM 바이트를 크기 제한 큐에 넣는다. 파일과 Tk 위젯에는 접근하지 않는다.
2. 녹음 작업 스레드 하나가 오디오 스트림과 WAV 파일을 연 뒤 끝까지 소유한다.
3. 종료 시 스트림을 먼저 정지하고 남은 큐를 저장한 다음 WAV 헤더를 확정한다.
4. UI 스레드는 `root.after`로 이벤트를 소비하고 위젯을 갱신한다. 마이크 조회도 별도 작업 스레드에서 수행한다.
5. 저장 오류가 나면 성공한 블록까지만 보존한다. 새 녹음은 기존 파일을 덮어쓰지 않는다.
6. 녹음 중 종료·삭제 결정은 UI 정책이다. 녹음 엔진은 먼저 파일을 마무리하고 결과를 반환한다.

## 다른 앱에서 사용하는 경계

```python
from pathlib import Path

import sounddevice
from speaking_recorder import Recorder

recorder = Recorder(sounddevice)
recorder.start(Path("recordings"), device=0)  # 실제 입력 장치 인덱스 사용
# 호출 앱이 자신의 이벤트 루프에서 recorder.events를 소비한다.
# 종료 요청: recorder.stop()
```

- `start(folder, device)`는 비동기다. 반환 직후 마이크가 열렸다고 가정하지 않는다.
- `events`의 `("started", {"rate": int, "started": float})`는 스트림 시작을 알린다. 시각은 `time.monotonic()` 기준이다.
- `stop()`은 종료 요청만 한다. UI 스레드에서 완료될 때까지 기다리지 않는다.
- `("finished", RecordingResult)`를 받은 뒤 파일을 읽는다. `path`가 없을 수 있고 `error`와 `playable`을 함께 확인해야 한다.
- `finished`는 작업 스레드의 마지막 이벤트다. 다시 시작하기 전 `thread.is_alive()`가 거짓인지 확인한다. GUI가 없는 호출자는 `thread.join()`을 쓸 수 있다.
- 큐는 소비자 하나를 전제로 한다. 여러 소비자가 동시에 읽으면 이벤트가 분산된다.
- 공개 API는 `speaking_recorder.Recorder`와 `RecordingResult`다. 기존 `main.Recorder` import도 유지한다. UI 내부 위젯은 `RecorderApp.view`에 있다.

이는 같은 Python 프로세스에서 사용할 수 있는 경계다. **다른 프로세스가 EXE를 제어하는 IPC/API는 아직 구현하지 않았다.** 필요해지면 별도 어댑터를 추가하고 같은 녹음 엔진을 사용한다.

## 변경과 검증 기준

- 녹음·저장 변경: 실제 WAV를 다시 읽는 테스트로 샘플, 종료 직전 데이터, 오류 시 보존을 확인한다.
- UI 변경: Windows Tk 테스트로 단축키, 상태 전환, 종료 선택, 창 크기를 확인한다.
- 모듈 변경: GUI·Windows·오디오 드라이버 없이 핵심 패키지를 import하는 경계 테스트를 유지한다.
- 배포 변경: Windows EXE를 빌드하고 `scripts/package_release.py`로 라이선스 원문과 ASIO 제외 여부를 확인한다.
- 소스 실행과 EXE 실행에서 모두 아이콘을 찾을 수 있어야 한다. 소스 기준 경로와 PyInstaller 추출 경로를 구분한다.
- 네트워크 전송 기능은 없다. 녹음 파일과 설정은 사용자 PC에 저장한다.
