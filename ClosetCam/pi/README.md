# 라즈베리파이5 (fitmate-pi)

카메라 1·2 → **파이5** → 서버 구조에서 파이 쪽 환경입니다. 파이에서는 sudo 없이 사용자 폴더 안에만 설치합니다.

| 항목 | 값 |
|---|---|
| 호스트 / 사용자 | `fitmate-pi` / `fitmate-admin` |
| 주소 | `fitmate-pi.local`(같은 네트워크면 이름으로 찾음). 안 되면 IP, 아이폰 핫스팟에서는 `172.20.10.5` |
| OS | Debian 13 (trixie), 64bit, Python 3.13 |
| 가속기 | 없음 (CPU 4코어) → 모델은 NCNN으로 바꿔서 돌림 |

## 파이 안의 폴더

```
~/fitmate/
  setup.sh       환경 설치 스크립트 (이 폴더의 setup.sh 복사본, 다시 돌려도 됨)
  venv/          파이썬 환경 (ultralytics, torch CPU, opencv, ncnn, onnxruntime + 시스템 picamera2)
  models/        PC에서 올린 .pt 와 NCNN 변환본(<이름>_<크기>_ncnn_model/)
  logs/          실행 기록
```

## 자석 센서 (리드 스위치, 2선)

| 선 | 파이 핀 |
|---|---|
| 한쪽 | 12번 핀 = **GPIO18** |
| 다른 쪽 | 9번 핀 = GND |

GPIO18을 입력 + 내부 풀업으로 두고 읽습니다. **자석이 붙으면 0, 떨어지면 1**입니다(2026-12-03 확인). 0.1초쯤 튀는 값이 있으니 코드에서는 디바운스를 겁니다(예: 상태가 0.2초 이상 유지될 때만 인정).

```powershell
ssh fitmate-admin@fitmate-pi.local "pinctrl set 18 ip pu; pinctrl lev 18"
```

풀업 설정은 재부팅하면 풀리므로 센서를 읽는 프로그램이 시작할 때 다시 겁니다. `pi_cam.py --door 18`이 그렇게 읽어서 문이 열려 있을 때만 카메라를 켭니다(`ClosetCam/README.md`의 라즈베리파이 카메라 참고):

```powershell
ssh fitmate-admin@fitmate-pi.local "cd ~/fitmate && venv/bin/python pi_cam.py <서버 IP> <key> --cam 0 --door 18"
```

GPIO 줄은 한 프로그램만 잡을 수 있습니다. 카메라 2대를 각각 `pi_cam.py`로 띄우면 `--door`는 한쪽에만 줄 수 있으니, 둘 다 문에 맞춰 끄려면 한 프로그램이 두 카메라를 맡게 바꿔야 합니다.

## 두 카메라 같이 켜기 (`run_all.sh`)

| 카메라 | 장치 | 프로그램 |
|---|---|---|
| 문(외부) USB 1080p | `/dev/video2` | `pi_cam.py --cam 2 --door 18` → 서버 camweb(판정은 서버) |
| 내부 USB 720p | `/dev/video0` | `incam_events.py`: `incam/`(`jy_incam` 브랜치 `pi_incam/` 복사본) 모델로 파이에서 칸 1~8 옷걸이·옷 걸림/빠짐 판정(시각 포함). 문 닫히고 3초 뒤 사진 1장 → `logs/snap/`, 서버가 `/incam/snap`으로 받아 8칸 판정 |

문 센서(GPIO18)는 `pi_cam.py`가 잡고, `hanger_pi.py`는 `pinctrl`로 읽기만 해서 둘이 같은 문을 봅니다. `pi_cam.py`는 와이파이가 끊기거나 서버가 다시 켜지면 2초(최대 30초) 간격으로 다시 붙습니다(다시 붙으면 서버에선 새 세션).

```powershell
scp pi\run_all.sh fitmate-admin@fitmate-pi.local:fitmate/
```

```powershell
ssh fitmate-admin@fitmate-pi.local "bash ~/fitmate/run_all.sh 192.168.0.83"
```

서버 key는 파이의 `~/fitmate/camweb_key.txt`(서버의 `camweb_key.txt` 사본)에서 읽습니다. 기록: `~/fitmate/logs/pi_cam.log`, `incam.log`(옷걸이 이벤트는 여기에만 남김).

기록 짝 맞추기(문 카메라 입고 ↔ 내부 카메라 새 옷걸이, 입고 10초 전~60초 뒤): `ssh fitmate-admin@fitmate-pi.local "python3 ~/fitmate/pair_log.py"`

## camweb 없이 (`pi_stream.py` + `live.py --url`)

서버 PC 없이 아무 PC에서 판정할 때. 파이는 문 카메라를 MJPEG 스트림으로 내보내고, PC의 `live.py`가 그 주소를 카메라처럼 받아 판정합니다(모델은 저장소의 `match/`, 결과는 `events.jsonl`과 `.env`가 있으면 팀 DB). 와이파이가 끊기면 PC 쪽이 2초마다 다시 붙습니다. 웹 페이지·녹화·옷 등록 화면은 없습니다(등록은 `live.py --add` 또는 팀 DB).

1. 파이: `pi_stream.py`를 `~/fitmate/`에 복사하고 실행 → 줄에 나온 명령(주소와 key 포함)을 PC에서 씀

```powershell
scp pi\pi_stream.py fitmate-admin@fitmate-pi.local:fitmate/
```

```powershell
ssh fitmate-admin@fitmate-pi.local "cd ~/fitmate && venv/bin/python pi_stream.py --cam 2"
```

2. 아무 PC (이 저장소를 받고 `ClosetCam`에서, `pip install -r requirements.txt`, 모델은 `git lfs pull`):

```powershell
python live.py --url "http://fitmate-pi.local:8090/stream?key=<파이가 알려 준 key>" --side right
```

내부 카메라까지 같이 켜려면 1번 대신 `ssh fitmate-admin@fitmate-pi.local "bash ~/fitmate/run_all.sh stream"`(기록 `pi_stream.log`, `incam.log`).

팀 DB는 저장소 맨 위 `.env`(GitHub에 없음, 팀원에게 받음)의 `SUPABASE_URL`·`SUPABASE_KEY`·`IMPORT_USER_ID`를 `live.py`·`camweb.py`가 시작할 때 읽어 연결합니다. DB를 건드리지 않고 시험하려면 PowerShell에서 `$env:FITMATE_NO_DB=1`을 먼저 실행합니다.

창에 상자와 판정이 나옵니다(`q`로 끝, 창 없이: `--no-window`). key는 파이의 `~/fitmate/pi_stream_key.txt`(처음 실행 때 만들어짐, GitHub에 올리지 않음). `run_all.sh stream`은 `--door 18`로 띄워 문이 열려 있을 때만 화면을 보냅니다. 문이 열려 있는 동안은 움직임이 없어도 계속 보냅니다(12-08: 움직임 없을 때 멈추는 대기 상태는 다시 켜질 때 늦어서 기본으로 끔, `--still 60`이면 60초 움직임 없을 때 멈췄다가 움직이면 다시 보냄). 로그(`pi_stream.log`)에는 10분마다 "문이 N분째 열려 있음"을 남깁니다. 문이 닫힌 동안은 1초에 한 번 검은 화면을 보내 PC 연결이 끊기지 않고 마지막 동작도 마무리됩니다. 문이 닫혀도 카메라는 끄지 않고 받아 버리기만 합니다(12-04 측정: CPU 약 1%, 온도 변화 없음). 껐다 켜면 첫 장까지 0.7초가 걸려 문을 열자마자 꺼내는 장면을 놓칠 수 있어서이고, 지금은 열림 후 약 0.2초면 보냅니다. 내부 카메라는 `run_all.sh`처럼 파이에서 따로 돌립니다.

### 카메라를 이름으로 골라 켜기 (`run_here.sh`, 지금 쓰는 방식)

USB 카메라 번호는 꽂는 순서에 따라 바뀌어서, `run_here.sh`는 이름으로 찾습니다: 문 카메라 "USB Camera 1080P"(IMX662) → `pi_stream.py --door 18`, 내부 카메라 "USB HD Camera"(720p) → `incam_events.py`(그 번호를 넣은 `incam/hanger_pi_here.json`을 만들어 씀). 기록은 `logs/pi_stream.log`, `logs/incam.log`.
두 프로그램은 꺼지면 5초 뒤 카메라 번호를 다시 찾아 새로 켭니다. 카메라 USB가 빠졌다 다시 잡히면 번호가 바뀌기 때문입니다(12-09 17:07에 둘 다 그랬음). 그래서 `pi_stream.py`는 카메라를 5초 동안 못 읽으면 스스로 끝납니다. 카메라가 빠져 있는 동안에는 5초마다 다시 찾습니다.

```powershell
scp pi\run_here.sh pi\restart_here.sh pi\pi_stream.py pi\incam_events.py fitmate-admin@fitmate-pi.local:fitmate/tools/
```

```powershell
ssh fitmate-admin@fitmate-pi.local "cd ~/fitmate && cp tools/pi_stream.py tools/incam_events.py . && bash tools/restart_here.sh"
```

`restart_here.sh`는 돌고 있던 `run_here.sh`와 두 프로그램을 끄고 다시 켭니다(ssh를 끊어도 계속 돎). PC의 `closet_view.py`가 칸 박스를 저장한 뒤에도 이걸 부릅니다.

### 파이를 켜면 저절로 시작 (`boot.sh`)

파이가 켜지면 인터넷 시계를 맞춘 뒤(최대 90초) `run_here.sh`를 켭니다. 파이에는 시계 전지가 없어서, 안 기다리면 출입 시각이 꺼지기 전 시각으로 남습니다. 문 카메라가 없으면 문 신호만 보내고(폰 조명은 됨), 카메라를 꽂으면 카메라로 바꿔 켭니다. 기록은 `logs/boot.log`.

`led_server.txt`가 있으면 옷장 LED(`run_led.sh`)도 켭니다. 아래 "LED 프로그램".

`boot.sh`를 `fitmate/tools/`에 넣은 뒤 파이에서 한 번만 등록합니다(sudo 필요 없음).

```bash
(crontab -l 2>/dev/null | grep -v tools/boot.sh; echo '@reboot bash $HOME/fitmate/tools/boot.sh') | crontab -
```

끄려면 `crontab -e`에서 그 줄을 지웁니다.

### LED 프로그램 (`run_led.sh`)

`pi_led.py`를 켜 두고, 끝나면 5초 뒤 다시 켭니다. 켜기 전에 ESP32를 한 번 다시 시작시킵니다(12-11: 파이를 켠 직후 PING에 답이 없다가 다시 시작하니 답함, 원인은 모름). key는 `camweb_key.txt`, 서버 PC 주소는 `led_server.txt` 한 줄입니다. 기록은 `logs/pi_led.out`.

서버 PC 주소가 바뀌면 파이에서 (`<서버 PC 주소>`만 바꿈):

```bash
cd ~/fitmate && echo <서버 PC 주소> > led_server.txt && bash tools/run_led.sh
```

플래시나 `mpremote` 전에는 멈춥니다. 끝나면 `bash tools/run_led.sh`로 다시 켭니다.

```bash
pkill -f '^bash tools/run_led.sh loop'; pkill -f '^venv/bin/python -u pi_led'
```

### 학교 와이파이 등록 (`add_school_wifi.sh`)

`GC_free_WiFi`(학교 계정 로그인, EAP-TTLS/PAP)를 파이에 등록합니다. 아이디·비밀번호는 실행할 때 직접 입력하고, 파이의 관리자만 읽는 파일에 저장됩니다. 원하면 1분쯤 붙어 본 뒤 원래 와이파이로 돌아오고 결과를 `logs/wifi_test.log`에 남깁니다.

```powershell
scp pi\add_school_wifi.sh fitmate-admin@<파이 IP>:fitmate/tools/
```

```powershell
ssh -t fitmate-admin@<파이 IP> "sudo bash fitmate/tools/add_school_wifi.sh"
```

- 서버 인증서를 확인하지 않고 로그인합니다(학교 인증서를 구하지 못함). 같은 이름의 가짜 공유기가 있으면 학교 비밀번호가 넘어갈 수 있습니다
- 핫스팟과 둘 다 잡히면 핫스팟에 먼저 붙습니다. 붙어 있는 동안에는 스스로 옮기지 않습니다
- 12-10 확인: 학교 와이파이에서도 PC·폰이 파이에 접속됩니다(SSH, 8090, 8091). `fitmate-pi.local`은 안 되어 파이 IP를 써야 합니다

### 파이가 내보내는 것 (`pi_stream.py`)

| 주소 | 내용 |
|---|---|
| `http://파이:8090/stream?key=` | 문 카메라 MJPEG (`live.py --url`이 받음) |
| `/incam?key=&after=` | 내부 카메라 이벤트(`incam_events.py`의 JSON 줄, `logs/incam.log`) |
| `/incam/snap?key=&name=` | 문 닫히고 3초 뒤 찍은 칸 전체 사진 |
| `/incam/now?key=` | 내부 카메라의 가장 최근 화면(JPEG, 긴 변 640, 찍은 시각은 `X-Taken` 헤더) |
| `/incam/look?key=` | 내부 카메라 모델의 가장 최근 판정(JSON: `t`, 고리 상자 `hooks`, 칸마다 `slot`·`bounds`·`status`·`holds`) |
| `ws://파이:8091/live?key=` | 위를 밀어 주는 웹소켓(`--ws-port`, 기본 8091): 바이너리 `D`+JPEG(문, 최대 초당 15장), `I`+찍은 시각(float64)+JPEG(내부), 텍스트 = 내부 판정 JSON 또는 `{"door": "open"/"closed"}`(붙을 때와 바뀔 때마다). 받는 쪽마다 종류별 최신 것만 보내서 느린 쪽이 밀리지 않음. key가 틀리면 1008로 닫음 |

내부 카메라 화면·판정은 `incam_events.py`가 `/dev/shm`(RAM, SD 카드 아님)에 `fitmate_incam_now.jpg`·`.json`으로 통째 쓰고 바꿔 끼웁니다. 문이 열려 있는 동안 화면은 초당 약 10장, 판정은 초당 2번(`--fps`). 문이 닫혀 있으면 둘 다 멈춥니다.

12-08 잰 값: 문 열림 → 보내기 시작 0.2초, 닫힘 → 멈춤 1.2초(꼬리 1초 포함), 칸 전체 사진은 닫히고 약 3.8초 뒤.

## ESP32 (옷장 LED)

ESP32-D0WD-V3(4MB)를 파이 USB에 꽂으면 드라이버 없이 `/dev/ttyUSB0`(CP2102)으로 잡힙니다. 칸 LED 배선·명령은 `ClosetCam/README.md`의 "옷장 LED".

처음 한 번 MicroPython과 펌웨어를 넣기 (파이에서, `~/fitmate/esp/`):

```bash
cd ~/fitmate/esp
curl -O https://micropython.org/resources/firmware/ESP32_GENERIC-20260824-v1.29.0.bin
~/fitmate/venv/bin/esptool --port /dev/ttyUSB0 erase-flash
~/fitmate/venv/bin/esptool --port /dev/ttyUSB0 --baud 115200 write-flash -z 0x1000 ESP32_GENERIC-20260824-v1.29.0.bin
```

`esp_led/main.py`를 고칠 때마다 (파이로 복사한 뒤):

```bash
~/fitmate/venv/bin/mpremote connect /dev/ttyUSB0 cp main.py :main.py + reset
~/fitmate/venv/bin/python ~/fitmate/pi_led.py --test 3      # PONG OK L3 ON / OK ALL OFF
```

2핀 단색 LED면 `esp_led/main.py` 대신 `esp_led_2pin/main.py`를 같은 방법으로 넣습니다. 보드에 아두이노 스케치가 올라가 있으면 `mpremote`가 "could not enter raw repl"로 실패하니, 위의 "처음 한 번"부터 다시 합니다(스케치는 지워짐).

- 460800 속도에서는 전송이 끊겨서 115200으로 씁니다(1.7MB에 약 2분).
- 원래 들어 있던 블루투스 예제(SerialToSerialBT, "ESP32-BT-Slave")는 `~/fitmate/esp/backup_bt_example_4MB.bin`에 통째로 백업해 두었습니다. 되돌리려면 `esptool write-flash 0 backup_bt_example_4MB.bin`.
- 플래시나 `mpremote` 중에는 `run_led.sh`와 `pi_led.py`를 멈춥니다(포트를 한 프로그램만 잡음).

## 다른 PC에서 처음 연결 (PC마다 한 번)

파이와 같은 와이파이에 연결한 뒤, 이 저장소의 `ClosetCam` 폴더에서:

```powershell
powershell -ExecutionPolicy Bypass -File pi\key_setup.ps1
```

비밀번호를 물으면 **2분 안에** 직접 입력합니다(화면에 안 보이는 게 정상). `KEY-OK`가 나오면 끝이고, 그 뒤로는 비밀번호 없이 들어갑니다.
이름으로 못 찾으면 IP를 줍니다: `-Pi fitmate-admin@172.20.10.5`. 파이 IP는 파이에서 `hostname -I`로 확인합니다.

확인:

```powershell
ssh fitmate-admin@fitmate-pi.local hostname
```

## 모델 올리기

```powershell
scp models\held.pt fitmate-admin@fitmate-pi.local:fitmate/models/
```

같은 이름으로 올리면 덮어씁니다. 이때 예전 NCNN 변환본(`<이름>_<크기>_ncnn_model/`)은 지워야 새로 변환됩니다:

```powershell
ssh fitmate-admin@fitmate-pi.local "rm -rf ~/fitmate/models/held_*ncnn_model"
```

사용자 영상으로 미세 학습한 모델(8차 등)은 파이·서버 같은 우리 장비에만 올리고, GitHub·Kaggle에는 올리지 않습니다.

## 속도 재기

```powershell
scp pi\bench.py pi\bench_pair.py fitmate-admin@fitmate-pi.local:fitmate/
```

```powershell
ssh fitmate-admin@fitmate-pi.local "cd ~/fitmate && venv/bin/python bench.py --size 640"
```

`models/`의 .pt마다 NCNN으로 바꾼 뒤(처음 한 번), torch와 NCNN 각각 1080p 한 장당 시간(ms)과 fps를 찍습니다.

### 잰 값 (2026-12-03, 1080p 한 장, 모델 하나씩, 30회 평균)

| 모델 | 크기 | torch (.pt) | NCNN |
|---|---|---|---|
| held (26, 6차) | 640 | 624 ms | **164 ms (6.1 fps)** |
| | 480 | 348 ms | **90 ms (11.1 fps)** |
| | 320 | 169 ms | **39 ms (26.0 fps)** |
| pose | 640 | 279 ms | **78 ms (12.9 fps)** |
| | 480 | 159 ms | **41 ms (24.6 fps)** |
| | 320 | 80 ms | **19 ms (53.9 fps)** |

측정이 끝났을 때 온도 61°C, 속도 저하 없음. 무작위 화면으로 잰 값이라 실제 장면에서는 약간 느릴 수 있고, 카메라 2대를 동시에 돌리면 4코어를 나눠 써서 더 느려집니다. held는 640 기준으로 학습·평가했으므로 480·320에서의 정확도는 따로 재야 합니다.

### held + pose 를 프레임마다 같이 돌릴 때 (`bench_pair.py`, NCNN)

| 크기 | 카메라 1대 (코어 4개) | 카메라 2대, 코어 2개씩 (`--pin`) | 카메라 2대, 코어 나누지 않음 |
|---|---|---|---|
| 640 | 4.1 fps (243 ms) | 2.1 fps씩 | 1.1 fps씩 |
| 480 | 7.7 fps (130 ms) | 4.0 fps씩 | 1.4 fps씩 |
| 320 | 17.1 fps (58 ms) | 9.0 fps씩 | 1.6 fps씩 |

카메라 2대를 돌릴 때는 프로세스마다 코어를 나눠 묶어야 합니다(`os.sched_setaffinity`). 안 묶으면 두 프로세스가 4코어를 서로 다퉈서 절반 넘게 느려집니다. 연속으로 돌린 끝에 온도가 73°C까지 올랐습니다(80°C부터 속도 저하) → 상시 운용하려면 쿨러가 필요합니다.

```powershell
ssh fitmate-admin@fitmate-pi.local "cd ~/fitmate && venv/bin/python bench_pair.py --size 480 --cams 2 --pin"
```

## 환경 다시 만들기

```powershell
scp pi\setup.sh fitmate-admin@fitmate-pi.local:fitmate/
```

```powershell
ssh fitmate-admin@fitmate-pi.local "bash ~/fitmate/setup.sh"
```

끝에 `SETUP-OK`와 패키지 버전이 나오면 됩니다.
