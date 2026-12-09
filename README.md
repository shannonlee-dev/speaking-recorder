# Speaking Recorder

Windows 10/11용 한국어 녹음 앱입니다. 첫 화면에서 두 모드 중 하나를 고릅니다.

- **English**: 영어 말하기 연습을 WAV로 녹음하고, 오른쪽 라이브러리에서 다시 듣습니다.
- **Song**: 노래를 부르며 튠된 목소리를 헤드폰으로 실시간 듣고, 테이크에도 같은 튠을 적용합니다.

녹음은 모두 로컬에 저장됩니다. 인터넷, 계정, 업로드 기능이 없습니다.
개인이 만든 연습용 도구이며 시험 주관사와 제휴하지 않았고, 시험 문제나 채점 기능을 제공하지 않습니다.

[MIT 라이선스](LICENSE). 외부 구성 요소의 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.

## 사용법

바탕화면의 **Speaking Recorder**를 실행합니다. 마우스나 `1`·`2` 키(또는 `←`·`→` 후 Enter)로 모드를 고릅니다.

**English**: 마이크를 고르고 녹음 시작(Ctrl+R) → 종료 및 저장(Ctrl+S). 라이브러리에서 검색, 날짜 필터, 더블클릭 재생, 휴지통 삭제를 할 수 있습니다.

**Song**: 가운데 원(레코드판)을 누르면 녹음/정지, 오른쪽 Takes에서 탭해서 재생, ✕로 휴지통에 보냅니다.
튠 버튼은 한 번에 하나만 켜집니다. 켜진 버튼을 누를 때마다 ON → MAX → OFF로 바뀝니다.

| 버튼 | 소리 |
|---|---|
| 튠 VER1 (하드튠) | 가장 가까운 반음으로 즉시 보정. MAX는 부르는 키를 찾아 그 7음에만 붙임(기계음) |
| VER2 | 부드러운 Classic 보정(Retune·Humanize·Flex, 비브라토 무시). MAX가 더 단단함 |
| VER3 | 보컬 체인 전체: 정리 → 튠 → 컴프·EQ → 리버브(MAX는 딜레이 추가) → 리미터 |
| SELF | 튠 없이 앱으로 내 목소리 듣기 |

- 녹음을 시작할 때의 버전·단계·**비트 키**로 테이크가 튠됩니다. 원본은 같은 폴더의 숨김 `.raw/`에 남고, 테이크 목록에 `튠`이 표시됩니다.
- 튠을 들을 때는 오디오 인터페이스의 Direct Monitor를 끕니다. OFF일 때는 앱이 소리를 내지 않습니다.
- 듣기 엔진은 마이크를 WASAPI 독점 모드(3 ms)로, 헤드폰을 공유 모드로 엽니다. 다른 앱의 반주도 같은 헤드폰으로 나옵니다. 소프트웨어 지연은 약 27 ms입니다.
- 입력이 −1 dBFS를 넘으면 상태 줄에 "입력이 너무 커요"가 3초간 표시됩니다(두 모드 공통).

### 단축키

| 키 | 동작 |
|---|---|
| Ctrl+R / Ctrl+S | 녹음 시작 / 종료 및 저장 |
| Ctrl+P / Esc | 최근 파일 재생 / 재생 중지 |
| Ctrl+O | 저장 폴더 열기 |
| Ctrl+T / Y / U | 튠 VER1 / VER2 / VER3 |
| Ctrl+I | SELF |
| F5 / F1 | 마이크 새로 고침 / 단축키 안내 |

한글 입력 상태에서도 동작합니다. 비활성 버튼의 단축키는 동작하지 않습니다.

## 파일

```text
바탕화면/Speaking_Recordings/2026-11-15/09h00m_Speaking_20261115_090000.wav   (English)
바탕화면/Song_Recordings/2026-11-15/...                                         (Song)
```

- WAV PCM 16-bit, Mono, 48 kHz 우선(장치가 지원하지 않으면 다른 레이트로 녹음하고 화면에 표시). 1분에 약 5.8 MB입니다.
- 폴더 이름은 녹음 시작 날짜입니다. 같은 초에 시작해도 기존 파일을 덮어쓰지 않습니다.
- 저장 위치는 모드마다 **위치 변경**으로 바꾸며, `%LOCALAPPDATA%\SpeakingRecorder\`에 저장됩니다.
- 바탕화면이 OneDrive 폴더라면 OneDrive가 녹음을 동기화할 수 있습니다. 로컬에만 두려면 다른 위치를 고르세요.
- 녹음 중 장치 분리, 버퍼 포화, 쓰기 실패가 생기면 받은 데이터까지 저장하고 알립니다.

## 빌드

Windows Python 3.11 이상(Python Launcher와 Tcl/Tk 포함)이 필요합니다. 프로젝트의 `build.bat`를 실행하면 다음을 순서대로 합니다.

1. `.venv-win`을 만들고 `requirements.txt`를 설치한 뒤 테스트를 실행합니다.
2. PyInstaller로 단일 EXE `dist\Speaking_Recorder.exe`를 만듭니다.
3. 고지 원문과 ASIO 제외 여부를 검증하고 배포용 `dist\Speaking_Recorder-windows.zip`을 만듭니다.
4. EXE를 `%LOCALAPPDATA%\Programs\SpeakingRecorder\`에 설치하고 바탕화면 바로가기를 만듭니다.

WSL에서 실행할 때:

```bash
WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "$WIN\\build.bat --no-pause"
```

앱이 실행 중이면 EXE 복사가 실패합니다. 앱을 닫고 다시 실행하세요.
소스에서 바로 실행하려면 `.venv-win\Scripts\python.exe -m speaking_recorder`를 씁니다.

다른 PC에는 EXE 하나만 있으면 됩니다(Python 불필요). 바로가기도 만들려면:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-shortcut.ps1 -ExecutablePath .\Speaking_Recorder.exe
```

녹음 폴더에 전용 아이콘을 붙이려면 `scripts\install-recordings-icon.ps1`을 실행합니다(`-FolderPath`로 다른 폴더 지정).

## 개발

구조, 모듈 경계, 스레드 규칙은 [docs/architecture.md](docs/architecture.md)에 있습니다. 테스트는 Windows에서 실행합니다.

```bat
.venv-win\Scripts\python.exe -m unittest discover -s tests
```

## 상표 안내

OPIc은 해당 권리자의 상표이며, 이 프로젝트는 OPIc 시험 주관사와 관련이 없습니다.
Auto-Tune·AutoTune은 Antares Audio Technologies의 상표입니다. 이 앱의 "튠"·"하드튠"은 직접 구현한 음정 보정 기능이며 해당 제품이나 회사와 관련이 없습니다.
VER2는 특허 US5973252에 공개된 고전 음정 보정 원리를 직접 구현했습니다.
