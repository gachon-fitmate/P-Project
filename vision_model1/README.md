# 비전 모델 1 · 의류 등록 전처리

새 옷을 등록할 때 카메라 영상을 LLM에 넘기기 전에 거치는 전처리 단계다.
영상에서 등록할 옷만 찾아 잘라내고, 옷의 종류와 속성을 정해 팀 DB에 등록한다.
방법마다의 정확도와 지금 구성을 고른 이유는 [성능 평가](#성능-평가)에 있다.

## 처리 흐름

<img width="480" alt="처리 흐름" src="docs/pipeline.png" />

| 단계 | 하는 일 | 모델 |
|---|---|---|
| 탐지 | 옷을 찾고, 등록에 쓸 만하게 찍혔는지 판정 | YOLOE (사전학습) |
| 크롭 | 박스 영역만 자르고 옷이 아닌 픽셀을 흰색으로 덮음. 함께 잘린 얼굴은 지움 | 탐지 모델의 마스크, YuNet (사전학습) |
| 종류 분류 | 상의 / 하의 / 외투 | 속성을 추출하는 LLM (기본). ResNet18(직접 학습)은 예비 |
| 방향 확인 | 두 장을 찍은 뒤 사진이 실제로 앞면과 뒷면인지 확인. 바뀌어 찍혔으면 바로잡고, 같은 면이면 다시 찍게 함 | 속성을 추출하는 LLM |
| 속성 추출 | 세부 종류, 색, 무늬, 소매, 길이를 정해진 값 목록에서 선택 | OpenAI API 또는 소형 LLM |
| DB 등록 | 앞면 크롭 이미지와 종류, 추출한 속성을 팀 DB에 저장 | Supabase |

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
├── weights/            학습한 분류 모델(category.pt, category_public.pt), 얼굴 탐지 모델
├── demo_webcam.py      웹캠으로 등록 흐름 실행
├── server.py           태블릿 등록 화면용 웹 서버
├── compare.py          종류를 정하는 방법 비교
├── web/index.html      태블릿 등록 화면
├── tests/              단위 시험
├── docs/pipeline.png   처리 흐름 그림
└── requirements.txt
```

`data/`(촬영 사진, 학습용 이미지)는 저장소에 포함하지 않는다.

## 설치

```bash
pip install -r requirements.txt
```

파이썬 3.13에서 확인했다. `requirements.txt` 의 버전은 개발 PC에 설치된 그대로이고, GPU로 학습하려면 PyTorch 안내에 따라 CUDA 판 `torch`, `torchvision` 을 먼저 설치한다.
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
| `--save-crop out/` | 크롭된 이미지를 `<폴더>/<방향>/` 에 남김 |
| `--collect top` | 학습 데이터 수집 (`demo_webcam.py` 전용). 옷마다 `data/raw`, `data/crops` 아래에 `<번호>_<종류>` 폴더를 새로 만들어 원본과 크롭을 남김 |
| `--llm` | 촬영이 끝나면 LLM으로 속성을 추출해 출력 (`OPENAI_API_KEY` 필요) |
| `--llm-backend ollama` | 속성 추출을 OpenAI API 대신 이 PC의 소형 모델로 (Ollama 실행 필요) |
| `--category resnet` | 종류(상의/하의/외투)를 정하는 쪽. `resnet`, `gemma`, `gpt` 중 하나. 속성 추출은 그대로 |
| `--db` | 촬영이 끝나면 팀 DB에 등록 (아래 [DB 등록](#db-등록) 참고) |
| `--no-guide` | 안내선 없이 화면 전체에서 옷을 찾음 |

스페이스 등록 시작(끝난 뒤에는 다음 옷), `r` 처음으로, `q` 종료. 분류 가중치(`weights/category.pt`)가 없으면 분류 모델의 종류 분류는 건너뛴다.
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
`server.py` 를 단독으로 켜면 같은 네트워크의 누구나 접속할 수 있다. 서비스로 쓸 때는 아래처럼 사이트를 거친다.

#### 서비스 사이트(ClosetVoice) 안에서

실제 서비스에서는 이 화면을 `ClosetVoice` 사이트의 **옷 등록** 메뉴 안에 그대로 넣어 쓴다(`ClosetVoice/run.py` 가 `server.py` 를 함께 켠다). 사이트 안에 들어가 있으면 이 화면은 다음처럼 동작한다.

- 전체 화면으로 바꾸지 않는다. 전체 화면은 사이트가 맡아서 메뉴가 가려지지 않는다.
- **끝내기**를 누르면 처음 화면으로 돌아가는 대신 사이트에 `{type: "fitmate:finish"}` 를 알린다. 사이트는 DB에 저장된 것을 다시 읽어 확인한 뒤 다음 화면으로 넘어가고, 저장되지 않았으면 넘어가지 않는다.
- 사이트는 이 화면의 요소 id(`start`, `next`, `result`, `guide-bar`, `busy`, `busy-text`, `message`)로 진행 상황을 읽고 음성으로 단추를 누른다. 이 id 는 바꾸지 않는다.

이미 찍어 둔 사진은 다음과 같이 처리한다.

```bash
python -m vision.pipeline run front.jpg back.jpg --save out/
```

## 학습

종류 분류는 두 단계로 학습한다. 공개 데이터로 옷의 종류를 폭넓게 익힌 뒤, 실제 카메라로 찍은 사진으로 이어서 학습한다.

| 파일 | 내용 |
|---|---|
| `weights/category_public.pt` | 1단계. 공개 데이터로만 학습한 모델. 2단계의 시작점이고 비교에도 쓴다 |
| `weights/category.pt` | 2단계. 1단계 모델에서 시작해 촬영 사진 전부와 공개 데이터 종류별 100장을 섞어 이어서 학습한 모델. LLM 호출이 실패했을 때와 `--category resnet` 일 때 쓴다 |

학습 결과는 `out/weights/` 에 생긴다(`--out` 으로 바꿀 수 있다). 확인한 뒤 `weights/` 로 직접 옮긴다. 등록에 쓰는 모델을 실수로 덮어쓰지 않도록 기본 저장 위치를 `weights/` 와 나눴다.

### 1. 공개 데이터 (DeepFashion2)

[DeepFashion2](https://github.com/switchablenorms/DeepFashion2)의 validation 세트를 내려받아 압축을 푼 뒤 실행한다.

```bash
python -m vision.deepfashion2 --src <압축을 푼 폴더> --zip      # → data/public/, data/public.zip
python -m vision.train --extra data/public    # → out/weights/category.pt
```

만들어진 파일을 `weights/category_public.pt` 로 둔다.

라벨의 윤곽선대로 옷을 하나씩 잘라 종류별 폴더에 저장한다. 크롭 단계가 내보내는 이미지와 같은 형태다.
13개 종류는 아래와 같이 묶었고, 많이 가려졌거나 일부만 확대된 옷은 제외했다.

| 종류 | DeepFashion2 종류 |
|---|---|
| 상의 | short sleeve top, long sleeve top |
| 하의 | shorts, trousers, skirt |
| 외투 | short sleeve outwear, long sleeve outwear |
| 제외 | vest, sling, 원피스 4종 |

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

폰으로 찍은 사진은 종류 폴더(`top`, `bottom`, `outer`)에 옷마다 앞면, 뒷면 순서로 넣어 두고 한 번에 가져온다.
옷마다 번호를 새로 붙여 `data/raw` 에 원본을, `data/crops` 에 크롭을 만든다. 옷을 찾지 못한 사진은 원본만 남고,
결과는 `out/add/` 에 한 장으로 모아 준다.

```bash
python -m vision.pipeline add 사진폴더      # 사진폴더/top, bottom, outer → data/raw + data/crops
```

크롭이 `data/crops` 에 준비되면 1단계 가중치에서 이어서 학습한다. 저장소의 `weights/category.pt` 는 이 명령으로 만들었다.

```bash
python -m vision.train --init weights/category_public.pt --lr 1e-4 --extra data/public --extra-per-class 100 --workers 0
# → out/weights/category.pt  (확인한 뒤 weights/ 로 복사)
```

공개 데이터를 섞은 이유는 [성능 평가](#성능-평가)에 있다. 촬영 사진만으로 이어서 학습하면 처음 보는 사람의 옷에서 거의 나아지지 않았다.

`--init` 에는 늘 1단계 가중치(`category_public.pt`)를 준다. `category.pt` 는 이미 이어서 학습한 모델이라, 여기서 다시 시작하면 같은 사진으로 두 번 학습하게 된다.

`--save-raw` 로 원본만 모았을 때는 크롭을 먼저 만든다. 옷은 폰 사진을 가져올 때와 같은 방법으로 고른다.
결과는 `out/crops` 에 생기므로, 확인한 뒤 `data/crops` 로 옮긴다.

```bash
python -m vision.pipeline crop      # data/raw → out/crops
```

학습과 검증은 옷 단위로 나눈다. 같은 옷의 사진이 양쪽에 섞이면 검증 정확도가 실제보다 높게 나오기 때문이다.
촬영 사진이 있으면 검증은 촬영 사진으로만 한다. 공개 데이터는 `--extra-per-class` 로 종류별 장수를 정해 일부만 섞을 수 있다.

### 3. 처음 보는 사람의 옷으로 평가

검증용 옷은 가장 좋은 에폭을 고르는 데 쓰이므로, 그 옷으로 잰 정확도는 실제보다 높게 나온다. 또 옷을 섞어서 나누면
같은 사람의 옷, 같은 날 같은 배경에서 찍은 사진이 학습과 검증 양쪽에 들어간다. 그래서 성능은 한 사람의 옷을 통째로
학습에서 빼고, 그 옷으로만 잰다. 옷 번호는 가져온 순서대로 붙였으므로 번호 구간이 곧 옷 주인이다
(06~45번, 46~75번, 76~90번이 각각 한 사람. 01~05번은 주인을 몰라 양쪽에서 뺀다).

```bash
# 46~75번을 빼고 학습 (공개 데이터를 종류별 100장 섞음)
python -m vision.train --init weights/category_public.pt --lr 1e-4 --exclude 1-5,46-75 \
    --extra data/public --extra-per-class 100 --workers 0 --out out/person_split/mixed

# 뺀 옷으로 분류 모델끼리 비교 (LLM을 부르지 않는다). 추가 학습 전 모델은 weights/ 의 것을 함께 비교한다
python compare.py --src data/crops --cropped --only 46-75 --weights out/person_split/mixed --no-llm

# 같은 옷으로 Gemma, GPT 까지 비교
python compare.py --src data/crops --cropped --only 46-75 --weights out/person_split/mixed
```

`--workers 0` 이면 같은 시드로 늘 같은 결과가 나온다.

## 성능 평가

모든 비교는 학습에 쓰지 않은 한 사람의 옷 29벌(46~75번, 크롭이 없는 58번 제외. 상의 10, 하의 9, 외투 10)로 했다.
위 [처음 보는 사람의 옷으로 평가](#3-처음-보는-사람의-옷으로-평가)의 명령을 그대로 실행한 결과다. 옷 한 벌의 앞면·뒷면 사진으로 종류를 정하고 옷 단위로 채점한다.
정답은 사진을 찍은 사람이 사진을 넣은 종류 폴더다.

### 분류 모델 학습 방법

| 모델 | 전체 | 상의 | 하의 | 외투 |
|---|---|---|---|---|
| 공개 데이터만 학습 (`category_public.pt`) | 22/29 (76%) | 7/10 | 9/9 | 6/10 |
| + 촬영 사진으로 이어서 학습 | 23/29 (79%) | 8/10 | 9/9 | 6/10 |
| + 촬영 사진과 공개 데이터 종류별 100장을 섞어 이어서 학습 | 25/29 (86%) | 6/10 | 9/9 | 10/10 |

촬영 사진만으로는 1벌 더 맞힌 데 그쳤다. 촬영 사진의 수가 적어 다른 사람의 옷까지 일반화하지 못한 것으로 본다.
공개 데이터를 섞자 외투를 모두 맞혔다. 대신 상의 2벌을 더 틀렸다.

### 종류를 정하는 방법

세 방법 모두 속성(세부 종류, 색 등)은 같은 GPT가 추출하고, 종류를 누가 정하는지만 다르다. 분류 모델은 위 표의 마지막 모델이다.

| 종류를 정하는 쪽 | 전체 | 외투 | 한 벌 처리 시간 | GPT 토큰 (입력/출력) | 앞뒤 확인 (맞음/모름/틀림) |
|---|---|---|---|---|---|
| ResNet18 | 25/29 (86%) | 10/10 | 4.3초 | 3,217 / 206 | 29/0/0 |
| Gemma (`gemma4:e4b`, 이 PC) | 21/29 (72%) | 2/10 | 16.3초 | 2,773 / 215 | 25/1/3 |
| **GPT (`gpt-5.6`)** | **28/29 (97%)** | 9/10 | **4.0초** | 3,723 / 210 | 29/0/0 |

그래서 **종류도 GPT가 속성과 같은 요청에서 정하는 것을 기본으로 둔다** (`--llm` 만 주면 이렇게 동작한다).

- 가장 정확했다. 틀린 것은 외투 1벌(75번)뿐이다.
- 시간이 늘지 않는다. 분류 모델로 종류를 정해도 속성을 묻느라 GPT를 한 번은 불러야 하는데, 그 한 번의 요청에서 종류까지 정하기 때문이다.
- 대신 GPT 입력 토큰이 한 벌에 500개쯤(약 16%) 더 든다. 종류를 고를 목록을 함께 보내기 때문이다. 토큰을 줄여야 하면 `--category resnet` 으로 바꾼다.
- Gemma는 외투 10벌 중 8벌을 틀렸고, 개발 PC에서 종류를 정하는 데만 한 벌에 10초가 걸려 쓰지 않는다.
- 분류 모델은 GPT 호출이 실패했을 때 종류를 정하는 예비로 남긴다.

### 크롭을 하는 이유

같은 29벌을 탐지·크롭 없이 원본 사진 그대로 GPT에 보내 비교했다.

```bash
python compare.py --src data/raw --no-crop --only 46-57,59-75 --versions gpt
```

| GPT에 보낸 사진 | 전체 | 한 벌 처리 시간 | GPT 입력 토큰 |
|---|---|---|---|
| 크롭 | 28/29 (97%) | 4.0초 | 3,723 |
| 원본 | 28/29 (97%) | 4.0초 | 3,147 |

이 사진들은 문에 건 옷걸이를 찍어 배경이 깨끗하고 사람이 없어서, 크롭 여부가 종류 정확도를 바꾸지 않았다(틀린 옷도 75번으로 같다).
01~05번 원본에는 얼굴이 함께 찍혀 있어 외부 API로 보내지 않으려고 이 비교에서 뺐다.
등록 화면에서는 옷을 몸 앞에 들고 찍으므로 크롭은 정확도보다 다음 일을 한다. 이 효과들은 숫자로 재지 않았다.

- 함께 찍힌 얼굴을 지워 외부 API와 DB로 보내지 않는다.
- 입고 있는 옷과 들고 있는 옷이 함께 찍혀도 들고 있는 옷만 고른다.
- DB와 화면에 배경 없는 옷 사진을 올린다.
- 분류 모델은 크롭으로 학습했으므로 크롭을 넣어야 한다.

### 한계

- 시험 옷이 29벌이라 1벌이 3.4%p다. 한 번 측정한 값이고, 방법끼리 몇 벌 차이인지로 읽는다.
- 크롭은 폰 사진에서 만들었다. 태블릿 카메라 앞에서 안내선에 맞춰 찍는 등록 환경과 조명, 화질, 드는 방식이 다르다.
- 정답이 있는 것은 종류뿐이라 색, 무늬 같은 속성의 정확도는 재지 않았다.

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
| `done` | 두 장 모두 저장됨 |

LLM과 추출 항목은 `vision/config.py` 의 `LLM_BACKENDS`, `ATTRIBUTES` 에서 바꾼다.
속성 추출은 OpenAI API와 이 PC에서 돌리는 소형 모델(Ollama, 기본 `gemma4:e4b`) 중에서 고를 수 있다. 입력 사진과 값 목록이 같아서 두 쪽의 정확도, 속도, 비용을 그대로 비교할 수 있다.

```bash
ollama pull gemma4:e4b                         # 처음 한 번
python demo_webcam.py --llm-backend ollama
```

소형 모델을 쓰는 구성으로 실행하면 시작할 때 모델을 미리 올리고, 쓰지 않는 동안에도 내려가지 않게 유지한다. Ollama는 마지막 요청 뒤 5분이 지나면 모델을 내리는데, 다시 올리는 십여 초 동안 등록 화면이 멈추기 때문이다.

`vision_model1/.env` 에 Langfuse 키(`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`)가 있으면 LLM을 호출할 때마다 입력, 응답, 소요 시간, 토큰 사용량이 Langfuse에 기록된다. 키가 없으면 기록 없이 동작한다.
`--llm` 만 주면 종류(상의/하의/외투)도 속성을 추출하는 LLM이 함께 정하고, 그 값을 화면과 DB에 쓴다. LLM을 쓰지 않으면 분류 모델의 답을 그대로 쓴다.

종류를 누가 정하는 것이 정확한지 비교할 수 있도록, 속성 추출은 그대로 두고 종류를 정하는 쪽만 `--category` 로 바꿀 수 있다. 어느 쪽을 고르든 분류 모델의 답은 터미널에 함께 출력한다.

| `--category` | 종류를 정하는 쪽 | 속성 추출 |
|---|---|---|
| `resnet` | 직접 학습한 분류 모델 | 종류를 고정해 두고 LLM이 나머지를 추출 |
| `gemma` | 이 PC의 소형 모델 (종류만 묻는다) | 위와 같음 |
| `gpt` | OpenAI API | 종류와 속성을 한 번의 요청으로 추출 |

방향 확인은 LLM이 한다. 두 장을 다 찍은 뒤에 사진이 실제로 어느 면인지도 LLM에게 묻는다. 앞뒤가 바뀌어 찍혔으면 순서를 바로잡고, 같은 면이 두 번 찍혔으면 빠진 면만 다시 찍게 한다. 방향은 가장 먼저 부르는 LLM에게 묻는다. `--category gemma` 처럼 소형 모델이 앞에 있는 구성에서는 잘못 찍힌 사진이 유료 API까지 가지 않는다. 무지 티셔츠처럼 앞뒤를 구분할 단서가 없으면 안내한 순서를 그대로 믿는다.
처음에는 방향도 분류 모델로 거르려 했지만, 앞뒤가 비슷한 옷이 많아 사진만으로 학습하기 어려웠다. 속성을 물을 때 같은 요청에서 방향까지 확인하면 호출이 늘지 않아 LLM에 맡겼다.

속성 이름은 팀 DB의 `clothes.attributes` 와 같다. 색, 무늬, 길이처럼 값 목록이 있는 속성은 LLM이 그 안에서만 답하도록 응답 형식으로 제한한다. 답이 정해진 값으로 나와야 정답과 비교해 정확도를 잴 수 있고, DB에서도 같은 속성끼리 묶인다.

### 속성 표

| 속성 | 값 |
|---|---|
| 세부 종류 (`clothing_type`) | 상의: 티셔츠, 셔츠, 폴로셔츠, 맨투맨, 후드티, 니트 |
| | 하의: 청바지, 슬랙스, 면바지, 조거팬츠, 카고팬츠, 치마 |
| | 외투: 재킷, 청재킷, 코트, 트렌치코트, 패딩, 점퍼, 후드집업, 가디건, 조끼 |
| 색 (`colors`) | 검정, 흰색, 회색, 베이지, 갈색, 남색, 파랑, 하늘색, 카키, 초록, 빨강, 주황, 분홍, 노랑, 보라. 넓은 면적 순으로 최대 2개 |
| 무늬 (`pattern`) | 무지, 줄무늬, 체크, 도트, 프린트, 배색 |
| 소매 (`sleeve_length`) | 민소매, 반소매, 긴소매. 하의는 해당 없음 |
| 길이 (`garment_length`) | 상의·외투: 짧음, 보통, 긺. 하의: 반바지, 긴바지 (치마는 해당 없음) |
| 설명 (`description`) | 눈에 보이는 특징을 한두 문장으로. 세부 종류, 색, 무늬, 소매(하의는 바지 길이)는 위에서 고른 단어를 그대로 쓴다 |

목록에 맞는 값이 없으면 `기타`로 받는다. 값마다의 판단 기준은 `ATTRIBUTES` 의 `desc` 에 있고, LLM에 그대로 전달된다.

- 반바지는 세부 종류가 아니라 길이로 적는다. 세부 종류는 생김새로 나눈 것이라, 길이로 나눈 말이 섞이면 데님 반바지가 청바지인지 반바지인지 정해지지 않는다.
- 다른 옷 위에 걸쳐 입는 후드집업, 가디건, 조끼는 외투로 본다.
- 핏은 묻지 않는다. 손에 들고 찍은 사진으로는 입었을 때의 품을 판단할 근거가 없다.
- 추천 단계는 설명 문장과 코디 조건 문장을 비교해 옷을 찾는다. 양쪽이 같은 말을 쓰도록 설명 문장에 이 값들을 그대로 넣고, 추천 쪽 지시문(`Recommendation/prompts.py`)에도 같은 목록을 적어 둔다. 목록을 바꾸면 그 지시문과 이미 등록된 옷의 설명, 추천 쪽 색인을 함께 다시 만들어야 한다.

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

`--llm` 을 함께 주면 LLM이 추출한 설명과 속성도 같은 줄에 채운다. 추천 파트의 분석 스크립트가 채우는 칸(`description`, `attributes`,
`color`, `pattern`, 분석 상태)을 채우므로, 분석 스크립트는 이 옷을 이미 분석한 옷으로 보고 건너뛴다. 옷 한 벌에 LLM을 한 번만 부르게 된다.
`attributes` 안의 항목은 분석 스크립트의 것과 달리 위 속성 표의 항목이다.
등록 단계에서 채운 줄은 `attributes` 안의 `extracted_by: vision_model1` 로 구분할 수 있다.
`--llm` 없이 등록하면 이름, 종류, 이미지 정보까지만 채우고 속성은 분석 스크립트에 맡긴다.
DB에는 옷 한 벌당 사진이 한 장만 들어가므로 앞면을 올린다. 종류는 앞·뒤 두 장의 분류 결과를 합쳐 정한 값이고, `--llm` 을 함께 주면 LLM이 정한 값이다.

코드에서 직접 부를 때는 다음과 같이 쓴다.

```python
from vision.db import connect, register_garment

row = register_garment(session.results, client=connect())   # row["id"] 가 clothes.id
row = register_garment(session.results, client=connect(), attributes=attrs, model="gpt-5.6")   # 속성까지
```

## 종류 결정 방법 비교

종류(상의/하의/외투)를 누가 정하느냐에 따른 차이를 같은 사진으로 비교한다. `--save-raw` 로 모은 사진(`data/raw/<옷ID>_<종류>/<방향>/`)을
등록할 때와 같은 방법으로 오려 방법마다 차례로 넣고, 폴더 이름의 종류를 정답으로 채점한다.

```bash
python compare.py                             # resnet_public, resnet, gemma, gpt 모두
python compare.py --versions resnet gpt       # 일부만
python compare.py --weights 다른폴더          # 다른 폴더의 분류 모델로
python compare.py --src data/crops --cropped --only 46-75   # 학습에서 뺀 옷만 (오려 둔 사진으로)
python compare.py --src data/crops --cropped --only 46-75 --no-llm   # 분류 모델끼리만, LLM 비용 없이
python compare.py --src data/raw --no-crop --only 46-57,59-75 --versions gpt   # 탐지·크롭 없이 원본 그대로
```

`--only` 에는 `vision.train --exclude` 로 학습에서 뺀 옷 번호를 준다(위 [처음 보는 사람의 옷으로 평가](#3-처음-보는-사람의-옷으로-평가) 참고).

`resnet_public` 은 촬영 사진으로 이어서 학습하기 전의 분류 모델(`weights/category_public.pt`)이다. 등록에는 쓰지 않고,
이어서 학습한 효과를 보려고 비교에만 넣는다. 파일이 없으면 건너뛴다.

방법별 종류 정확도, 걸린 시간(종류가 정해지기까지 / 전체), 토큰 수를 표로 출력하고 `out/compare/<실행 시각>/` 에 남긴다.

| 파일 | 내용 |
|---|---|
| `results.csv` | 옷 한 벌 × 방법 하나가 한 줄 |
| `summary.csv` | 방법별 요약 (출력된 표와 같다) |
| `crops/` | 모델에 실제로 들어간 사진 |

Langfuse 키가 있으면 옷 한 벌 × 방법 하나가 기록 하나(`compare_<방법>`)로 남는다. 방법 이름이 태그로, 맞혔는지가 `category_correct` 점수로 붙고,
한 번의 실행은 같은 세션으로 묶인다. 분류 모델은 LLM 호출이 아니어서 결과를 `resnet_category` 구간으로 따로 적는다.

## 단계별 비교

각 단계의 기여도를 비교할 수 있도록 `Pipeline.run()` 에서 단계를 끌 수 있다. 크롭을 하지 않은 원본과의 비교는 `compare.py --no-crop` 으로 했다([크롭을 하는 이유](#크롭을-하는-이유)).

| 인자 | 끄면 |
|---|---|
| `use_crop=False` | 탐지·크롭 없이 원본 사진을 그대로 사용 |
| `remove_bg=False` | 박스만 자르고 배경은 남김 |
| `use_category=False` | 종류 분류 생략 |

## 시험

`vision_model1` 폴더에서 실행한다. 모델 파일, 카메라, API, DB 없이 돈다.

```bash
python -m unittest discover tests
```

| 파일 | 확인하는 것 |
|---|---|
| `test_detect.py` | 촬영 상태 판정, 여러 후보 중 들고 있는 옷 고르기 |
| `test_session.py` | 시작 전에는 저장하지 않음, 2초 유지 뒤 저장, 뒤집기 전 저장 안 함, 흔들림 봐주기, 앞뒤 바로잡기와 다시 찍기 |
| `test_llm.py` | 값 목록 제한, 세부 종류로 종류 정하기, 목록 밖 값이면 다시 묻기, 방향을 물을 때 답을 알려 주지 않기 |
| `test_db.py` | 저장할 한 줄의 모양, 사진을 먼저 올리고 줄을 넣는 순서, 종류가 없으면 아무것도 쓰지 않기 |
| `test_data_split.py` | 옷 단위 나누기, 옷 번호로 빼기, 공개 데이터 뽑기가 시드로 고정되는지 |
| `test_compare.py` | `--only` 로 고른 옷만 비교에 들어가는지 |

## 라이선스

탐지에 사용하는 Ultralytics 패키지는 AGPL-3.0 이다.
DeepFashion2는 비상업적 연구 목적으로만 사용할 수 있고 재배포가 금지되어 있어, 데이터와 그로부터 만든 이미지는 저장소에 포함하지 않는다.
`weights/` 의 분류 모델은 DeepFashion2로 학습했으므로 같은 조건에 따라 비상업적 용도로만 사용한다.
