# Audio Tower

PC 소리가 어디로 흐르는지 노선도로 보여 주고, 선을 눌러 바로 켜고 끄는 Windows 오디오 앱입니다.
음정 보정(튠)한 목소리를 음성 채팅으로 보내고, MR과 함께 녹음할 수 있습니다.

![마이크 켜기를 누르면 마이크 → 하드튠 → 내 이어폰 경로가 초록 실선으로 켜졌다가, 다시 누르면 꺼지는 소리 지도](docs/images/demo.gif)

[주요 기능](#주요-기능) · [요구 사항](#요구-사항) · [설치](#설치) · [빠른 시작](#빠른-시작) · [사용 안내](docs/usage.md) · [파일과 데이터](#파일과-데이터) · [한계](#알려진-한계) · [개발](#개발)

## 주요 기능

- **소리 지도**: 마이크 → 튠 → 이어폰·가상 마이크, Chrome·다른 앱 → Windows → 장치의 경로를 Windows가 알려 주는 실제 상태로 그립니다. 선을 누르면 그 구간이 켜지거나 꺼집니다.
- **튠한 목소리 송출**: 보정한 목소리를 VB-CABLE 가상 마이크로 보내면서 같은 소리를 내 이어폰으로 듣습니다.
- **Chrome 소리 공유**: Chrome에서 재생하는 소리만 골라 가상 마이크로 보냅니다.
- **앱별 믹서**: 앱마다 Windows 음량과 음소거를 바꾸고, 최대 400%까지 추가로 증폭합니다.
- **녹화 소리**: Xbox Game Bar로 녹화할 때 영상에 어떤 소리가 들어갈지 미리 보여 줍니다.
- **녹음실**: 실시간 튠(VER1·VER2·VER3·SELF)으로 녹음하고, PC에서 튼 MR을 함께 녹음해 믹스 창에서 싱크를 맞춰 WAV로 내보냅니다.

| 앱별 믹서 | 녹화 소리 | 녹음실 |
|---|---|---|
| ![앱별 믹서](docs/images/app-mixer.png) | ![녹화 소리](docs/images/recording-sound.png) | ![녹음실](docs/images/studio.png) |

## 요구 사항

- Windows 10 2004 이상, x64. MR 녹음과 Chrome 공유가 이 버전의 프로세스 단위 소리 캡처를 씁니다.
- [.NET 10 x64 런타임](https://dotnet.microsoft.com/download/dotnet/10.0). 앱별 믹서와 증폭을 맡는 Volume Booster 엔진이 씁니다.
- [VB-CABLE](https://vb-audio.com/Cable/). 가상 마이크로 보낼 때 필요합니다.
- 48 kHz를 지원하는 마이크와 이어폰. 튠 듣기 엔진은 48 kHz로만 동작합니다.

소스에서 빌드하려면 다음도 필요합니다.

- Windows Python 3.11 이상(Python Launcher와 Tcl/Tk 포함)
- .NET 10 SDK
- Volume Booster 소스. 기본 위치는 `%USERPROFILE%\__dev\volume-booster`이고, 다른 곳에 있으면 `VOLUME_BOOSTER_ROOT`로 지정합니다.

## 설치

### 이 PC에서 빌드해 설치

프로젝트 폴더의 `build.bat`를 실행합니다. WSL에서는 다음 명령을 씁니다.

```bash
WIN=$(wslpath -w "$PWD"); cd /mnt/c && cmd.exe /c "$WIN\\build.bat --no-pause"
```

`build.bat`는 다음을 순서대로 합니다.

1. `.venv-win`을 만들고 의존성을 설치한 뒤 테스트를 실행합니다.
2. EXE와 배포용 `dist\AudioTower-windows.zip`을 만들고 검증합니다.
3. `%LOCALAPPDATA%\Programs\AudioTower\`에 설치하고 바탕화면 바로가기를 만듭니다.

`Build succeeded`가 출력되고 바탕화면에 **Audio Tower** 바로가기가 생기면 성공입니다.

- 업데이트 전에는 앱을 닫으세요. 실행 중이면 EXE 복사가 실패합니다.
- 이전 실행 파일은 설치 폴더 아래 `previous-`로 시작하는 폴더에 보관됩니다.

### 다른 PC에 설치

1. .NET 10 x64 런타임을 설치합니다.
2. `AudioTower-windows.zip`을 원하는 폴더에 모두 풉니다. `AudioTower.exe`와 `_internal` 폴더는 같은 위치에 있어야 합니다.
3. 압축을 푼 폴더에서 바탕화면 바로가기를 만듭니다.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install-shortcut.ps1
   ```

### macOS (실험 단계)

macOS에서는 녹음실만 개발 중이며, 실제 Mac에서 빌드와 오디오 입출력을 아직 확인하지 않았습니다.

- **지원 대상**: 마이크 녹음, WAV 재생, 튠, 단일 출력 모니터링
- **미지원**: 소리 지도, 앱별 증폭, Game Bar, Chrome 공유, 자동 MR 캡처, 동시 출력
- **준비물**: Python 3.12, Xcode Command Line Tools, [vocal-tune-engine](https://github.com/shannonlee-dev/vocal-tune-engine)
  - vocal-tune-engine은 이 저장소와 같은 상위 폴더에 두거나 `VOCAL_TUNE_ROOT`로 위치를 지정합니다.
  - BlackHole 같은 가상 장치는 따로 설치합니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash scripts/build-macos.sh
```

- **결과물**: `dist/Audio Tower.app`과 `dist/AudioTower-mac.zip`. 개발용 빌드라 Apple 공증은 포함하지 않습니다.
- **첫 녹음**: 마이크 접근을 허용하세요.
- **설정 위치**: `~/Library/Application Support/Audio Tower/`

## 빠른 시작

튠한 목소리를 Discord 같은 음성 채팅으로 보내는 방법입니다.

1. **Audio Tower**를 엽니다. 시작할 때 마이크 출력과 Chrome 공유는 모두 꺼져 있습니다.
2. 아래쪽 **마이크** 줄에서 쓸 마이크를 고릅니다.
3. **가상 마이크**를 고릅니다. 내 목소리를 함께 들으려면 **내 출력 장치**도 고릅니다. 그다음 **마이크 켜기**를 누릅니다.
4. 음성 채팅 앱의 입력 장치를 **CABLE Output**으로 바꿉니다.
5. 오른쪽 위 **최종 입력 듣기**를 누르면, 음성 채팅 앱이 받는 소리를 직접 들어 볼 수 있습니다.

켜진 경로는 지도에서 실선으로 바뀝니다. 처음에는 하드튠(VER1)이 적용되고, 다른 효과는 녹음실에서 고릅니다.
모두 끄려면 **송출·듣기 중지**를 누르거나 `Ctrl+Shift+X`를 누릅니다. 다른 단축키는 `F1`로 볼 수 있습니다.

화면별 자세한 동작은 [사용 안내](docs/usage.md)에 있습니다.

## 파일과 데이터

- **녹음**: `바탕화면\Song_Recordings\<날짜>\`에 WAV(16-bit, 모노, 48 kHz 우선)로 저장합니다. 1분에 약 5.8 MB입니다.
- **MR과 원본**: 같은 폴더의 숨김 폴더에 둡니다. MR은 `.mr\`, 튠하기 전 원본은 `.raw\`에 있습니다.
- **설정**: `%LOCALAPPDATA%\SpeakingRecorder\`에 저장합니다. 이전 버전의 녹음 폴더와 설정을 그대로 씁니다.
- **네트워크**: Audio Tower는 인터넷으로 아무것도 보내지 않습니다. 소리는 사용자가 켠 경로로만 나갑니다.
- **Windows 설정**: 기본 출력 장치나 앱 음량은 사용자가 지도나 믹서에서 직접 고를 때만 바꿉니다.
- **OneDrive**: 바탕화면이 OneDrive 폴더라면 녹음도 동기화됩니다. 로컬에만 두려면 녹음실에서 다른 폴더를 고르세요.

## 알려진 한계

- **지원 OS**: 소리 지도, 앱별 믹서, 녹화 소리, Chrome 공유는 Windows에서만 동작합니다.
- **Chrome 공유**
  - Chrome 프로세스 전체 소리가 공유됩니다. 다른 탭, 통화, 알림도 함께 들어갑니다.
  - MR 녹음과 같은 캡처 엔진을 써서 동시에 켤 수 없습니다.
- **추가 증폭**
  - 쓰지 않는 물리 출력 장치가 하나 필요하고, 그 장치는 증폭 중에 음소거됩니다.
  - 지연이 생깁니다. 독점 모드나 보호된 소리는 증폭되지 않을 수 있습니다.
- **기본 출력**: Windows는 기본 출력을 늘 장치 하나로만 보내므로, 지도에서 그 선은 끌 수 없습니다.
- **레벨 표시(dBFS)**: 디지털 신호 크기만 보여 줍니다. 방 안의 소음이나 상대방이 실제로 듣는 음량은 알 수 없습니다.
- **장치 종류**: Windows가 장치 종류를 잘못 알려 주면 구분이 틀릴 수 있습니다. 예를 들어 Realtek이 단자를 스피커로만 보고하면 이어폰과 스피커를 구분하지 못합니다.

## 개발

- 구조, 모듈 경계, 스레드 규칙: [docs/architecture.md](docs/architecture.md)
- 화면 디자인 기준: [DESIGN.md](DESIGN.md)
- 제품 방향: [PRODUCT.md](PRODUCT.md)

테스트는 Windows Python으로 실행합니다.

```bat
.venv-win\Scripts\python.exe -m unittest discover -s tests
```

소스에서 바로 실행하려면 `.venv-win\Scripts\python.exe -m audio_tower`를 씁니다. 코드를 바꾼 뒤에는 위 [설치](#이-pc에서-빌드해-설치) 명령으로 다시 빌드해 설치된 앱을 갱신합니다.

녹음 폴더에 전용 아이콘을 붙이려면 다음을 실행합니다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install-recordings-icon.ps1 -FolderPath "$([Environment]::GetFolderPath('DesktopDirectory'))\Song_Recordings"
```

## 상표와 라이선스

Auto-Tune·AutoTune은 Antares Audio Technologies의 상표입니다. 이 앱의 "튠"·"하드튠"은 직접 구현한 음정 보정 기능이며 해당 제품이나 회사와 관련이 없습니다. VER2는 특허 US5973252에 공개된 고전 음정 보정 원리를 직접 구현했습니다.

자체 코드는 [MIT 라이선스](LICENSE)로 제공합니다. 포함된 외부 구성 요소의 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
