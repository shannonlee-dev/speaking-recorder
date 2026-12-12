# Third-party notices

Audio Tower의 자체 코드는 루트 `LICENSE`의 MIT 조건으로 제공합니다.
외부 구성 요소의 권리는 각 저작권자에게 있으며, 아래 원문이 해당 구성 요소에 적용됩니다.

| 구성 요소 | 고지 원문 |
|---|---|
| NAudio.Core / NAudio.Wasapi 2.2.1 (Volume Booster) | `licenses/NAudio.txt` (MIT) |
| sounddevice 0.5.3 | `licenses/sounddevice.txt` (MIT) |
| PortAudio (ASIO 미포함 DLL) | `licenses/PortAudio.txt` (MIT) |
| CFFI 2.1.1 | `licenses/cffi.txt` (MIT No Attribution) |
| pycparser 3.12 | `licenses/pycparser.txt` (BSD) |
| Python 3.12 런타임 및 포함된 제3자 구성 요소 | `licenses/Python.txt` |
| Qt 6.12 / PySide6 6.12.1 / Shiboken6 (화면) | `licenses/LGPL-3.0.txt`, `licenses/GPL-3.0.txt` (LGPL-3.0). 소스: https://code.qt.io, https://download.qt.io/official_releases/QtForPython/ |
| Pretendard 1.3 (글꼴, `assets/fonts`) | `licenses/Pretendard.txt` (SIL Open Font License 1.1) |
| PyInstaller 6.16.0 부트로더 | `licenses/PyInstaller.txt` (배포 예외 포함) |
| `ta_tune.dll` (vocal-tune-engine, 같은 저작자) | 루트 `LICENSE`와 같은 MIT. 정적 링크된 Microsoft C/C++ 런타임은 Visual Studio 라이선스의 재배포 조건을 따름 |

Qt와 PySide6는 수정하지 않은 공식 빌드를 그대로 씁니다. LGPL에 따라 같은 버전의 PySide6를 직접 빌드하거나 받아
`.venv-win`에 설치한 뒤 `build.bat`으로 다시 묶으면 Qt 라이브러리를 바꾼 EXE를 만들 수 있습니다.

Python 고지에는 런타임에 포함된 libffi 등 제3자 구성 요소의 고지도 들어 있습니다.
PyInstaller의 배포 예외는 앱 자체의 MIT 라이선스 선택을 허용합니다.
빌드 도구 전체를 재배포하는 패키지는 아닙니다.

현재 검증한 Windows Python 3.12 및 설치된 패키지의 원문을 보관했습니다.
Python, Qt/PySide6 또는 의존성을 업데이트하면 실제 포함된 버전과 고지 원문도 갱신하세요.
ASIO 지원 DLL은 배포물에서 제외합니다.

이 문서와 `LICENSE`, `licenses/`는 EXE에 포함되며 배포 ZIP에서도 직접 열람할 수 있습니다.
재배포할 때 해당 고지와 라이선스 원문을 함께 유지하세요.
