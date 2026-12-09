# 아키텍처

녹음 코어(`core/`)에 튠 엔진(`tune/`)과 Tk 화면(`ui/`)을 붙인 구조다.
코어는 화면도 Windows API도 모른다. 오디오 장치는 밖에서 넘겨받는다(앱에서는 `sounddevice`, 테스트에서는 가짜 객체).

## 구조

```text
speaking_recorder/
├── __main__.py        진입점(python -m speaking_recorder, EXE 스크립트): DPI, Tk, sounddevice 조립
├── config.py          APP_NAME, 모드(ENGLISH·SONG: 폴더·설정 파일 이름), 설정 읽기·원자적 저장
├── windows.py         Known Folder, 마이크 권한, DPI, 재생·볼륨, 탐색기, 휴지통
├── core/              GUI·Windows·드라이버 import 금지 (tests/test_architecture.py)
│   ├── devices.py     마이크 목록, 모니터 입력(같은 마이크의 WASAPI 쌍)·출력 후보
│   ├── recorder.py    Recorder: 작업 스레드 하나가 스트림과 WAV(+ MR)를 소유, 이벤트 큐로 보고
│   ├── wav.py         파일명 예약(배타적 생성), PCM 기록, 실패 시 성공한 블록까지 복원
│   ├── takes.py       테이크 목록, 숨김 .raw(원본·처리 기록)와 .mr(MR·믹스 기록) 위치
│   ├── mix.py         믹스(audioop, 32-bit 여유): 목소리를 MR 타임라인에 배치, 재생(Player), 파형, 내보내기
│   └── monitor.py     라이브 듣기: DLL 엔진 우선, 실패하면 PortAudio duplex 스트림
├── tune/              튠과 MR 녹음: ta_tune.dll 바인딩
│   ├── native.py      DLL 로드(C ABI v11), AutoTune(스트림 하나), NativeMonitor, NativeCaptureAudio, LoopbackCapture
│   ├── render.py      테이크 오프라인 튠(tune_file, apply_to_take), mode3 레벨 힌트와 잔향 꼬리
│   ├── notes.py       음 이름, 음정 설명, 비트 키 스케일
│   └── ta_tune.dll
└── ui/
    ├── theme.py       색, hex_mix, 창 배치, 앱 아이콘, Song 패널 색과 버튼
    ├── launcher.py    첫 화면 모드 선택
    ├── controller.py  RecorderApp: 두 모드가 공유하는 컨트롤러
    ├── english.py     English 화면(RecorderView)
    ├── library.py     English 라이브러리(LibraryView)
    ├── song.py        Song 스테이지(SongView): 레코드 원, 튠 버튼, 피치 화면
    ├── song_takes.py  Song 테이크 목록(SongTakes): 탭하면 재생, MR이 있으면 믹스 창
    └── mixer.py       믹스 창(MixerWindow): 트랙별 볼륨·M·S·파형, 싱크, 내보내기
tests/                 모듈별 테스트(test_<모듈>.py), Windows에서 실행
scripts/               배포 ZIP 검증, 바로가기·폴더 아이콘 설치
assets/ licenses/      아이콘, 외부 라이선스 원문
```

의존 방향: `ui → tune, core, config, windows`, `tune → core.takes`, `core.monitor → tune`(함수 안에서 늦게 import). 코어는 MR 소스를 덕 타이핑으로 받으므로 `tune`을 import하지 않는다.
공용 `utils.py`나 거대한 상수 파일을 만들지 않는다. 상수는 그것을 쓰는 모듈에 둔다.

## 규칙

**녹음**
1. 오디오 콜백은 PCM을 크기 제한 큐에 넣기만 한다. 파일과 위젯에 손대지 않는다.
2. 녹음 작업 스레드 하나가 스트림과 WAV를 열고 끝까지 소유한다. 종료 때는 스트림을 먼저 멈추고, 남은 큐를 쓰고, 헤더를 확정한다.
3. UI 스레드는 `root.after` 폴링으로 이벤트를 받는다. 마이크 조회와 테이크 스캔도 별도 스레드에서 한다.
4. `Recorder.start`는 비동기다. `("started", …)`를 받기 전에는 마이크가 열렸다고 가정하지 않는다. 파일은 `("finished", RecordingResult)` 뒤에 읽는다.

**듣기(Song)**
- `NativeMonitor`(DLL의 C++ WASAPI 엔진)가 우선이다. 마이크는 가능하면 독점, 헤드폰은 공유하고, 튠은 엔진의 오디오 스레드에서 돈다. 엔진은 48 kHz 고정이라 입출력 장치 모두 48 kHz여야 한다.
- 엔진이 마이크를 독점하면 녹음기는 `NativeCaptureAudio`로 같은 샘플을 받는다. 녹음 중 듣기를 끄면 엔진은 음소거만 하고 녹음이 끝난 뒤 멈춘다.
- 엔진을 못 쓰면 PortAudio 경로로 바뀐다. 이 경로는 녹음과 별도 스트림이고 마이크를 독점하지 않는다.
- 튠 버튼은 한 번에 하나만 켜진다. ON/MAX가 듣기를 켜고, 엔진이 스스로 멈추면 버튼은 OFF로 돌아간다. SELF는 별도 엔진이 아니라 mode3(VER3) 레벨 0이며 UI 상수 `song.SELF = 0`이다.

**MR(Song)**
- 녹음을 시작하면 `tune.LoopbackCapture`가 DLL의 process loopback으로 이 프로세스 트리를 뺀 PC 소리를 48 kHz 스테레오로 받는다. 그래서 모니터(같은 프로세스) 소리는 MR에 들어가지 않는다.
- 녹음 작업 스레드가 MR도 소유한다. 마이크보다 먼저 시작하고 50 ms마다 읽어 `.mr/<이름>.wav`에 쓰고, 마이크와 함께 멈춘다. MR 실패는 테이크를 실패시키지 않는다(`RecordingResult.backing_error`). 디지털 무음 MR은 지운다.
- 정렬: DLL 캡처의 프레임 k는 `start_time + k/48000`(QPC, `time.perf_counter`와 같은 시계)이고 재생이 없는 구간은 무음으로 채운다. 녹음기는 목소리 시작 시각을 `.mr/<이름>.json`에 `voice_start_ms`로 남긴다. DLL 모니터로 녹음하면 장치가 찍은 첫 프레임 시각(`ta_monitor_tap_start_time`)을 쓰고, PortAudio로 녹음하면 첫 콜백 시각에서 블록 길이를 뺀다. DLL 탭은 장치 위치로 끊긴 프레임을 알아내 무음으로 채우므로 입력이 끊겨도 목소리가 MR보다 앞당겨지지 않는다(채운 길이는 `voice_gaps_ms`). 믹스는 `LATENCY_MS`를 빼고 사용자의 싱크를 더해 목소리를 놓는다. 11 ms는 다른 앱이 낸 클릭을 헤드폰 누설로 마이크가 들은 측정값(MiniFuse, 두 녹음 경로, 10회: −4–26 ms, 한 테이크 안에서는 0.1 ms 이내로 일정)의 가운데다. 120초 측정에서 마이크와 MR 사이의 드리프트는 없었다.
- 믹스 계산은 표준 라이브러리 `audioop`(C 루프)로 한다. NumPy는 단일 EXE 크기와 시작 시간을 두 배로 늘려 쓰지 않는다(spec에서 제외). Python 3.13부터는 `audioop-lts`가 같은 모듈을 제공한다.
- 믹스 설정(볼륨·뮤트·싱크)은 같은 JSON에 저장된다. 솔로는 저장하지 않는다. 원본 WAV는 바꾸지 않는다. 튠은 목소리 파일만 바꾸므로 MR과의 정렬이 유지된다.

**튠한 테이크**
- 녹음은 항상 원본을 저장한다. 녹음을 시작할 때 튠이 켜져 있었으면, 저장 뒤 별도 스레드가 `tune.apply_to_take`로 임시 파일에 렌더하고 검증한 다음 원본을 `.raw/`로 옮기고 교체한다. 실패하면 원본이 남는다.
- 처리 기록은 `.raw/<이름>.json`(`{"tune": true}`)이다. 기록 없는 옛 원본은 튠으로, 제거된 노이즈 게이트가 남긴 `{"tune": false, "gate": true}`는 `게이트` 배지로 읽는다.
- 라이브와 파일은 같은 DSP라 VER1·VER2는 들은 소리와 저장된 소리가 같다. VER3 파일은 오토 레벨을 테이크 전체의 유성 RMS로 시작하고 잔향 꼬리를 최대 2초 더 담는다.
- DLL의 노이즈 게이트와 노이즈 제거기는 쓰지 않는다(엔진마다 꺼진 채 시작).

## 네이티브 DLL

`tune/ta_tune.dll`은 같은 저자의 별도 프로젝트 [vocal-tune-engine](https://github.com/shannonlee-dev/vocal-tune-engine)(MIT)에서 빌드한다. 엔진: 0 = 하드튠(VER1), 1 = Classic(VER2), 2 = mode3 보컬 체인(VER3). v9에 MR 캡처(`ta_loopback_*`), v10에 키 밖 음 허용(`ta_set_out_of_key`, `ta_monitor_set_out_of_key`)과 탭 시각(`ta_monitor_tap_start_time`, `ta_monitor_tap_filled`), v11에 믹스(`ta_set_mix`, `ta_monitor_set_mix`: 튠 단계를 뺀 mode3 체인을 VER1/VER2의 튠 뒤나 SELF의 생목소리 뒤에 붙임, +51 프레임)가 추가됐다. 믹스 스위치는 `song-settings.json`의 `mix`에 저장된다.
정적 CRT, x64, 런타임 의존성이 없다. VER2 프리셋은 `tune/native.py`의 `PRESETS`에 있어 DLL을 다시 빌드하지 않고 조정할 수 있다.

```bash
(cd ~/__dev/vocal-tune-engine && scripts/build-windows.sh) && cp ~/__dev/vocal-tune-engine/dist/ta_tune.dll speaking_recorder/tune/
```

`tests/test_tune.py`의 옛 DLL 비교 테스트는 `.superpowers/testdata/`(Git 제외)에 기준 DLL이 있을 때만 실행된다.

## 검증

- 녹음·저장 변경: 실제 WAV를 다시 읽는 테스트로 샘플, 종료 직전 데이터, 오류 시 보존을 확인한다.
- UI 변경: Windows Tk 테스트로 단축키, 상태 전환, 종료 선택을 확인한다.
- 배포 변경: `build.bat`가 EXE를 만들고 `scripts/package_release.py`가 고지 원문, DLL 포함, ASIO 제외를 검증한다.
- 아이콘과 DLL 경로는 소스 실행과 PyInstaller 추출 경로(`sys._MEIPASS`)를 모두 처리한다.
