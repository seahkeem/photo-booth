# PHOTO BOOTH

현장에서 2컷 촬영 후 감열지 프린터로 출력하는 Flask 기반 포토부스 앱입니다.

클라이언트 브라우저가 두 컷 합성 및 무음 영상 녹화를 처리하고, Flask 서버가 세션 백업과 흑백 영수증 이미지 생성을 담당합니다. 다중 인쇄 요청은 백그라운드 큐에서 순차 처리해, 출력이 끝날 때까지 기다리지 않고 다음 참가자가 바로 촬영할 수 있습니다.

## 설치 전 준비

- Python 3.12, 카메라가 있는 컴퓨터, Chrome 또는 Edge
- USB로 연결한 ESC/POS 호환 POS80 프린터, 감열지, 쓰기 가능한 백업 드라이브
- 기존 프로젝트 전체. 아래 명령은 모두 **최상위 파일 `app.py`가 있는 폴더**에서 실행합니다.
- 화면에 쓰는 SVG·폰트와 **프로젝트 루트의 `logo.png`**, **`static/fonts/DepartureMono-Regular.otf`**를 함께 복사하세요. 마지막 두 파일은 실제 인쇄 이미지 생성에도 필요합니다.

## Windows에서 처음 설치하기

1. POS80 전원을 켜고 제조사 드라이버로 Windows에 프린터를 등록합니다. Windows 프린터 설정에서 테스트 페이지를 출력한 후 PowerShell에서 대기열 이름을 확인합니다.

   ```powershell
   Get-Printer | Select-Object Name, DriverName, PortName
   ```

2. 프로젝트 폴더에서 가상환경을 만들고 패키지를 설치합니다. Windows에서는 `requirements.txt`의 조건에 따라 `pywin32`가 설치됩니다.

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. 탐색기에서 SD 카드의 드라이브 문자를 확인하고 카드 안에 `KOICA_BACKUP` 폴더를 만듭니다. 프로젝트 루트에 파일 이름이 정확히 `.env`인 파일을 만들고 아래 두 값을 수정합니다. 기존 파일이 있으면 해당 항목만 편집하세요.

   ```dotenv
   WINDOWS_PRINTER_NAME="POS-80"
   BACKUP_DIR="E:/KOICA_BACKUP"
   ```

   `POS-80`은 1단계의 **Name**과 일치해야 합니다. `E:`는 예시이므로 실제 카드 문자로 바꾸세요. Windows 전송에는 RAW ESC/POS 명령을 전달할 수 있는 대기열이 필요합니다.

4. 서버를 실행한 뒤 **같은 PC**의 브라우저에서 <http://127.0.0.1:5000>을 열고 카메라 접근을 허용합니다.

   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```

   다음 사용부터는 프린터·카드를 연결하고 4단계만 실행하면 됩니다.

## macOS에서 처음 설치하기

Homebrew와 Python 3.12가 설치된 환경에서 다음을 실행합니다. 기존 `pos80-env`를 활성화했다면 가상환경 생성과 활성화 두 줄은 건너뛰세요.

```bash
brew install libusb
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

기본 백업 경로는 `/Volumes/KOICA_PHOTO/KOICA_BACKUP`입니다. Finder에서 카드와 폴더를 확인하세요. 다른 카드를 사용한다면 프로젝트의 `.env`에 실제 폴더의 절대 경로를 `BACKUP_DIR`로 지정합니다. 브라우저 접속 주소는 Windows와 같습니다.

## 첫 촬영과 현장 운영

1. **TAKE PHOTO**를 누릅니다. 첫 컷은 위 칸에서 촬영하고, 첫 사진이 고정되면 아래 칸에서 두 번째 카운트다운이 시작됩니다.
2. 결과 화면에서 두 컷을 확인하고 화살표로 출력 수량을 선택합니다. 기본값은 1장입니다. **PRINT**를 한 번 눌러 주문을 접수합니다.
3. 첫 테스트에서는 **원본 두 장, 합성 이미지, 무음 영상, 인쇄 이미지**가 한 폴더에 저장됐는지 확인합니다. 출력물에 두 컷·로고·날짜가 보이면 준비가 끝났습니다.
4. 주문 접수가 끝나 **RETAKE**가 활성화되면 다음 사람을 촬영합니다. 서버 터미널은 인쇄 중에도 열어 둡니다. 종료할 때는 전송 중인 작업을 확인하고 `Ctrl+C`를 누릅니다. 같은 DB와 프린터로 서버는 한 프로세스만 실행하세요.

### 인쇄 큐 버튼

한 칸은 한 촬영 세션입니다. 칸을 클릭하면 주문 시각과 가능한 작업이 표시됩니다.

| 칸과 버튼                       | 동작                                                                                                         |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| 미완료 칸 → **Print**           | 선택한 세션에 남은 장만 전송합니다. 예를 들어 6장 중 5장이 완료됐다면 1장을 보냅니다.                        |
| 미완료 칸 → **Mark Done**       | 선택한 세션을 완료 처리합니다. 추가 인쇄 요청을 만들지 않습니다. 이미 프린터로 넘어간 장은 나올 수 있습니다. |
| 완료 칸 → **Print**             | 같은 사진을 **1장만** 추가 출력합니다. 기존 주문 수량은 유지됩니다.                                          |
| **Cancel** / 오류 안내의 **OK** | 모달을 닫습니다.                                                                                             |

전송 도중 연결이 끊기면 먼저 **실제 종이와 Windows 대기열**을 확인하세요. 용지를 보충한 후 Windows가 기존 작업을 이어서 출력할 수 있습니다. 남은 장이 필요하면 **Print**, 해당 세션의 출력이 모두 끝났으면 **Mark Done**을 선택합니다.

## 백업 및 설정

백업 폴더 이름은 `YYYYMMDD_HHMMSS_ffffff` 형식입니다. 예를 들어 `20261208_140000_123456/`에는 다음 파일이 들어갑니다.

```text
photo_1.png
photo_2.png
combined.png
recording.webm   (브라우저의 녹화 형식이 MP4이면 recording.mp4)
receipt.png
```

같은 세션을 재시도하면 기존 백업을 사용합니다. 프로젝트 루트의 `print-queue.sqlite3`는 서버가 생성하며, 인쇄 상태와 세션별 백업 폴더 연결을 저장합니다. 기존 부스를 이전할 때는 서버를 종료한 뒤 DB와 백업 폴더를 함께 보존하세요.

| 환경 변수                                 | 용도                                                                                                      |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `BACKUP_DIR`                              | 기존 백업 폴더의 절대 경로. Windows에서는 반드시 설정합니다.                                              |
| `WINDOWS_PRINTER_NAME`                    | Windows 프린터 대기열 이름                                                                                |
| `PRINTER_VENDOR_ID`, `PRINTER_PRODUCT_ID` | macOS USB 장치 식별자. 기본값 `0x0416`, `0x5011`                                                          |
| `APP_HOST`, `APP_PORT`                    | 기본값 `127.0.0.1`, `5000`. 예를 들어 포트를 `5001`로 설정하면 접속 주소는 <http://127.0.0.1:5001>입니다. |

`.env` 변경 사항은 Flask를 재시작하면 적용됩니다.

## 문제 해결

| 증상                        | 확인할 것                                                                                                                       |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 카메라 접근 차단            | 브라우저의 사이트 권한과 OS 카메라 권한을 허용한 뒤 **RETRY CAMERA**를 누릅니다.                                                |
| 백업 폴더 또는 SD 카드 오류 | 카드 연결, 절대 경로, 폴더 존재 여부, 쓰기 권한과 여유 공간을 확인합니다. 수정 후 **같은 결과 화면**에서 PRINT를 다시 누릅니다. |
| 인쇄 이미지 생성 실패       | 루트의 `logo.png`와 날짜용 OTF 파일이 있고 서버에서 읽을 수 있는지 확인합니다.                                                  |
| 프린터를 찾을 수 없음       | 전원과 USB 연결을 확인합니다. Windows는 대기열 이름, macOS는 장치 ID를 확인합니다.                                              |
| 서버 연결 오류              | Flask 터미널의 실행 주소를 확인합니다. macOS에서 5000번 포트가 AirPlay와 충돌하면 `APP_PORT`를 바꾸고 새 주소를 사용합니다.     |

## 개발 및 검증

Python 백엔드는 Google Python Style Guide를 기준으로 정리했고, 프런트엔드는 Airbnb JavaScript·CSS 가이드를 따릅니다. 브라우저는 ES 모듈을 직접 로드합니다. Node.js와 npm은 프런트엔드 코드 검사와 포맷 작업에 사용합니다.

| 파일                                             | 역할                                             |
| ------------------------------------------------ | ------------------------------------------------ |
| `app.py`                                         | Flask API, 백업, SQLite 큐와 인쇄 워커           |
| `settings.py`                                    | 플랫폼별 기본값과 환경 변수                      |
| `image.py` / `main.py`                           | 사진·로고·날짜 합성 / ESC/POS 인코딩과 실제 전송 |
| `templates/index.html` / `static/css/style.css`  | 화면 구조와 스타일                               |
| `static/js/script.js` / `static/js/constants.js` | 촬영·큐·모달 동작 / 공통 상수와 오류 문구        |

### Python 테스트

프로젝트 루트에서 실행합니다. 테스트는 임시 DB와 모의 프린터를 사용합니다.

```powershell
# Windows
.\.venv\Scripts\python.exe tests/test_print_errors.py
```

```bash
# macOS · 가상환경 활성화 후
python tests/test_print_errors.py
```

### 프론트엔드 검사

`package.json`, `package-lock.json`, `.eslintrc.json`, `.prettierrc`가 있는 프로젝트 루트에서 실행합니다.

```bash
npm ci
npm run lint
npm run format:check
```

`npm run lint:fix`는 자동 수정 가능한 JavaScript 규칙을 적용합니다. `npm run format`은 JavaScript와 CSS를 포맷합니다.

[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [Airbnb JavaScript](https://github.com/airbnb/javascript) · [Airbnb CSS](https://github.com/airbnb/css)
