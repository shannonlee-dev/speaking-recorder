# 아키텍처

녹음 코어(`core/`)에 튠 엔진(`tune/`)과 Qt 화면(`qtui/`)을 붙인 구조다. 상태 관리(`ui/controller.py`)는 화면 도구를 모른다.
코어는 화면도 Windows API도 모른다. 오디오 장치는 밖에서 넘겨받는다(앱에서는 `sounddevice`, 테스트에서는 가짜 객체).

## 구조

```text
speaking_recorder/
├── __main__.py        진입점(python -m speaking_recorder, EXE 스크립트): DPI, Qt(QApplication·테마), sounddevice 조립
├── config.py          APP_NAME, 녹음 폴더·설정 파일 이름, 설정 읽기·원자적 저장
├── windows.py         Known Folder, 마이크 권한, DPI, 재생·볼륨, 탐색기, 휴지통
├── core/              GUI·Windows·드라이버 import 금지 (tests/test_architecture.py)
│   ├── devices.py     마이크 목록, 모니터 입력(같은 마이크의 WASAPI 쌍)·출력 후보
│   ├── recorder.py    Recorder: 작업 스레드 하나가 스트림과 WAV(+ MR)를 소유, 이벤트 큐로 보고
│   ├── wav.py         파일명 예약(배타적 생성), PCM 기록, 실패 시 성공한 블록까지 복원
│   ├── takes.py       테이크 목록, 숨김 .raw(원본·처리 기록)와 .mr(MR·믹스 기록) 위치
│   ├── pcm.py         16비트 PCM 피크와 audioop 호환 처리
│   ├── levels.py      최근 3초 RMS
│   ├── routes.py      활성 출력·세션 판정, 장치별 재생 경로
│   ├── stereo.py      Chrome 공유와 최종 듣기 스트림
│   ├── gamebar.py     사용자가 지정한 조건에 따른 녹화 예상
│   ├── mix.py         믹스(audioop, 32-bit 여유): 목소리를 MR 타임라인에 배치, 재생(Player), 파형, 내보내기
│   └── monitor.py     라이브 듣기: DLL 엔진 우선, 실패하면 PortAudio duplex 스트림
├── tune/              튠과 MR 녹음: ta_tune.dll 바인딩
│   ├── native.py      DLL 로드(C ABI v13), AutoTune(스트림 하나), NativeMonitor, NativeCaptureAudio, LoopbackCapture
│   ├── render.py      테이크 오프라인 튠(tune_file, apply_to_take), mode3 레벨 힌트와 잔향 꼬리
│   ├── notes.py       음 이름, 음정 설명, 비트 키 스케일
│   └── ta_tune.dll
├── ui/
│   ├── controller.py  RecorderApp 녹음과 모니터링 상태 (Tk 어휘로 화면을 부르지만 Tk를 import하지 않음)
│   ├── routing.py     엔진과 Windows 상태를 읽어 한 번의 화면 갱신에 쓸 경로를 조립
│   └── dialogs.py     알림·질문·파일 선택: 부모가 Qt 위젯이면 Qt, Tk면 tkinter (레거시 테스트)
└── qtui/              PySide6 화면 (디자인: DESIGN.md, 방향: .impeccable/surfaces/)
    ├── theme.py       팔레트(노선 색 역할 고정), Pretendard, 스타일시트
    ├── kit.py         컨트롤러가 쓰는 Tk 호환 래퍼: Root(after·bind·protocol), Var, Action, Combo
    ├── dialogs.py     알림·질문 시트
    ├── console.py     앱 틀(상단 탭, 소리 지도 페이지, 장치 목록, 하단 조작부) 및 출력 관리
    ├── stations.py    Windows 장치 목록, 음량·미터 표시와 클릭 대상
    ├── metro.py       소리 지도(노선도): 노선·역·구간 클릭 판정, 재개 애니메이션
    ├── gamebar.py     녹화 조건과 현재 송출로 예상되는 소리 표시
    ├── app_mixer.py   Windows 앱별 세션 음량과 Volume Booster 제어
    ├── song.py        녹음실(SongView): 녹음 역, 튠 노선 배지, 피치 화면
    ├── song_takes.py  테이크 시간표(SongTakes): 누르면 재생, MR이 있으면 믹스 창
    └── mixer.py       믹스 창(MixerWindow): 트랙별 볼륨·M·S·파형, 싱크, 내보내기
tests/                 모듈별 테스트(test_<모듈>.py), Windows에서 실행
scripts/               배포 ZIP 검증, 바로가기·폴더 아이콘 설치
assets/ licenses/      아이콘, 외부 라이선스 원문
```

의존 방향: `qtui → ui.controller → tune, core, config, windows`, `tune → core.takes`, `core.monitor → tune`(함수 안에서 늦게 import). 녹음기는 MR 소스를 인자로 받고, 모니터만 필요할 때 튠 엔진을 불러온다.
공용 `utils.py`나 거대한 상수 파일을 만들지 않는다. 상수는 그것을 쓰는 모듈에 둔다.

## 소리 지도와 믹서

- `endpoints.py`는 Windows Core Audio에서 활성 입출력 장치, 역할, 피크, 음량과 음소거를 읽는다. 장치 객체는 Qt UI 스레드에서만 보관하고 해제한다.
- 장치는 이름을 해석하지 않고 Windows 속성으로 알아본다. 노드 제목은 하드웨어 이름(`PKEY_DeviceInterface_FriendlyName`, 중복 번호 `2- ` 제거)이고, HDMI·S/PDIF처럼 한 칩의 여러 단자는 엔드포인트 설명을 쓴다. 이어폰·스피커·모니터 표시는 `PKEY_AudioEndpoint_FormFactor`로 정하며, 라인 출력은 그 뒤 연결을 알 수 없으므로 "라인 출력"으로만 쓴다. 마이크와 같은 기기의 출력(오디오 인터페이스, 헤드셋)은 `PKEY_Device_ContainerId`가 같은 장치다(`routes.companion`).
- 기본 출력 선택은 `endpoints.set_default`가 IPolicyConfig(문서화되지 않았지만 Windows 7부터 같은 인터페이스, EarTrumpet·SoundSwitch와 같은 방식)로 eConsole·eMultimedia 역할만 바꾼다. 통신 역할과 CABLE Input은 건드리지 않는다. 사용자가 고를 때만 바꾸고 자동으로 바꾸지 않는다.
- '내 목소리 듣기'는 내 목소리를 들을 이어폰만 고른다(CABLE 제외). 가상 마이크만 켠 동안에는 기억만 하고, 동시 출력 중이면 엔진을 그 장치로 옮긴다(`choose_local`).
- 동시 출력은 DLL v13의 `ta_monitor_start_dual`로 한 번 보정한 소리를 로컬 출력과 CABLE Input에 보낸다. 두 번째 장치는 독립 FIFO로 클록을 보정한다.
- `chrome.py`는 Chrome 창을 소유한 chrome.exe 핸들을 유지한다. DLL v12의 `ta_loopback_start_process`는 지정 PID 트리만 포함하고 0을 거부한다. `core/stereo.py`는 이 소리를 CABLE Input의 별도 공유 스트림에 쓴다. 튠한 목소리와의 합산은 Windows가 한다. 기존 MR용 전체 루프백과 동시에 시작할 수 없다.
- `booster.py`는 표준 입출력으로 VolumeBooster.ConsoleHost와 로컬 JSON을 교환한다. 음성 데이터는 주고받지 않는다. 유휴 상태에서는 응답 후 2초, 출력 신호·모니터·공유·미리듣기·믹서·증폭 사용 중에는 220ms 뒤에 다시 조회한다. 조작과 종료 요청은 대기를 깨운다. 호스트가 출력별 3초 에너지와 앱별 세션을 읽고 증폭 설정을 적용한다. 부모가 종료되어 입력이 닫히면 부스트 엔진이 우회와 음소거를 복구한다.
- 예전 영어 녹음 화면은 컨트롤러 회귀 테스트에서만 `tests/legacy`로 불러온다. 배포 앱의 진입점은 Audio Tower 하나다.

- `core/routes.py`는 Windows에서 활성인 Chrome 출력과 Audio Tower의 공유 상태를 구분한다. CABLE Output의 활성 입력 세션을 수신 앱으로 표시한다. `core/gamebar.py`는 사용자가 고른 조건을 바탕으로 예측하며 Game Bar를 제어하지 않는다.

### 상태와 갱신 비용

- `Monitor.open_outputs`는 시작에 성공한 스트림의 출력 이름만 반환한다. 정지·타임아웃 뒤에는 빈 튜플이다. `ui/routing.py`에서 이 값과 장치 목록, Chrome 공유 및 최종 듣기 상태를 모은다. `core/routes.py`가 열린 경로를 판정하고 콘솔과 녹화 예상 화면이 결과를 공유한다. 같은 이름을 쓰는 여러 장치를 구별하는 데는 한계가 있다.
- Windows 기본 출력은 재생이 잠시 멈춰도 유지된다. 직접 듣기나 최종 듣기의 미터만으로 다른 앱의 경로를 켜지 않는다. Windows에서 Chrome이 CABLE Input에 직접 연결된 경우만 별도 직결선을 그린다. VB-CABLE의 양 끝 중 하나라도 사라지면 공유와 최종 듣기를 중지한다.
- 지도는 표시 값이 같으면 장면과 클릭 영역을 재사용한다. 크기 변경은 다시 계산한다. 장치 목록은 Windows가 같은 객체의 미터 값을 바꾸므로 직전 표시 값과 객체 식별자를 모두 비교한다.
- 녹음실은 표시 중에 녹음이나 피치 추적이 활성화된 경우에만 프레임 타이머를 돌린다. 목록 작업자가 숨김 폴더를 제외하고 녹음과 배지 정보를 읽는다. 화면은 스크롤에 따라 행을 추가하고 재생 상태가 바뀐 행만 갱신한다.
- 믹스 창은 트랙마다 파형 이미지 하나만 보관한다. 크기·화면 배율·싱크·가청 상태가 바뀌면 다시 만든다. 재생 중에만 40ms 타이머로 재생 위치를 그린다. 녹음과 모니터 피크는 PCM을 복사하지 않고 읽고, 음량 적용 시 음수 소수점은 기존처럼 0 방향으로 버린다.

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
- 믹스 계산은 표준 라이브러리 `audioop`(C 루프)로 한다. 내보내기는 1초씩 두 번 읽어 전체 피크를 구한 뒤 같은 음량 배율을 적용한다. Python 3.13부터는 `audioop-lts`가 같은 모듈을 제공한다.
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
- UI 변경: Windows Python에서 Qt offscreen 테스트(`QT_QPA_PLATFORM=offscreen`)로 단축키, 상태 전환, 종료 선택을 확인하고, 화면은 offscreen 캡처로 눈으로 확인한다. `tests/legacy`의 옛 Tk 화면은 컨트롤러 회귀 테스트용으로만 남는다.
- 배포 변경: `build.bat`가 실행 파일과 의존성을 폴더 형태로 만들고 `scripts/package_release.py`가 고지 원문, DLL 포함, ASIO 제외와 ZIP 무결성을 검증한다. 설치 시 새 파일을 모두 복사한 다음 기존 실행 파일과 의존성을 함께 백업하고 교체한다.
- 아이콘과 DLL 경로는 소스 실행과 PyInstaller 추출 경로(`sys._MEIPASS`)를 모두 처리한다.

## 소리 지도 규칙

1. **실제 경로를 따라 그린다.** 신호가 출발한 곳부터 처리 단계, Windows 장치, 확인 가능한 마지막 목적지까지 방향 화살표로 연결한다. 하나의 지도에 통합한다. 설정이 적은 장치와 중간 단계는 작게, 사용자가 조절하는 입력 수치는 크게 그린다.
2. **상태의 근거를 구분한다.** 선택한 출력은 다음 모니터링 대상이다. 현재 열린 모니터와 미리듣기 장치, Windows 활성 세션, 장치 목록과 기본 출력으로 지도 경로를 정한다. 신호가 잠깐 조용해져도 열린 연결을 지우지 않는다. Windows에서 알 수 없는 물리적 연결은 사용자가 지정한 구성으로만 표현한다. 입력을 연 앱이 상대에게 실제로 전달했는지는 알 수 없다.
3. **색과 모양을 함께 쓴다.** 노선 색은 역할이 고정이다(목소리 초록, Chrome·앱 파랑, 가상 마이크 주황, 최종 입력 듣기 보라). 활성 역은 노선 색으로 채운 원과 실선, 대기는 빈 원과 회색 점선(운행 중지), 분리는 회색과 사선 표시로 구분한다. 운행 중인 선에는 진행 방향 표시를 넣는다. 음소거와 조회 실패도 글자로 표시한다. 선이 교차할 때는 틈을 두고, 합쳐지는 선과 구분한다.
4. **분기와 우회를 보존한다.** 동시에 보내는 대상마다 선을 하나씩 그린다. 우회한 하드웨어는 회색으로 경로 밖에 둔다. 소프트웨어 처리와 미리듣기는 실제 가동할 때만 전용 노드 또는 선을 그린다. 장치가 빠지면 남아 있던 활성 선과 클릭 대상도 정리한다. 다시 연결하면 현 상태를 다시 읽는다.
5. **표시가 송출을 켜지 않는다.** 지도 갱신은 사용자의 장치 선택과 송출 상태를 임의로 변경하지 않는다. 미리듣기는 꺼진 상태로 시작한다. 음성·공유·미리듣기 중지와 앱 종료 시 관련 스트림을 닫는다.
6. **변경을 검증한다.** 경로 선택은 `tests/test_routes.py`, 역·구간·클릭·해제는 `tests/test_metro.py`, 오디오 복사는 `tests/test_console.py`에서 검증한다. 장치 교체, 실패, 무음, 음소거, 창 최소 크기를 포함하고 실제 장치에서 확인한 범위를 보고한다.

| 동작 | 표시할 경로 |
| --- | --- |
| 입력 장치 | 마이크 → 입력 장치(하드웨어 이름) → 보정 → 선택한 대상. |
| 오토튠 | 입력 장치와 출력 분기 사이에 오토튠 노드를 둔다. VER1~3 ON/MAX면 노드를 지나고, OFF·SELF면 노드를 회색으로 남기고 위로 돌아가는 우회선(클릭 대상은 그대로 `tune`)을 그린다. 튠 버튼은 마이크를 끄지 않는다(끄기는 `toggle_monitor`). |
| 마이크 꺼짐 | Chrome이 재생 중인 장치가 있으면 그 경로, 없으면 '내 목소리 듣기'에서 고른 장치를 대기로, 그것도 없으면 Windows 기본 출력을 그린다. |
| 출력 줄 | Windows 뒤에 장치 노드를 최대 둘 둔다. 첫 줄은 내 목소리의 장치, 둘째 줄은 Chrome이 재생 중인 다른 장치, 없으면 소리가 나는 장치(기본 출력 먼저), 없으면 기본 출력, 없으면 마이크와 같은 기기의 출력이다(`routes.second_lane`). 장치 미터가 −60 dBFS를 넘고 음소거가 아니면 역을 켜고(들어오는 노선 색으로 채움: 내 목소리 초록, Windows를 거친 다른 앱 파랑, 지도가 추적하지 않는 소리는 흰색) Windows 노드도 켠다. Edge·게임처럼 지도가 추적하지 않는 소리도 이렇게 노드로 드러난다. 상세는 역할 · 상태("기본 출력 · 재생 중", "내 목소리 · 대기", "음소거")다. Windows 노드에는 "기본 · 장치"를 쓴다. 목소리는 오토튠에서 Windows 위를 넘어 첫 줄 장치로 바로 가는 별도 선(`edge=local`)이고, Windows → 장치 선(`edge=win0/1`)은 다른 앱 소리다. 기본 출력이거나 Chrome이 보내거나 직접 듣기·최종 듣기 없이 소리가 나면 켠다. 선을 누르면 연결이 독립적으로 바뀐다: 목소리·가상 마이크·공유는 각 버튼과 같고, Windows → 장치는 그 장치를 기본 출력으로 만든다(라디오). 켜진 기본 출력 선은 끌 수 없다고 알린다(Windows는 출력 없음을 지원하지 않음). |
| Chrome | 일반 재생과 가상 마이크 공유를 분리한다. 실제 증폭되는 재생 경로에만 Volume Booster를 넣는다. |
| 가상 마이크 | 입력을 연 외부 앱까지 표시한다. 송출은 꺼져 있고 앱만 열어 둔 경우도 구분한다. |
| 최종 입력 듣기 | CABLE Output → 듣기 스트림이 연 실제 출력 장치. 듣기 선은 켰을 때만 표시하고, Audio Tower 자신은 외부 수신 앱에서 제외한다. 기존 목소리 직접 듣기와 중복하지 않는다. |
