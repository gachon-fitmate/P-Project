# 옷장 내부 카메라 배포본

라즈베리파이에서 문 센서와 내부 카메라를 읽고, 새 옷걸이가 확인되면 노트북으로 홈 번호·순서·상태를 보낸다. 나중에 Pi에서 촬영해 전달한 사진은 노트북에서 따로 분석할 수 있다. 두 실행 파일이 같은 8개 홈 좌표와 같은 가중치를 사용한다.

## 파일 역할

| 파일 | 역할 |
| --- | --- |
| `hanger_pi.py` | Pi에서 문 열림을 기다렸다가 실시간 추론하고 신규 옷걸이 이벤트를 보낸다. |
| `door_sensor.py` | GPIO 또는 파일에서 문 상태를 읽고 순간적인 센서 떨림을 걸러낸다. |
| `hanger_runtime.py` | 고리 탐지, 홈 매칭, 상태 분류, 이벤트 전송에 쓰는 공통 코드다. |
| `hanger_pi.json` | 카메라, 센서, 노트북 수신 주소와 추론 기준을 설정한다. |
| `hanger_live_slots.json` | 설치 사진에서 직접 지정한 1~8번 홈 좌표다. 좌표는 1280×720 화면을 기준으로 보정했고 0~1 비율로 저장한다. |
| `models/detect5.pt` | 최종 환경 사진까지 추가 학습한 YOLO 고리 탐지 가중치다. |
| `models/classify-3.pt` | 직접 붙인 상태 라벨로 `classify2`에서 50 epoch 추가 학습한 가중치다. |
| `receive_hanger_events.py` | 노트북에서 HTTP 이벤트 수신을 시험하는 프로그램이다. |
| `check_hanger_state.py` | 사진 한 장을 받아 8개 홈의 상태를 JSON으로 출력한다. 노트북에서도 실행할 수 있다. |
| `requirements.txt` | 모델 실행에 사용한 Ultralytics 버전이다. |

## 1. Pi에 복사하고 단독으로 확인하기

Pi에는 `hanger_pi.py`, `door_sensor.py`, `hanger_runtime.py`, JSON 두 개, `models/` 폴더, `requirements.txt`를 같은 폴더에 둔다. 프로젝트 폴더에서 아래 명령을 실행한다. Raspberry Pi OS에 카메라·GPIO 패키지가 이미 설치돼 있으면 해당 설치 명령은 생략한다.

```sh
sudo apt install -y python3-venv python3-opencv python3-gpiozero
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

USB 카메라는 설정의 `camera.backend`에 `v4l2`를 쓴다. 리본 케이블 카메라라면 `sudo apt install -y python3-picamera2`로 설치하고 `picamera2`로 바꾼다. 카메라가 두 대라면 `camera.index`에 옷장 내부 카메라 번호를 넣는다. 영상은 보정에 쓴 카메라와 같은 위치·구도에서 1280×720으로 받는다.

```sh
python hanger_pi.py --stdout-only
```

문을 열어 빈 홈에 새 옷걸이를 거는 순서대로 터미널 출력이 쌓인다. 프로그램 시작 전에 걸려 있던 옷걸이는 초기 배치로 인식한다.

기본 센서 설정은 BCM GPIO18의 `pinctrl` 읽기다. 팀의 문 카메라 프로그램이 GPIO18을 `gpiozero`로 사용하는 경우에도 핀을 추가로 점유하지 않는다. 팀 코드와 같은 극성을 사용해 `hi`는 문 열림, `lo`는 문 닫힘이다. Pi에서 `pinctrl get 18`을 실행한 뒤 문을 움직이면 핀 값이 바뀌는지 확인할 수 있다. 내부 카메라 프로그램이 GPIO를 단독으로 쓰는 구성에서는 `door.source`를 `gpiozero`로 바꿔 풀업을 설정할 수 있다. 문 상태를 파일로 받는 구성이라면 `door.source`를 `file`로, `door.path`를 `open` 또는 `closed`가 적힌 파일 경로로 지정한다.

## 2. 노트북으로 결과 보내기

Pi와 노트북을 같은 네트워크에 연결하고, 노트북에서 아래 명령을 실행한다.

```powershell
python .\receive_hanger_events.py --port 8766
```

Pi의 `hanger_pi.json`에서 `endpoint`를 `http://노트북의_IP:8766/events/hanger`로 바꾸고, Pi에서 아래 명령을 실행한다. 팀의 수신 서버를 사용할 때는 그 서버의 실제 POST 주소를 입력한다.

```sh
python hanger_pi.py
```

노트북으로 보내는 한 건의 예시는 아래와 같다.

```json
{"slot_id": 3, "sequence": 1, "state": "with_clothes"}
```

## 3. 사진 한 장으로 최종 상태 확인하기

노트북에 `check_hanger_state.py`, `hanger_runtime.py`, JSON 두 개, `models/`, `requirements.txt`를 둔다. `python -m pip install -r requirements.txt`로 의존성을 준비한 뒤, Pi에서 전달받은 사진 경로를 넘긴다.

```powershell
python .\check_hanger_state.py --image .\closed_door.jpg
```

결과의 `slots` 배열에 홈마다 `slot_id`, `state`, `score`, `reason`이 들어간다. 상태는 `empty_hanger`(빈 옷걸이), `with_clothes`(옷이 걸림), `no_hook_detected`(고리 미검출), `unknown`(판단 보류)이다. `reason`으로 한 홈에 고리가 여러 개 들어왔거나 분류 기준을 통과하지 못한 경우를 확인할 수 있다. 문 닫힘 후 사진을 찍고 전송하는 쪽에서 촬영 시점을 정하고, 이 프로그램에는 저장된 사진 한 장을 전달한다.

## 동작과 조정값

문이 열리면 순번을 1부터 시작한다. 고리 탐지 모델이 찾은 박스의 중심을 홈 박스에 매칭하고, 고리 아래를 잘라 상태 분류 모델에 입력한다. 새 고리가 약 2초 유지되면 이벤트를 한 번 보낸다. 이미 확정된 홈의 상태가 바뀌어도 순번은 늘지 않는다. 같은 프레임에서 들어온 시각이 같으면 홈 번호가 작은 쪽이 먼저다. 문이 닫히면 추론을 멈추고, 다시 열리면 순번을 초기화한다. 신뢰도가 낮으면 `unknown`으로 보내며 홈 번호와 순번은 포함된다.

`hanger_pi.json`에서 아래 값을 조정할 수 있다.

| 설정 | 기본값 | 조정하면 바뀌는 것 |
| --- | ---: | --- |
| `hook_conf` | 0.60 | 고리를 인정하는 탐지 신뢰도 기준. 낮추면 약하게 잡힌 고리가 더 들어오고 오탐도 늘 수 있다. |
| `hook_imgsz` | 640 | 고리 탐지 입력 크기. 32의 배수로 지정한다. 낮추면 Pi에서 빨라질 수 있고 작은 고리가 덜 잡힐 수 있다. |
| `min_state_score` | 0.70 | 상태를 확정하는 분류 신뢰도 기준. 올리면 판단 보류가 늘어난다. |
| `crop_width`, `crop_height` | 0.10, 0.55 | 고리 아래를 자르는 영역의 화면 대비 너비와 높이. 너비를 줄이면 옆 옷이 덜 들어가지만 옷걸이 몸통이 잘릴 수 있다. |
| `arrival_seconds` | 2.0초 | 새 옷걸이 진입과 기존 옷걸이 제거를 확인하는 시간. |
| `state_confirm_frames` | 3 | 진입을 확정할 때까지 같은 상태가 연속으로 나와야 하는 프레임 수. |
| `door.debounce_seconds` | 0.2초 | 문 센서가 새 상태를 얼마나 유지해야 인정하는지 정하는 시간. |

상태 분류 입력 크기는 224다. 학습한 구도와 비슷한 영역을 유지하려면 자르는 영역의 기본값으로 먼저 확인한다. 홈 박스 자체를 바꾸려면 `hanger_live_slots.json`에 새 보정 좌표를 저장한다.
