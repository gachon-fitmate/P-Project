# 옷장 문 카메라 (옷 입출고 추적)

휴대폰·노트북 카메라를 브라우저로 연결해 씁니다(`camweb.py`). 카메라 앞에서 옷을 꺼내거나 넣으면
**옷을 찾고 → 입고/출고를 정하고 → 등록된 옷인지 판정해 → 시각과 함께 기록**합니다. 옷장 안 위치 감지는 이 프로그램의 범위가 아닙니다.

## 바로 실행 (Windows)
```powershell
git lfs install
git clone -b orbbec_doorcam https://github.com/gachon-fitmate/P-Project.git
cd P-Project\ClosetCam
.\run.bat
```
- 첫 실행은 `.venv`를 만들고 필요한 것을 설치합니다(약 3 GB, Python 3.10~3.13 필요). 모델 파일(약 820 MB)은 Git LFS로 받습니다.
- 창에 찍힌 `https://<이 PC 주소>:8000/?key=...`를 카메라를 쓸 기기(같은 와이파이)의 브라우저로 엽니다. 자체 서명 인증서라 처음 한 번 경고가 나오면 "고급 → 계속". key는 `camweb_key.txt`에 있습니다.
- 페이지에서: 옷 등록(앞·뒤·옆 3장) → 카메라·26 모델 고르기 → 시작. "녹화"(기본 켜짐)는 카메라 원본 동영상(제 해상도·초당 장수, 5초 조각으로 바로 올림)을 `doorcam_web/<시각>/raw.webm`에, 판정에 쓴 화면을 `rec/`에 저장(폰은 원본을 제 방향으로 저장해서 가로로 들면 원본이 옆으로 누움: 조각마다 화면 각도·보이던 크기를 `raw.json`의 `shape`에 남김), "학습용 장면 저장"을 켜면 `/review`에서 확인할 장면을 모읍니다.
- 예전 방식(이 PC 카메라를 창으로): `.\run.bat live` (옷장이 왼쪽이면 `.\run.bat live left`, 끝내려면 `q`).

### 라즈베리파이 카메라 (`pi_cam.py`)
웹 페이지 대신 파이 5의 카메라(IMX662, picamera2)가 서버 PC의 `camweb.py`로 화면을 보냅니다. 판정(모델·DB)은 서버가 하고 파이는 찍어 보내기만 합니다(torch 불필요). 보내는 형식은 웹 페이지와 같아서(`SEQ1` 헤더 + JPEG, 긴 변 960) 서버는 그대로입니다.
1. 서버 PC: 위처럼 `.\run.bat` → 창의 주소에서 `key=` 뒤 값(`camweb_key.txt`)을 적어 둠. 옷 등록은 웹 페이지에서
2. 파이(Raspberry Pi OS bookworm, 서버와 같은 공유기):
```bash
sudo apt install -y python3-picamera2 python3-opencv python3-websockets
git clone -b orbbec_doorcam https://github.com/gachon-fitmate/P-Project.git   # LFS 모델은 파이에 필요 없음
cd P-Project/ClosetCam
rpicam-hello --list-cameras          # IMX662가 보이는지
python3 pi_cam.py <서버 IP> <key>     # 옷장이 왼쪽이면 --side left, 끝내려면 Ctrl+C
```
- 판정이 파이 화면에 한 줄씩 나옵니다(`19:51:21 입고 · 미등록 · U1 · 0.99`). 같은 판정이 서버의 `events.jsonl`·`/api/events`와 팀 DB에도 갑니다.
- 받은 화면은 서버 `doorcam_web/<시각>/rec/`에 저장(기본 켜짐, 끄려면 `--no-rec`). 카메라 원본 동영상(`raw.webm`)은 이 방식에선 남지 않습니다.
- USB 카메라: `--cam 0`. 파이 없이 시험: `python pi_cam.py 127.0.0.1 <key> --cam 영상.mp4`(0.1초마다 한 장, 영상 시각으로 보냄).
- 모델은 서버에서 고름: 기본은 "현재 사용", 다른 것은 `--model 26s_15_all_60ep`처럼 웹 페이지의 이름. 서버 인증서를 확인하려면 서버의 `camweb_cert/cert.pem`을 파이에 복사해 `--cert cert.pem`.
- 문 자석 센서: `--door 18`이면 문이 열려 있을 때만 카메라를 켭니다(리드 스위치: 12번 핀 GPIO18 ↔ 9번 핀 GND, 자석이 붙으면 닫힘). 0.2초 넘게 이어진 변화만 인정하고, 닫힌 뒤에도 `--tail`(기본 1초)만큼 더 찍어 마지막 출입을 끝까지 봅니다. 닫혀 있는 동안은 카메라를 놓고(꺼짐) 아무것도 안 보내며, 서버 연결과 프레임 번호는 그대로 이어집니다. 다시 열 때 USB 카메라는 첫 장까지 약 1초 걸립니다. `test_pi_cam.py`가 판단 규칙을 시험합니다.

### 옷장 LED (`pi_led.py`, `esp_led/main.py`)
서버가 옷의 칸(`clothes.storage_location`, 1~8)을 알려 주면 그 칸의 LED를 켭니다: 서버 → 파이(무선) → ESP32(USB 시리얼) → NeoPixel.
- 배선: 칸마다 NeoPixel(WS2812B) 모듈 1개, 1번 칸부터 8번 칸까지 `DOUT → DIN`, `5V OUT+ → 5V IN+`, `GND → GND`로 이음. 1번 칸의 DIN ← ESP32 **GPIO16**(330Ω 거쳐), 5V IN+ ← ESP32 5V(VIN), GND ← ESP32 GND. 이은 순서가 곧 칸 번호
- ESP32: MicroPython(v1.29.0, `ESP32_GENERIC`) 위에 `esp_led/main.py`를 `main.py`로 넣음. 한 줄 명령: `L3 ON 10 00AAFF`(3번 칸 10초, 색 생략하면 흰색, 0초면 계속), `L3 OFF`, `ALL OFF`, `PING` → `OK L3 ON` 등. 밝기는 64/255로 제한. 넣는 법은 `pi/README.md`
- **2핀 단색 LED를 쓸 때**: `esp_led/main.py` 대신 `esp_led_2pin/main.py`를 `main.py`로 넣음. 명령과 답이 같아서 파이·서버·화면은 그대로. 색은 무시하고, 밝기는 저항으로 정해짐. `test_led_2pin.py`가 `pi_led.py`의 실제 통신 코드와 물려 시험함(하드웨어 없이)

  | 칸 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
  |---|---|---|---|---|---|---|---|---|
  | ESP32 GPIO | 13 | 14 | 23 | 25 | 27 | 33 | 32 | 26 |

  - 1번 칸 = 옷장 앞에서 봤을 때 맨 왼쪽. 12-12 실제 봉을 찍은 영상(1→8번 켜고 8→1번 끔, 예전 순서 23·25·26·27·32·33·13·14)으로 맞추고, 같은 날 실제 배선에서 1→8번이 왼쪽부터 차례로 켜지는 것을 확인함. 다르면 파일 맨 위 `PINS`만 고침
  - LED마다: GPIO → 저항(220~330Ω) → 긴 다리(+), 짧은 다리(−) → GND. 3V3 쪽에 이었으면 `ON = 0`
  - GPIO14(2번 칸)는 켜질 때 칩이 잠깐 신호를 내보내 깜빡일 수 있음
- 파이: `python3 pi_led.py <서버 IP> <key>` — 파이가 서버의 `/ws/led`에 먼저 붙어 기다리고(서버가 파이로 들어올 필요 없음), 끊기면 2→30초 간격으로 다시 붙음. ESP 포트는 한 번 열어 계속 잡음. 서버 없이 시험: `python3 pi_led.py --test 3`
- 서버(`camweb.py`): `POST /api/led` (form: `key`, `slot` 1~8, `secs`(기본 10, 0이면 끌 때까지), `color` RRGGBB, `on=0`이면 끔, `all_off=1`이면 전부 끔) → `{"ok": true, "reply": "OK L3 ON"}`(ESP의 실제 답). 파이가 안 붙어 있으면 503, 5초 안에 답이 없으면 504
- `test_led.py`가 가짜 파이·가짜 LED로 셋 다 시험합니다(2026-12-03 실제 파이·ESP로 `/api/led` → `OK L3 ON` 확인, LED 배선 전).

### 옷장 천장 조명: 안 쓰는 안드로이드 폰 후레쉬
문이 열려 있는 동안 천장에 붙인 폰의 후레쉬가 켜집니다. 안드로이드 앱은 저장소 최상위 [`ClosetLight/`](../ClosetLight/README.md). 앱은 파이의 `ws://<파이>:8091/live?key=<key>&only=door`(문 열림/닫힘만, 영상 없음, `test_pi_stream.py`가 시험)에 붙습니다.

### 다른 PC로 그대로 옮기기
GitHub에는 코드와 공개 자료로 학습한 모델만 있습니다. 사용자 영상으로 학습한 26(8차), 등록 옷 사진, 녹화, 확인한 학습 장면은 올리지 않으니 USB로 옮깁니다.
1. 지금 PC의 작업 폴더에서 `pack_local.bat` → `fitmate_local.tar`(models·registered·db_cache·doorcam_web·collect·yolo\raw\data·camweb_key.txt 중 있는 것)
2. 새 PC: 위 "바로 실행"의 clone 후, `ClosetCam` 폴더에 tar를 두고 `tar -xf fitmate_local.tar` → `.\run.bat`
3. 팀 DB를 쓰면 환경변수 3개(아래 "팀 DB 연결")를 새 PC에도 넣습니다.

`models\held.pt`가 있으면 그것을, 없으면 `match\held.pt`(16차: 옷장 장면 + IMX662 화면으로 미세 학습한 26, 12-04 교체)를 씁니다. `finetune.py final <이름>`으로 만든 판을 쓰려면 `models\held.pt`로 복사합니다.

가상환경의 파이썬으로 직접 실행할 수도 있습니다.
```powershell
.venv\Scripts\python live.py --add 이름 앞.jpg 뒤.jpg 옆.jpg
.venv\Scripts\python live.py --side right
.venv\Scripts\python live.py --video 영상.mp4 --no-window
.venv\Scripts\python live.py --state
.venv\Scripts\python live.py --resolve U2 이름
```
| 명령 | 하는 일 |
|---|---|
| `--add` | 옷 1벌 등록. 사진은 앞·뒤·옆 **3장** |
| `--side` | 카메라로 실행. `--cam 1`은 다른 카메라 |
| `--video` | 녹화본으로 실행 |
| `--state` | 옷장 안/밖과 마지막 시각 |
| `--resolve` | `확인필요`로 남은 옷을 사람이 정함(`미등록`도 가능) |

결과는 `doorcam/track.jsonl`(기록)과 `doorcam/track/*.jpg`(판정에 쓴 조각)에 저장됩니다. 사용자 사진·기록 폴더는 `.gitignore`에 있어 올라가지 않습니다.

### 파이에 붙는 PC에서 판정 + 실시간 화면 (`live.py --url` + `closet_view.py`)
파이(`pi/run_here.sh`, `pi/README.md`)가 문 카메라를 보내고 내부 카메라를 판정하면, **파이와 같은 와이파이에 붙는 PC 한 대**가 `live.py`로 문 출입을 판정하고 내부 카메라 이벤트와 짝지어 `events.jsonl`·팀 DB에 남깁니다. 서버(camweb)나 Qwen은 필요 없습니다. 파이에 못 붙는 PC는 이 PC를 원격으로 조종만 합니다.

처음 한 번 (그 PC에서):
```powershell
git clone -b orbbec_doorcam https://github.com/gachon-fitmate/P-Project.git
cd P-Project\ClosetCam
git lfs pull
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File pi\key_setup.ps1 -Pi fitmate-admin@<파이 주소>
scp -r fitmate-admin@<파이 주소>:fitmate/incam models/incam
```
- `models\incam`: 내부 카메라 모델·8칸 박스(`hanger_live_slots.json`). GitHub에 없어서 파이에서 받습니다(문 닫힌 뒤 찍는 칸 전체 사진 판정에 씀). 없으면 그 판정만 빠지고 나머지는 돕니다.
- 팀 DB를 쓰면 저장소 맨 위 `.env`(팀원에게 받음, GitHub에 없음)를 손으로 복사. 시험만 할 땐 `$env:FITMATE_NO_DB=1`.
- key는 파이의 `~/fitmate/pi_stream_key.txt`: `ssh fitmate-admin@<파이 주소> cat fitmate/pi_stream_key.txt`

실행 (창 두 개):
```powershell
.venv\Scripts\python live.py --url "http://<파이 주소>:8090/stream?key=<key>" --side right --no-window
```
```powershell
.venv\Scripts\python closet_view.py "http://<파이 주소>:8090/stream?key=<key>"
```
→ 그 PC의 브라우저로 `http://localhost:8095/`. 판정을 같은 팀 DB에 두 PC가 동시에 쓰지 않도록 `live.py`는 한 PC에서만 돌립니다.

`closet_view.py` 화면:
- 문 카메라·내부 카메라 영상: 파이의 웹소켓(`:8091/live`)을 이 PC가 한 번만 받아 페이지들에 나눠 줌. 파이가 다시 켜지거나 와이파이가 끊겨도 1~4초 뒤 스스로 다시 붙음
- 배지: 문이 열려 있으면 "판정 중", 닫히면 "판정 중지"(문 센서 기준, 두 카메라 같음)
- 문 카메라 위에 live.py가 본 상자(옷/팔/옷걸이), 내부 카메라 위에 8칸 박스와 칸마다 옷걸이 모델 판정(옷 / 빈 옷걸이 / 없음), 아래에 판정 기록(`events.jsonl`)과 문 닫힌 뒤 찍은 칸 전체 사진
- 칸 다시 박스치기: 카메라가 움직였을 때 "칸 다시 박스치기"에서 1~8번을 다시 그리고 "저장 (파이에 적용)"을 두 번 누름 → 파이의 `hanger_live_slots.json`을 백업(`.<시각>.bak.json`) 후 바꾸고 파이 카메라 프로그램을 다시 켬, 이 PC의 `models\incam` 사본도 같이 바뀜. 파이에 ssh 키가 있어야 함(`FITMATE_PI=사용자@주소`로 바꿀 수 있음)
- localhost에서만 열림(다른 기기에서는 못 봄)

**속도**: `live.py`는 프레임마다 감지 모델을 돌려서 CPU가 느리면 초당 장수가 떨어집니다(12-08: i5-10210U 노트북 약 1.6~2장, held.pt만 한 장에 0.5~0.65초). 출입 판정은 실제로 받은 간격에 맞춰 기준(트랙이 끝나는 공백·최소 장수·이어 붙이는 거리)을 늘려서, 같은 녹화에서 놓친 출입이 0 → 8건으로 돌아왔습니다(초당 10장이면 전과 같음). 그래도 손이 빨리 지나가면 놓칠 수 있으니 판정은 빠른 PC에서 돌립니다.

**OpenVINO**: `openvino`가 깔려 있으면(`requirements.txt`) `live.py`가 감지 모델 두 개(`held.pt`, `pose.pt`)를 처음 쓸 때 OpenVINO로 바꿔 `models\openvino\<입력 크기>\`에 두고(약 5초, GitHub에 안 올라감), 인텔 내장 그래픽이 있으면 거기서, 없으면 CPU에서 돌립니다. `.pt`가 바뀌면 다시 만듭니다. 내장 그래픽은 모델마다 처음 한 번 컴파일에 약 40초 걸리고, 그 뒤로는 `models\openvino\cache`에서 읽어 약 4초입니다. 12-08 i5-10210U, 720p 한 장: held 163 → 50 ms, pose 100 → 37 ms, 감지 단계 전체 394 → 82 ms, 상자는 같음. 실제 파이 스트림으로 돌리면 초당 1.6~2장 → 7장, 노트북 CPU 전체 100% → 20~40%. 끄려면 `$env:FITMATE_OV=0`, 그래픽 말고 CPU로: `$env:FITMATE_OV="cpu"`. 옷 비교 모델(SigLIP·DINO)은 옷 하나에 몇 번만 돌아서 그대로 torch입니다.

## 동작
```
카메라 10장/초 → 26(YOLO26 s): 손에 든 옷 상자 → 포즈: 얼굴 상자 제거 → 상자를 이어 방향 판정(입고/출고)
   → 잘 보이는 조각 최대 5장 → 옷인지 확인 → 등록 사진과 비교 → 이진 분류기 p(등록)
   → (애매하면 그 옷이 문 앞에서 확실히 판정됐을 때의 모습과도 비교)
   → 등록 / 미등록(U번호) / 확인필요(|p-0.5| < 0.075, 사용자에게 물음)
   → 상태·시각 기록
```
| 파일 | 역할 |
|---|---|
| `live.py` | 카메라·화면·입출고 판정, 실행 명령 |
| `closet_view.py` | 사람이 보는 간이 실시간 화면(localhost:8095): 파이 문·내부 카메라 영상(웹소켓, 끊기면 다시 연결), live.py와 옷걸이 모델의 실시간 판정, 8칸, 판정 기록, 칸 다시 박스치기. live.py --url 과 같은 PC에서 `python closet_view.py "<같은 주소>"` |
| `match.py` | 조각과 등록 사진 비교(fashionSigLIP-B + DINOv2-L + 색) → 이진 분류 |
| `track.py` | 옷별 안/밖 상태와 시각. 똑같은 옷 두 벌은 두 개의 객체로 관리 |
| `test_live.py` | 방향 판정 자체 시험(모델 없이 돌아감), `python test_live.py`·`python track.py` |
| `match/held.pt` | 26: 손에 든 옷·팔·옷걸이를 찾음(YOLO26 s) |
| `match/pose.pt` | 포즈: 공식 YOLO26 n pose. 얼굴을 옷으로 잘못 잡은 상자를 버리는 데만 씀 |
| `match/match_*.pt`, `match/decider.npz` | 비교 모델과 이진 분류기 |
| `db.py` | 팀 DB(Supabase `clothes`)와 주고받기. 꺼져 있으면 아무것도 안 함 |
| `test_db.py` | 가짜 Supabase 서버로 `db.py` 시험, `python test_db.py` |
| `test_events.py` | 판정 로그와 `/api/events`·`/api/crop` 시험 |
| `camweb.py`, `camweb.html` | 브라우저 카메라 페이지(https, key 필요). 등록·모델 선택·녹화·실시간 판정. `/video?key=...`: 녹화 영상 올려 판정(2GB까지) |
| `collect.py`, `camweb_review.html` | "학습용 장면 저장" 장면 → `/review`에서 사람이 맞음/옷 아님/버림 → `collect/approved` |
| `more_data.py` | 녹화에서 학습 장면 만들기(`label`), 빈 옷걸이 녹화에 ATR 옷 합성(`synth`, `yolo/raw/data` 필요) |
| `synth_df2.py` | 빈 장면에 DeepFashion2 옷 합성(`datasets/deepfashion2/crops` 필요, 비상업·배포 금지) |
| `finetune.py` | 확인한 장면으로 26 미세 학습(`test` / `final <이름>`), CPU. `collect/synth_base` 필요 |
| `pack_local.bat` | GitHub에 없는 이 PC 자료를 `fitmate_local.tar`로 묶음 |
| `pi_cam.py` | 라즈베리파이 카메라 → `camweb.py`(웹 페이지 대신, 같은 `/ws` 형식), `--door`로 문 열렸을 때만 카메라 켬 |
| `test_pi_cam.py` | 문 자석 센서 → 카메라 켜기/끄기 판단 시험(파이 없이), `python test_pi_cam.py` |
| `pi_led.py` | 옷장 LED: 서버 `/ws/led` → 파이 → ESP32(USB 시리얼) |
| `esp_led/main.py` | ESP32 MicroPython 펌웨어: 칸 1~8 NeoPixel을 한 줄 명령으로 켜고 끔 |
| `esp_led_2pin/main.py` | 위와 같은 명령, 2핀 단색 LED 8개를 GPIO 하나씩으로 켜고 끔 |
| `test_led.py`, `test_led_2pin.py` | `/api/led`·`pi_led`·ESP 펌웨어 시험(하드웨어 없이), `python test_led.py` |
| `pi/` | 파이 5 접속(`key_setup.ps1`)·환경(`setup.sh`)·모델 속도 측정(`bench.py`, `bench_pair.py`)·센서 배선·ESP32 펌웨어 넣기, `pi/README.md` |

### 조각 전처리와 비교 (자세히)
1. **조각 모으기** (`live.py` `Events`): 서버가 받는 화면(가로 960)에서 26이 확신도 0.35 이상으로 찾은 "옷" 상자를 프레임마다 이어 한 번의 움직임으로 묶음(0.7 이상인 프레임이 한 번은 있어야 하고 최소 5프레임). 상자 영역을 여백 없이 그대로 자름(배경은 남김). 얼굴을 옷으로 잡은 상자는 포즈 모델로 미리 뺌
2. **조각 고르기** (`best`): 움직임을 시간순 5구간으로 나눠 구간마다 "확신도 × 상자 크기"가 가장 큰 조각 1장씩, 최대 5장
3. **모델 입력** (`match.square`, `embed`): 긴 변을 224에 맞추고 흰색으로 채워 224×224, BGR→RGB, 모델별 정규화(SigLIP 0.5/0.5, DINO ImageNet). 특징: fashionSigLIP-B(768), DINOv2-L(1024), 색 히스토그램(HSV, 흰 배경 제외)
4. **옷인지 확인** (`is_garment`): 조각마다 옷 / 얼굴·팔·몸 분류. 절반 넘게 옷이 아니면 버리고 `옷 아님`으로 기록, 아니면 옷으로 본 조각만 씀
5. **등록 옷 쪽**: 등록 사진을 rembg(u2net)로 배경 제거 → 같은 방법으로 특징을 뽑아 `doorcam/emb`에 저장(사진이 바뀔 때만 다시). 옷마다 앞·뒤·옆 3장(DB 옷은 앞 1장뿐이라 같은 사진 3번)
6. **비교** (`match.decide`): 모델마다 조각×등록 사진 코사인 유사도(옷마다 3장 중 최고, 조각 5장 평균) → 기준 옷 50벌 대비 z점수(등록 옷이 적으면 관계없는 옷으로 50벌을 채움) → SigLIP 1 : DINO 1 : 색 0.3으로 합쳐 가장 닮은 옷 → 이진 분류기가 그 옷이 정말 등록된 옷일 확률 p
7. **판정**: p ≥ 0.5+m 등록, ≤ 0.5−m 미등록, 사이는 확인필요(m = 0.075). 사진만으로 애매하면 "문 앞 모습"까지 넣어 한 번 더(로그 `compare`의 두 줄), 그래도 확인필요면 사용자(또는 내부 카메라 짝짓기)가 정함

**조각도 배경을 지우면?** (11-29 시험, 문 앞 영상 조각 560번, 등록 사진 = 배경 제거, m = 0.15, 문 앞 모습 포함)

| 조각 | 등록 옷 맞음 | 미등록 옷 맞음 | 확실히 틀림(다른 옷·놓침·미등록을 등록으로) |
|---|---|---|---|
| **원본(지금)** | **231/240** | **278/320** | **10** |
| 배경 제거 | 228/240 | 255/320 | 24 |

배경을 지운 조각은 미등록 옷을 등록 옷으로 잘못 판정하는 일이 8 → 20건으로 늘어서 원본을 유지합니다. 웹 페이지 설정의 "조각 배경도 지우고 비교 (시험)"을 켜면 그 세션만 배경을 지우고 비교하며, 판정 로그의 `cut`에 남습니다(판정이 몇 초 느려짐). 손에 든 흐릿한 작은 조각은 rembg가 옷 일부를 지우거나 손·팔을 남겨서, 서로 다른 옷도 "흰 배경 위의 비슷한 모양"으로 닮아 보이는 것으로 봅니다. 다만 이 시험의 등록 사진은 영상에서 자른 조각(배경 제거)이라, DB의 제품 사진과 옷걸이 시점 영상으로는 다시 재야 합니다.

**등록 사진 배경을 YOLOE 분할 마스크로 지우면?** (등록 파트 `hj_vision_model1`과 같은 방식: YOLOE-11s-seg에 옷 종류 9개를 글자로 지정, 확신도 0.05, 가장 큰 옷의 마스크 밖을 흰색으로. 같은 560번 시험)

| 등록 사진 | 조각 | 등록 옷 맞음 | 미등록 옷 맞음 | 확인필요 | 확실히 틀림 |
|---|---|---|---|---|---|
| rembg | 원본 | 231/240 | 278/320 | 41 | 10 |
| rembg | rembg | 228/240 | 255/320 | 53 | 24 |
| rembg | YOLOE 마스크 | 219/240 | 251/320 | 64 | 26 |
| YOLOE 마스크 | YOLOE 마스크 | 229/240 | 246/320 | 71 | 14 |
| **YOLOE 마스크** | **원본** | **235/240** | **279/320** | **43** | **3** |

등록 사진에만 YOLOE 마스크를 쓰고 조각은 원본으로 둘 때 가장 좋았습니다(문 앞 모습 없이 사진만: 확실히 틀림 23 → 7). 웹 페이지 설정 "등록 사진 배경 지우기"에서 세션마다 고르며(기본 rembg), 로그의 `reg_bg`에 남습니다. 특징은 방식별로 따로 저장합니다(`doorcam/emb`, `doorcam/emb_seg`).
- `match/yoloe-11s-seg.pt`(Ultralytics, 28 MB)와 `match/yoloe_text_pe.pt`(옷 종류 9개의 글자 임베딩을 한 번 계산해 둔 것)만 있으면 되고, 600 MB짜리 글자 모델은 필요 없습니다.
- 지금 DB의 제품 사진(흰 배경)에서는 두 방식 결과가 거의 같습니다. 사람이나 배경이 함께 찍힌 실제 등록 사진에서 차이가 납니다.


### 판정 로그 (다른 파트 연결)
카메라가 내린 결과는 모두 넘어갑니다(key 필요). 입출고 판정(26 → 분류 모델의 등록 사진 비교)은 모든 세션 것이 `events.jsonl`(한 줄 = 판정 1건)에, 26이 매 프레임 찾은 상자는 세션마다 `doorcam_web/<세션>/dets.jsonl`에 쌓입니다.
```
GET https://<이 PC 주소>:8000/api/events?key=...&since=<마지막으로 받은 time>&limit=500   → {"events": [...]} 오래된 것부터
GET https://<이 PC 주소>:8000/api/crop?key=...&path=<event의 crop>                         → 판정에 쓴 조각 사진(jpg)
GET https://<이 PC 주소>:8000/api/detections?key=...&since=<마지막 time>&session=<생략: 최신>  → {"session", "detections": [...]} 매 프레임 상자
```
`since`에 마지막으로 받은 `time`을 넣고 몇 초마다 부르면 새 판정만 옵니다.

| 칸 | 뜻 |
|---|---|
| `time`, `start` | 입출고가 끝난/시작한 시각 (ISO, 시간대 포함) |
| `session`, `model` | camweb 세션 폴더, 쓴 26 |
| `action` | `in` 입고 / `out` 출고 |
| `result` | `등록` / `미등록` / `확인필요` / `옷 아님`(옷이 아니라서 버린 것) |
| `garment` | 등록 옷 이름, 미등록·확인필요면 `U번호` |
| `db_id` | 팀 DB `clothes.id` (DB에서 받은 옷일 때만) |
| `p` | 등록된 옷일 확률 |
| `candidates` | 확인필요일 때 후보 옷(가까운 순) |
| `twin` | 똑같이 생긴 다른 옷이 있을 때 그 옷 |
| `compare` | 분류 모델의 비교 단계별 결과: `against`(`photos` 등록 사진만 / `photos+door` 문 앞 모습 포함), `best`(확실할 때 고른 옷, 아니면 null), `p`, `alike`(가장 닮은 3벌), `db_ids`(그 3벌의 `clothes.id`) |
| `garment_frames` | `옷 아님`일 때만: 조각 중 옷으로 본 장수(예: `2/5`) |
| `crop` | 판정에 쓴 조각 사진 경로(`/api/crop`) |
| `cut` | 조각 배경을 지우고 비교했는지(웹 설정) |
| `reg_bg` | 등록 사진 배경을 지운 방식: `rembg` / `seg`(YOLOE 마스크) (웹 설정) |
| `camera`, `start_seq`, `end_seq` | 어느 카메라(`door`)의 몇 번 프레임에서 시작해 몇 번에서 끝났는지. 번호는 보내는 쪽(지금 웹 페이지, 실제로는 라즈베리파이)이 매김 |
| `gap` | 동작 사이에 오는 길에 빠진 프레임이 있었는지(있으면 그 판정은 덜 믿을 만함) |

**칸 줄** (`"type": "칸"`, 파이 내부 카메라와 함께 쓸 때 `live.py --url`): 판정 몇 초~1분 뒤, 내부 카메라와 시각으로 짝지은 결과가 한 줄 더 옵니다. 미등록 옷이 몇 번 칸에 걸렸는지는 `result`가 `미등록`인 입고 칸 줄로 압니다(등록 옷은 DB `clothes.storage_location`에도 들어감).
문 카메라가 출입을 찾은 순간 그 시간 창에 드는 내부 카메라 이벤트를 잡아 두고, 등록 옷 비교가 끝날 때까지 기다립니다(12-08: 느린 PC에서 비교가 약 35초 걸려, 1초 뒤 걸린 옷걸이를 "옷걸이만"으로 먼저 버리던 것을 고침). 비교 결과 옷이 아니면 잡아 둔 것을 풉니다.

| 칸 | 뜻 |
|---|---|
| `time` | 짝을 지은 시각(`since`로 받기 위해. 입출고 시각은 `move_time`) |
| `action`, `result`, `garment`, `db_id`, `crop` | 짝지어진 판정의 것. 문 카메라 판정 없이 내부 카메라만 본 것이면 `result`·`garment`가 null |
| `slot` | 옷이 걸린(입고)/빠진(출고) 칸 1~8. 짝이 없으면 null |
| `hanger_time`, `hanger_state` | 내부 카메라가 본 시각, 옷걸이 상태(`with_clothes` 등) |
| `move_time` | 입고는 끝난, 출고는 시작한 시각 |

**칸 전체 줄** (`"type": "칸 전체"`): 문이 닫히고 3초 뒤(파이를 켤 때 문이 닫혀 있으면 그때도) 파이가 내부 카메라 사진 1장을 찍고, 이 PC가 받아 8칸을 한 번에 판정합니다(jy_incam `check_hanger_state.py`와 같은 모델). 실시간 칸 줄이 놓친 칸, 켜기 전부터 걸려 있던 옷을 바로잡는 데 씁니다.

| 칸 | 뜻 |
|---|---|
| `time`, `photo_time` | 기록한 시각, 사진 찍은 시각 |
| `photo` | 사진 경로(`/api/crop`) |
| `slots` | 칸 8개: `slot_id`, `state`(`with_clothes` 옷 / `empty_hanger` 빈 옷걸이 / `no_hook_detected` 옷걸이 없음 / `unknown`), `score`, `reason` |

이 PC에 내부 카메라 모델이 있어야 합니다(`models/`라 GitHub에 안 올라감): `models/incam/`에 jy_incam `pi_incam`의 `hanger_runtime.py`, `hanger_pi.json`, `hanger_live_slots.json`, `models/`를 둡니다.
```
git archive origin/jy_incam pi_incam | tar -x --strip-components=1 -C models/incam
```

```json
{"time": "2026-11-29T15:02:11.420+09:00", "start": "2026-11-29T15:02:09.900+09:00", "session": "20261129-150130-112233", "model": "held",
 "action": "out", "result": "등록", "garment": "top-03", "db_id": "3ad4…", "p": 0.91, "candidates": [], "twin": null,
 "crop": "doorcam_web/20261129-150130-112233/track/20261129-150211-420.jpg"}
```
받는 쪽 예시(Python, `pip install requests`). 3초마다 새 판정만 받아 출력합니다. key는 이 PC의 `camweb_key.txt`(서버 창에 찍히는 주소의 `key=` 뒤)입니다.
```python
import time, requests, urllib3
urllib3.disable_warnings()                      # 자체 서명 인증서라 확인을 끔
URL, KEY = "https://<이 PC 주소>:8000", "<camweb key>"
since = ""
while True:
    r = requests.get(f"{URL}/api/events", params={"key": KEY, "since": since}, verify=False, timeout=10)
    for e in r.json()["events"]:
        print(e["time"], e["action"], e["result"], e["garment"], e["db_id"])
        # 조각 사진: requests.get(f"{URL}/api/crop", params={"key": KEY, "path": e["crop"]}, verify=False).content  (jpg)
        since = e["time"]
    time.sleep(3)
```
JavaScript(Node 18+): `NODE_TLS_REJECT_UNAUTHORIZED=0`으로 실행하고 `const {events} = await (await fetch(`${URL}/api/events?key=${KEY}&since=${since}`)).json()`.

`dets.jsonl` 한 줄 = 프레임 1장: `{"seq": 프레임 번호, "camera", "time", "frame": 유닉스 시각(녹화 rec/<시각>.jpg와 같음), "lost": 바로 앞에서 빠진 장수(있을 때만), "boxes": [["옷"|"팔"|"옷걸이", 확신도, x1, y1, x2, y2(화면 비율 0~1)], ...]}`. 얼굴을 옷으로 잡은 상자는 빠진 뒤입니다.
- 사람이 나중에 고친 판정(`--resolve`)은 아직 들어가지 않습니다.
- 시험: `python test_events.py`

### 프레임 순서 (seq)
실제 구성은 카메라 2대(문·내부) → 라즈베리파이 5 → 서버이고, 순서는 파이가 매깁니다. 웹 페이지도 같은 형식으로 보내서 시험합니다.
- 프레임 1장 = `SEQ1`(4바이트) + 프레임 번호(uint32, little endian) + 찍은 시각(float64, ms, 유닉스) + JPEG. 머리가 없으면(예전 페이지) 서버가 받은 순서로 번호를 매김 (`live.unpack`)
- 시각: 보낸 쪽의 찍은 시각 간격을 그대로 쓰고, 첫 프레임에서 이 PC 시계와의 차이만큼 옮김(휴대폰 시계가 몇 초 틀려도 순서·간격 유지, `live.Clock`)
- 번호가 건너뛰면 `dets.jsonl`에 `lost`, 그 사이에 걸친 판정은 `gap: true`
- 짝짓기 서버(내부 카메라와 맞추기)는 `start_seq`·`end_seq` 순으로 줄을 세움

### 문 앞 모습 함께 비교
등록 사진(배경 제거)과 손에 든 옷 조각은 많이 달라 보입니다. 그래서 등록된 옷이 문 앞에서 한 번 **확실히** 판정되면 그때 조각을 그 옷의 "문 앞 모습"으로 두고, 사진만으로 애매할 때 함께 비교합니다(`track.py`의 `DOOR`).
문 앞 영상 시험(등록 사진 = 배경 제거한 조각, 560번): 등록된 옷 맞음 211/240 → **235/240**, 미등록 옷 맞음 302/320 → 295/320.

_확인필요를 로컬 Qwen3-VL에 묻던 단계는 12-01 팀 결정으로 뺐습니다(이전 시험: 확인필요 14건 중 10~12건 맞음, 한 건 약 20초)._

### 팀 DB 연결 (Supabase)
환경변수 3개(`SUPABASE_URL`, `SUPABASE_KEY` 서버용 키, `FITMATE_USER_ID`)를 넣고 실행하면 켜집니다. 키는 파일에 적지 않습니다. 하나라도 없으면 지금처럼 이 PC 안에서만 동작합니다.
- 시작할 때: 사용자의 `clothes` 줄과 사진을 `db_cache/`로 받아 등록된 옷으로 씀. 연결이 안 되면 마지막에 받은 목록을 씀
- 출입마다(옷으로 확인된 것만, 비교 직전)와 1분마다: DB를 다시 확인함. 바뀐 게 없으면 요청 1번, 사진은 새로 생기거나 바뀐 옷만 받음. 그래서 live.py를 다시 켜지 않아도 태블릿 등록 화면이나 앱으로 새로 등록한 옷을 알아봄
- 늦게 등록된 옷: 등록이 끝나기 전에 옷이 문을 지나면 그 출입은 미등록(U)이 됨. DB에 새 옷이 생기면 최근 30분의 미등록·확인필요 출입을 그 옷 사진과 다시 비교함
  - 확실하면 U를 그 옷으로 고침(`track.jsonl`에 `resolve … by: db`). 그 출입의 안/밖과 짝지어진 칸을 DB에 쓰고, `events.jsonl`에 `"type": "정정"` 줄을 남김
  - 30분이 지났거나 원래 등록된 옷이었어도, 사용자가 사이트의 '확인할 옷'에서 답했으면 `doorcam/claims.jsonl`(`{"garment": "U1", "db_id"}`)을 보고 같은 방식으로 고침
- 미등록·확인필요 옷은 옷장 안에 있을 때만 추적함. 나가면 더 비교하지 않고, 다시 들어오면 새 U번호가 됨. 밖에 있다던 등록된 옷이 나가면, 안에 있는 미등록 옷 중 닮은 것이 나간 것으로 봄(잘못 미등록으로 들어간 옷)
  - 애매하면 그 U의 후보에만 넣음
  - 새 옷 하나에는 U 하나만 붙임. 사용자가 미등록으로 정한 U는 건드리지 않음
- 옷장 안/밖과 위치는 `storage_location` 하나로 봄(12-10): **칸 번호("1"~"8") = 그 칸에 걸려 있음, null = 옷장에 없음**. `is_available`은 읽지도 쓰지도 않음
  - 출고: 판정되면 바로 null
  - 입고: 내부 카메라와 짝지어지면(몇 초~1분 뒤) 칸 번호. 짝이 없으면 칸을 몰라서 null로 남음. 짝짓기 전에 다시 꺼냈으면 칸을 쓰지 않음
  - 둘 다 `location_verified_at`에 시각을 적음
- 시작할 때 DB 옷의 안/밖은 `storage_location` 그대로(null = 밖), 이 PC에 출입 기록이 있으면 그 기록이 먼저. 그래서 처음 넣는 옷은 그 옷으로 입고 판정됨. 이 PC에서 `--add`로 등록한 옷은 전처럼 옷장 안에서 시작
- 표에 칸이 없는 것(방향, 시작 시각, 판정 확률, 조각 사진)은 `db_local.jsonl`에 남음. 같은 이름의 칸이 생기면 그때부터 DB로 감
- DB는 옷 하나에 사진 1장(앞)이라 뒤·옆 사진은 `db_cache/<id>/back.jpg`, `side.jpg`로 이 PC에 둠
- 미등록·확인필요 옷은 DB에 줄이 없어 `track.jsonl`에만 남음(U번호별 입고·출고·안/밖·시각). DB에 "사용 가능"으로 넣지 않음: 등록 사진·분석이 없어 추천에 쓸 수 없음.
- 예정: 미등록 옷이 입고되면 화면에 "등록 안 된 옷이 들어갔어요" 알림 → 사용자가 사진 3장으로 등록하도록 안내

**학습 자료(26)**: 합성 장면 6,000장(ATR·LVIS 공개 자료) + 사람이 옷을 들고 있는 실제 장면 8,576장(Action Genome·Charades). 시험 영상의 사람·옷 장면은 학습에 넣지 않았습니다(합성 배경에 같은 옷장의 사람 없는 사진 3장만 씀).

## 측정한 정확도
45초 영상 1개(옷 5벌, 이동 7번, 손으로 표시한 장면 130장 + 빈 장면 81장), 입력 크기 640.

| 항목 | 결과 |
|---|---|
| 든 옷 찾기(IoU 0.5, 신뢰도 0.25) | 85 % |
| 빈 장면에서 잘못 찾음 | 17 % |
| 입출고 판정 | 7/7, 거짓 0 |
| 등록/미등록 판정(옷 4벌 등록, 등록 사진은 같은 영상의 다른 이동 장면) | 7/7, 두 조합 모두 |
| 처리 시간 | 장면당 약 0.17초(데스크톱 CPU). 10장/초보다 느리면 가장 최근 장면만 봄 |

**한계**
- 영상 1개, 사람 1명, 옷장 1개이고 **방향 판정 기준값은 이 영상으로 맞췄습니다.** 다른 날·다른 옷장에서 같은 성적이 나온다고 볼 수 없습니다.
- 등록 사진은 실제 휴대폰 사진이 아니라 같은 영상의 장면으로 시험했습니다.
- 등록된 옷이 하나도 없으면 미등록 옷끼리의 구분에서 1건이 `확인필요`가 됐습니다.
- **노트북 내장 카메라로는 아직 시험하지 못했습니다**(녹화본으로만 시험). 개발 PC에 카메라가 없습니다.

## 26 학습 기록
`match/held.pt`는 6차입니다. 위와 같은 영상·조건(640, 신뢰도 0.25)에서 잰 값입니다.

| 차수 | 바뀐 점 | 찾기 | 빈 장면 오탐 | 입출고 |
|---|---|---|---|---|
| 2차 | 합성 10,000장, 옷걸이(LVIS)·Charades 옷 조각 추가 | 65 %* | 44 %* | - |
| 3차 | 아무것도 안 든 사람, 입은 옷, 가까운 옷 추가 | 73 %* | 47 %* | - |
| 4차 | 3차 이어서 학습 | 75 % | 30 % | - |
| 5차 | 색 블록·줄무늬 옷, 더 긴 학습 | 84 % | 12 % | 7/7 (등록 판정 1건 틀림) |
| **6차** | 합성 6,000장 + 옷을 든 실제 장면 8,576장 | **85 %** | **17 %** | **7/7, 등록 판정 모두 맞음** |
| 7차 s | 6차에서 이어서 새 합성 장면으로 학습 | 85 % | 22 % | 5/7 |
| 7차 m | 큰 모델 새로 학습 | 75 % | 40 % | - |

\* 960 기준(초기 판은 960으로만 쟀음). 모두 YOLO26 s, 7차 m만 YOLO26 m.

- 합성 장면을 더 넣는 것만으로는 85 %에서 오르지 않았고(7차), 큰 모델(m)도 나아지지 않았습니다.
- 시험 영상의 옷으로 미세 학습하면 처음 보는 옷 기준 찾기가 92~93 %로 오르지만(한 벌씩 빼고 학습한 뒤 그 옷으로 시험) 오탐은 27~28 %로 그대로이고, 입출고는 오히려 5/7(7차 기반)이 됐습니다. 사용자 영상이 들어가 있어 이 판은 올리지 않습니다.
- 다음(8차): 실제 옷장 앞에 고정한 카메라로 장면을 모아 사람이 확인한 것(특히 옷이 아닌 것을 옷으로 잡은 장면)으로 6차를 미세 학습하고, 학습에 쓰지 않은 영상의 **입출고 단위 정답률**로 고릅니다. 목표는 입출고 40건 이상에서 95 %.

## 사용 조건
**비상업·연구용.** 학습에 쓴 공개 자료(DeepFashion-MultiModal, Charades 등)가 비상업 조건이고, YOLO26(Ultralytics)은 AGPL-3.0입니다. 학습 자료의 사진은 저장소에 없습니다.

---

# 이전 방식: Orbbec Astra 녹화 + Qwen3-VL 판정
아래는 `doorcam.py`·`detect.py`를 쓰는 이전 방식입니다. 위 프로그램과 따로 동작합니다.

옷장 위에 단 Orbbec Astra(깊이 카메라)가 문이 열린 동안 사용자를 녹화하고,
백엔드가 녹화본에서 옷을 찾아 어떤 옷을 꺼냈는지·넣었는지 기록합니다.

| 파일 | 역할 |
|---|---|
| `doorcam.py` | 카메라 녹화(문 열림 감지, 깊이로 사람 감지, 녹화) + 백엔드 판정(`--worker`) |
| `detect.py` | 옷 찾기: OWLv2(글자로 탐지) → SAM(픽셀 분할) → 깊이로 사용자와 함께 있는 옷만 남김 |
| `test_doorcam.py` | 가짜 프레임으로 세션 분리·녹화·판정 로직 테스트 |
| `astra_capabilities.md` | Astra Mini가 실제로 지원하는 해상도·속성 목록 (온도·레이저 직접 제어는 미지원) |

## 동작
1. **카메라**: 컬러 밝기로 문 열림 판단(닫힌 문은 빛을 막음). 깊이 레이저는 문이 열린 동안만 켬(Astra 발열 대책). 10초 넘게 어두우면 컬러 카메라도 끄고 1초마다 한 장만 찍어 밝기 확인, 밝아지면 약 2초 안에 다시 켜짐.
2. **녹화**: 문이 열린 동안 `doorcam/<시각>/colour/*.jpg`(품질 80), `depth/*.png`(16-bit mm)를 10 fps로 저장. 원본 장면은 3일 보관 후 삭제, 전체 5 GB를 넘으면 오래된 것부터 삭제(판정에 쓴 장면·결과는 문 열림 1회당 약 1 MB로 계속 보관).
3. **판정**(`--worker`): 사람이 잡힌 처음·마지막 10장 중 가장 선명한 장면 → `detect.find`로 옷 조각 추출 →
   조각마다 Qwen3-VL이 등록된 옷 중 몇 번인지 판별(FashionCLIP으로 후보 5벌) → 꺼냄 = 닫을 때만 있는 옷, 넣음 = 열 때만 있는 옷.
   후보는 상태로 제한: 닫을 때 장면은 옷장 안에 있는 옷만, 열 때 장면은 밖에 나가 있는 옷만 비교.

![구성도](orbbec_pipeline.png)

## 실행
```bash
python doorcam.py --closet <옷장코드> --show   # 카메라(실시간 창: b = 빈 장면 기억, q = 종료)
python doorcam.py --worker                     # 백엔드 판정
python doorcam.py --stop                       # 카메라 정상 종료(레이저 끔). 강제 종료하면 레이저가 켜진 채 남을 수 있음
python test_doorcam.py
```

## 준비물
- Astra (USB 2BC5:0404) + Orbbec OpenNI2 SDK 폴더(`OPENNI2_DIR`, 기본 `~/Downloads/Orbbec/OpenNI2/sdk/libs`), `pip install openni`
- `transformers`, `torch`, `torchvision`, `opencv-python`, `pillow` (모델: `google/owlv2-base-patch16-ensemble`, `facebook/sam-vit-base`)
- 판정 단계는 Fitmate 옷장 서버 모듈(`web.py`, `extract.py`, `retrieve.py`)과 로컬 Qwen3-VL 서버(아래)를 씁니다. 옷장 서버 모듈은 이 브랜치에 포함돼 있지 않습니다.

## 로컬 Qwen3-VL 서버 (llama.cpp)
모델 파일(5.8 GB)은 GitHub 파일 크기 제한(100 MB)을 넘어서 저장소에 넣지 않습니다. 각자 받아서 띄웁니다.

| 항목 | 값 |
|---|---|
| 모델 | [`Qwen/Qwen3-VL-8B-Instruct-GGUF`](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF) 의 `Qwen3VL-8B-Instruct-Q4_K_M.gguf` (5.0 GB) |
| 비전 인코더 | 같은 저장소의 `mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf` (0.75 GB) |
| 서버 | [llama.cpp 릴리스](https://github.com/ggml-org/llama.cpp/releases) Windows x64 빌드. 우리는 b12176 Vulkan 빌드 사용 (AMD RX 580). NVIDIA는 CUDA 빌드 |

**1. 모델 받기**
```bash
pip install -U huggingface_hub
hf download Qwen/Qwen3-VL-8B-Instruct-GGUF Qwen3VL-8B-Instruct-Q4_K_M.gguf mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf --local-dir models
```

**2. 서버 실행** (llama.cpp 압축을 푼 폴더에서)
```bash
llama-server -m models/Qwen3VL-8B-Instruct-Q4_K_M.gguf --mmproj models/mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf -ngl 99 -c 4096 -np 1 --host 127.0.0.1 --port 8090
```

**3. 확인**
```bash
curl http://127.0.0.1:8090/health
```
`{"status":"ok"}`가 나오면 준비 완료. 코드는 OpenAI 호환 주소 `http://127.0.0.1:8090/v1/chat/completions`로 요청합니다.

**주의**
- `-c 4096` 유지: GPU 메모리 8 GB(RX 580)에서 `-c 8192`로 올렸더니 답이 `GGGG...`로만 나왔습니다.
- 4096에서도 오래 켜 두면 가끔 같은 `GGGG...` 상태가 됩니다. 이때는 서버를 재시작하면 됩니다. 코드는 이 답을 서버 고장으로 보고 해당 기록을 오류로 남겨 나중에 다시 판정합니다.
- `-ngl 99` = 모든 층을 GPU에 올림. GPU 메모리가 부족하면 숫자를 줄이세요(일부는 CPU에서 돌아 느려짐).
- 한 번에 사진 약 20장까지(문맥 4096 토큰)라 판정은 조각마다 따로 묻습니다.

## 확인된 것 / 한계
- 저장 사진 기준 비교: SegFormer는 손에 든 옷을 티셔츠와 합침, Grounding DINO는 흔들린 든 옷을 놓침, OWLv2+SAM이 둘 다 잡음.
- 등록 사진 합성 4건(든 바지 무시, 갈색 재킷 꺼냄, 군복 꺼냄, 갈색 재킷 넣음) 모두 정답. 실제 옷장 장착 상태 검증은 아직.
- CPU 기준 기록당 1분 안팎. 기준값(`DARK`, `CLOSER_MM`, `MIN_SCORE` 등)은 장착 후 조정 필요.
