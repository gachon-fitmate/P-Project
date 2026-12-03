# 비전 모델 1 · 의류 등록 전처리

새 옷을 등록할 때 카메라 영상을 LLM에 넘기기 전에 거치는 전처리 단계다.
영상에서 등록할 옷만 찾아 잘라내고, 안내한 방향대로 찍혔는지 확인한 뒤 옷의 종류를 분류한다.

## 처리 흐름

<img width="480" alt="처리 흐름" src="https://github.com/user-attachments/assets/5545020b-8085-4520-a5bf-0e66c0eda099" />

| 단계 | 하는 일 | 모델 |
|---|---|---|
| 탐지 | 옷을 찾고, 등록에 쓸 만하게 찍혔는지 판정 | YOLOE (사전학습) |
| 크롭 | 박스 영역만 자르고 옷이 아닌 픽셀을 흰색으로 덮음. 함께 잘린 얼굴은 지움 | 탐지 모델의 마스크, YuNet (사전학습) |
| 방향 확인 | 안내한 방향과 다른 면을 보여준 경우를 걸러냄 | ResNet18 (직접 학습) |
| 종류 분류 | 상의 / 하의 / 외투 | ResNet18 (직접 학습) |
| 속성 추출 | 종류, 세부 종류, 색, 무늬, 길이 등을 정해진 값 목록에서 선택 | OpenAI API 또는 소형 LLM |
| DB 등록 | 앞면 크롭 이미지와 종류를 팀 DB에 저장 | Supabase |

## 폴더 구조

```
vision_model1/
├── vision/
│   ├── config.py       경로, 라벨, 기준값
│   ├── detect.py       옷 탐지, 촬영 상태 판정
│   ├── crop.py         크롭, 배경 제거
│   ├── classifier.py   분류 모델 정의, 저장/로드, 추론
│   ├── dataset.py      이미지 로딩, 학습용 데이터셋
│   ├── train.py        분류 모델 학습
│   ├── deepfashion2.py DeepFashion2에서 학습용 이미지 만들기
│   ├── pipeline.py     사진 단위 처리
│   ├── session.py      등록 진행 (방향별 촬영 순서 관리)
│   ├── llm.py          LLM 속성 추출
│   └── db.py           팀 DB 등록
├── weights/            학습한 분류 모델, 얼굴 탐지 모델
├── demo_webcam.py      웹캠으로 등록 흐름 실행
├── server.py           태블릿 등록 화면용 웹 서버
├── web/index.html      태블릿 등록 화면
├── train_colab.ipynb   Colab 학습 노트북
└── requirements.txt
```

`data/`(촬영 사진, 학습용 이미지)는 저장소에 포함하지 않는다.

## 설치

```bash
pip install -r requirements.txt
```

탐지 모델 가중치는 처음 실행할 때 자동으로 내려받는다.
얼굴 탐지 모델(`weights/face_detection_yunet_2023mar.onnx`)은 [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)의 YuNet(MIT 라이선스)이다. 옷을 몸 앞에 들고 찍으면 옷 위쪽의 얼굴이 크롭에 같이 들어오는 경우가 있어, LLM에 보내거나 DB에 올리기 전에 지운다.

## 실행

등록을 시작한 뒤, 화면 가운데의 안내선 안에 옷을 펼쳐 들고 안내에 따라 앞면과 뒷면을 보여준다. 옷이 제대로 잡힌 채 2초가량 가만히 유지되면 저장하고 다음 방향으로 넘어간다. 저장까지 남은 시간은 화면에 숫자로 표시한다.

옷을 펴서 들고 있는 장면만 저장되도록 다음 조건을 둔다.

- 시작 신호 뒤에만 저장한다. 옷을 들기 전에 입고 있는 옷이 등록되는 것을 막는다.
- 탐지는 안내선 주변에서만 하고, 그 영역 밖으로 이어지는 옷은 받지 않는다.
- 옷이 안내선의 가로나 세로를 일정 비율 이상 채워야 한다.
- 남은 시간을 세는 동안 옷이 크게 움직이면 처음부터 다시 센다. 손이 흔들려 판정이 잠깐 끊기는 정도는 봐준다.
- 한 장을 저장한 뒤에는 옷이 움직인 것을 확인한 다음에만 다음 방향을 받는다.

### 웹캠

```bash
python demo_webcam.py
```

| 옵션 | 설명 |
|---|---|
| `--source 1` | 다른 카메라 번호, 또는 영상 파일 경로 |
| `--save-raw data/raw/01_top` | 저장된 원본을 `<폴더>/<방향>/` 에 남김 (학습 데이터 수집용) |
| `--save-crop out/` | 크롭된 이미지를 남김 |
| `--llm` | 촬영이 끝나면 LLM으로 속성을 추출해 출력 (`OPENAI_API_KEY` 필요) |
| `--llm-backend ollama` | 속성 추출을 OpenAI API 대신 이 PC의 소형 모델로 (Ollama 실행 필요) |
| `--category resnet` | 종류(상의/하의/외투)를 정하는 쪽. `resnet`, `gemma`, `gpt` 중 하나. 속성 추출은 그대로 |
| `--db` | 촬영이 끝나면 팀 DB에 등록 (아래 [DB 등록](#db-등록) 참고) |
| `--no-guide` | 안내선 없이 화면 전체에서 옷을 찾음 |

스페이스 등록 시작(끝난 뒤에는 다음 옷), `r` 처음으로, `q` 종료. 분류 가중치가 없으면 방향 확인과 종류 분류는 건너뛴다.
안내선의 위치와 통과 기준은 `vision/config.py` 의 "등록 진행" 항목에서 조정한다.

### 태블릿 화면

옷장에 달린 태블릿을 등록 화면으로 쓸 때는 웹 서버를 실행하고 태블릿 브라우저로 접속한다.
태블릿은 카메라 영상을 보내고 안내를 표시하기만 하고, 탐지와 판정은 서버를 실행한 PC에서 한다.

```bash
python server.py --llm --db
```

1. PC와 태블릿을 같은 네트워크에 연결한다.
2. 서버를 실행하면 출력되는 주소(`https://<PC 주소>:8443`)를 태블릿 브라우저에서 연다.
3. 인증서 경고가 뜨면 '고급 → 계속'으로 넘어가고 카메라 사용을 허용한다.

브라우저는 https 로 연 화면에서만 카메라를 허용하므로, 서버를 처음 실행할 때 자체 서명 인증서를 `certs/` 에 만든다. 경고는 이 때문에 뜬다.
옵션은 `--source` 를 빼고 웹캠 실행과 같고, 포트는 `--port` 로 바꾼다. 주소 끝에 `?camera=back` 을 붙이면 태블릿 뒷면 카메라를 쓴다.
태블릿을 세로로 세워 쓸 때 안내선을 따로 두려면 `GUIDE_BOX_PORTRAIT` 에 값을 넣는다.

이미 찍어 둔 사진은 다음과 같이 처리한다.

```bash
python -m vision.pipeline run front.jpg back.jpg --save out/
```

## 학습

종류 분류는 두 단계로 학습한다. 공개 데이터로 옷의 종류를 폭넓게 익힌 뒤, 실제 카메라로 찍은 사진으로 이어서 학습한다.
방향 확인은 촬영 사진으로만 학습한다.

### 1. 공개 데이터 (DeepFashion2)

[DeepFashion2](https://github.com/switchablenorms/DeepFashion2)의 validation 세트를 내려받아 압축을 푼 뒤 실행한다.

```bash
python -m vision.deepfashion2 --src <압축을 푼 폴더> --zip      # → data/public/, data/public.zip
python -m vision.train --task category --extra data/public     # → weights/category.pt
```

라벨의 윤곽선대로 옷을 하나씩 잘라 종류별 폴더에 저장한다. 크롭 단계가 내보내는 이미지와 같은 형태다.
13개 종류는 아래와 같이 묶었고, 많이 가려졌거나 일부만 확대된 옷은 제외했다.

| 종류 | DeepFashion2 종류 |
|---|---|
| 상의 | short sleeve top, long sleeve top |
| 하의 | shorts, trousers, skirt |
| 외투 | short sleeve outwear, long sleeve outwear |
| 제외 | vest, sling, 원피스 4종 |

DeepFashion2의 방향 라벨은 정면과 '옆 또는 뒤'로만 나뉘어 있어 방향 확인 학습에는 쓰지 않았다.

### 2. 촬영 사진

촬영 사진은 옷마다 폴더를 만들고 그 안에 방향별 폴더를 둔다. 라벨은 폴더 이름에서 읽는다.

```
data/raw/
├── 01_top/        <옷 번호>_<종류>   종류: top(상의), bottom(하의), outer(외투)
│   ├── front/
│   └── back/
└── 02_bottom/
    ├── front/
    └── back/
```

```bash
python -m vision.pipeline crop                                                # data/raw → data/crops (탐지·크롭)
python -m vision.train --task category --init weights/category.pt --lr 1e-4   # 1단계 가중치에서 이어서 학습
python -m vision.train --task view                                            # 방향 확인 → weights/view.pt
```

학습과 검증은 옷 단위로 나눈다. 같은 옷의 사진이 양쪽에 섞이면 검증 정확도가 실제보다 높게 나오기 때문이다.
촬영 사진이 있으면 검증은 촬영 사진으로만 한다.
Colab에서는 `train_colab.ipynb` 를 위에서부터 실행한다.

## 다른 코드에서 사용

사용자가 등록 버튼을 누르면 `start()` 를 부르고, 프레임이 들어올 때마다 `step()` 을 호출해 돌려받은 문구와 안내선을 화면에 표시한다.

```python
from vision.pipeline import Pipeline
from vision.session import RegistrationSession
from vision.llm import extract_attributes

session = RegistrationSession(Pipeline())
session.start()                          # 부르기 전에는 status 가 idle 이고 저장하지 않는다
while not session.done:
    state = session.step(frame)          # frame: PIL 이미지 또는 파일 경로
    show(state.message, state.hint, state.guide)   # guide: 안내선 박스 (x1, y1, x2, y2), 프레임 픽셀 좌표

attrs = extract_attributes(session.results)   # OPENAI_API_KEY 필요. backend="ollama" 면 이 PC의 소형 모델
```

| `state.status` | 의미 |
|---|---|
| `idle` | `start()` 를 기다리는 중 |
| `waiting` | 옷을 기다리는 중. `hint` 에 통과하지 못한 이유가 들어 있다 |
| `holding` | 옷이 잡혔고 유지 시간을 채우는 중. `remaining` 에 남은 시간(초)이 들어 있다 |
| `captured` | 한 장 저장됨. `message` 가 다음 방향 안내로 바뀐다 |
| `wrong_view` | 안내한 방향과 다른 면으로 판단되어 다시 요청 |
| `done` | 두 장 모두 저장됨 |

LLM과 추출 항목은 `vision/config.py` 의 `LLM_BACKENDS`, `ATTRIBUTES` 에서 바꾼다.
속성 추출은 OpenAI API와 이 PC에서 돌리는 소형 모델(Ollama, 기본 `gemma4:e4b`) 중에서 고를 수 있다. 입력 사진과 값 목록이 같아서 두 쪽의 정확도, 속도, 비용을 그대로 비교할 수 있다.

```bash
ollama pull gemma4:e4b                         # 처음 한 번
python demo_webcam.py --llm-backend ollama
```

소형 모델을 쓰는 구성으로 실행하면 시작할 때 모델을 미리 올리고, 쓰지 않는 동안에도 내려가지 않게 유지한다. Ollama는 마지막 요청 뒤 5분이 지나면 모델을 내리는데, 다시 올리는 십여 초 동안 등록 화면이 멈추기 때문이다.

`vision_model1/.env` 에 Langfuse 키(`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`)가 있으면 LLM을 호출할 때마다 입력, 응답, 소요 시간, 토큰 사용량이 Langfuse에 기록된다. 키가 없으면 기록 없이 동작한다.
속성을 추출할 때는 종류(상의/하의/외투)도 LLM이 다시 정하고, 그 값을 화면과 DB에 쓴다. 분류 모델은 공개 데이터로만 학습한 상태라 손에 든 외투를 상의나 하의로 답하는 경우가 있어서다. LLM을 쓰지 않으면 분류 모델의 답을 그대로 쓴다.

종류를 누가 정하는 것이 정확한지 비교할 수 있도록, 속성 추출은 그대로 두고 종류를 정하는 쪽만 `--category` 로 바꿀 수 있다. 어느 쪽을 고르든 분류 모델의 답은 터미널에 함께 출력한다.

| `--category` | 종류를 정하는 쪽 | 속성 추출 |
|---|---|---|
| `resnet` | 직접 학습한 분류 모델 | 종류를 고정해 두고 LLM이 나머지를 추출 |
| `gemma` | 이 PC의 소형 모델 (종류만 묻는다) | 위와 같음 |
| `gpt` | OpenAI API | 종류와 속성을 한 번의 요청으로 추출 |
두 장을 다 찍은 뒤에는 사진이 실제로 어느 면인지도 LLM에게 묻는다. 앞뒤가 바뀌어 찍혔으면 순서를 바로잡고, 같은 면이 두 번 찍혔으면 빠진 면만 다시 찍게 한다. 방향은 가장 먼저 부르는 LLM에게 묻는다. `--category gemma` 처럼 소형 모델이 앞에 있는 구성에서는 잘못 찍힌 사진이 유료 API까지 가지 않는다. 무지 티셔츠처럼 앞뒤를 구분할 단서가 없으면 안내한 순서를 그대로 믿는다.

속성 이름은 팀 DB의 `clothes.attributes` 와 같다. 색, 무늬, 길이처럼 값 목록이 있는 속성은 LLM이 그 안에서만 답하도록 응답 형식으로 제한한다. 답이 정해진 값으로 나와야 정답과 비교해 정확도를 잴 수 있고, DB에서도 같은 속성끼리 묶인다.

## DB 등록

`--db` 를 주면 촬영이 끝난 옷을 팀 DB(Supabase)의 `clothes` 표에 한 줄로 추가하고, 앞면 크롭 이미지를 `clothes-images` 저장소에 올린다.
접속 값은 `vision_model1/.env` 에 적는다. 이 파일은 저장소에 올리지 않는다.

```
SUPABASE_URL=https://<프로젝트>.supabase.co
SUPABASE_KEY=<서버용 키>
IMPORT_USER_ID=<옷 주인으로 기록할 사용자 UUID>
```

```bash
python demo_webcam.py --db
```

여기서 채우는 값은 이름, 종류, 이미지 정보까지다. 색과 무늬 같은 속성은 추천 파트의 분석 스크립트가 저장된 이미지를 읽어 채운다.
DB에는 옷 한 벌당 사진이 한 장만 들어가므로 앞면을 올린다. 종류는 앞·뒤 두 장의 분류 결과를 합쳐 정한 값이고, `--llm` 을 함께 주면 LLM이 정한 값이다.

코드에서 직접 부를 때는 다음과 같이 쓴다.

```python
from vision.db import connect, register_garment

row = register_garment(session.results, client=connect())   # row["id"] 가 clothes.id
```

## 단계별 비교

각 단계의 기여도를 비교할 수 있도록 `Pipeline.run()` 에서 단계를 끌 수 있다.

| 인자 | 끄면 |
|---|---|
| `use_crop=False` | 탐지·크롭 없이 원본 사진을 그대로 사용 |
| `remove_bg=False` | 박스만 자르고 배경은 남김 |
| `use_category=False` | 종류 분류 생략 |
| `use_view=False` | 방향 분류 생략 |

## 라이선스

탐지에 사용하는 Ultralytics 패키지는 AGPL-3.0 이다.
DeepFashion2는 비상업적 연구 목적으로만 사용할 수 있고 재배포가 금지되어 있어, 데이터와 그로부터 만든 이미지는 저장소에 포함하지 않는다.
`weights/` 의 분류 모델은 DeepFashion2로 학습했으므로 같은 조건에 따라 비상업적 용도로만 사용한다.
