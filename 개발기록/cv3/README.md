# 옷걸이 상태 감지

8개 홈에서 고리를 탐지하고, 고리 아래를 잘라 빈 옷걸이와 옷이 걸린 옷걸이를 구분한다. 실시간 화면, 라즈베리파이 이벤트, 사진 분석은 같은 홈 배치와 모델 설정을 사용한다.

## 준비

Python 환경에 `python -m pip install ultralytics==8.4.216`으로 의존성을 설치한다. 별도로 전달받은 가중치는 `cv3` 안의 아래 경로에 둔다.

| 모델 | 경로 |
|---|---|
| 고리 탐지 `detect5` | `hanger_runs/detect5/weights/best.pt` |
| 옷걸이 상태 분류 `classify2` | `hanger_state_runs/classify2/weights/best.pt` |

`hanger_live_slots.json`에는 최종 환경 촬영 사진을 기준으로 초기 좌표를 넣었다. 설치한 카메라의 위치나 영상 비율에 맞춰 아래 보정을 한 번 실행한다.

## 실시간 확인과 홈 보정

```text
python hanger_live.py --camera 1 --state-test --calibrate
```

`Space`로 화면을 멈추고 왼쪽부터 1~8번 홈의 고리 위치에 박스를 그린다. 빈 홈도 포함한다. 박스마다 `Enter`로 확정하고, 8개를 다 그린 뒤 `Esc`를 누르면 좌표가 저장된다. 화면에 홈별 상태와 분류 점수가 표시되며 `Q`로 닫을 수 있다. 이후 실행에는 `--calibrate`를 생략한다. `--camera`에는 연결된 카메라 번호를 넣는다.

## 라즈베리파이 실시간 이벤트

`hanger_pi.example.json`을 `hanger_pi.json`으로 복사하고, 카메라와 이벤트 수신 주소 `endpoint`를 지정한다. 문 상태를 관리하는 프로그램은 `door_state_file`에 `open` 또는 `closed`를 써야 한다. CSI 카메라를 쓰는 환경에는 Picamera2가 필요하다.

```text
python hanger_pi.py --config hanger_pi.json
```

문이 열리면 순서를 초기화하고, 새로 들어온 옷걸이의 고리가 홈 안에서 2초 동안 확인되면 JSON을 출력하고 같은 내용을 `endpoint`에 POST한다. 이벤트 예시는 `{"slot_id":3,"sequence":1,"state":"with_clothes"}`이다.

## 문을 닫은 뒤 사진 한 장 분석

보정에 사용한 것과 같은 구도의 카메라 사진을 전달한다. 문이 닫힌 뒤 3초 대기와 촬영은 문 제어 프로그램에서 처리하고, 저장된 사진 경로를 인수로 지정한다.

```text
python hanger_snapshot.py --image closed_door.jpg
```

표준 출력의 `slots` 배열에는 1~8번의 `slot_id`, `state`, `score`, `reason`이 들어간다. 상태는 `empty_hanger`(빈 옷걸이), `with_clothes`(옷이 걸림), `no_hook_detected`(고리 미검출), `unknown`(판단 보류)으로 표시한다. 고리 탐지 기준은 0.60, 상태 확정 기준은 0.70이다.
