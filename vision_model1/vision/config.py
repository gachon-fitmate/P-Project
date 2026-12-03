"""경로, 라벨, 기준값 모음. 환경에 따라 바뀌는 값은 여기서만 고친다."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"      # 촬영 원본
CROP_DIR = ROOT / "data" / "crops"   # 탐지·크롭을 거친 학습용 이미지
PUBLIC_DIR = ROOT / "data" / "public"  # 공개 데이터(DeepFashion2)에서 만든 학습용 이미지
WEIGHT_DIR = ROOT / "weights"

# 폴더 이름과 모델 출력에 쓰는 라벨. 순서가 곧 클래스 인덱스다.
CATEGORIES = ["top", "bottom", "outer"]
VIEWS = ["front", "back"]
KOREAN = {
    "top": "상의", "bottom": "하의", "outer": "외투",
    "front": "앞면", "back": "뒷면",
}

# ---- 탐지 ----
# yoloe-*.pt 는 텍스트 프롬프트로 대상을 지정하는 사전학습 모델이라 추가 학습 없이 쓸 수 있다.
# 직접 학습한 YOLO 가중치를 쓸 때는 경로만 바꾸면 된다.
DETECT_WEIGHTS = "yoloe-11s-seg.pt"
DETECT_PROMPTS = [
    "shirt", "t-shirt", "sweater", "hoodie",
    "jacket", "coat", "pants", "jeans", "skirt",
]
DETECT_CONF = 0.05       # 후보로 남길 최소 신뢰도. 사전학습 모델은 점수가 낮게 나와서 작게 잡았다.
PICK = "largest"         # 여러 벌이 잡혔을 때 고르는 기준: largest | center | conf

# 촬영 상태 판정 기준. 카메라 화각과 설치 위치에 맞춰 조정한다.
READY_MIN_CONF = 0.10    # 이보다 낮으면 옷이 아닐 가능성이 높다고 본다
READY_MIN_AREA = 0.10    # 화면 대비 박스 넓이. 너무 멀리서 든 경우를 걸러낸다
READY_EDGE_MARGIN = 0.01  # 박스가 화면(안내선을 쓸 때는 탐지 영역) 끝에 닿으면 옷이 잘린 것으로 본다

# ---- 등록 진행 (카메라 스트림) ----
# 화면에 고정으로 그려 두는 안내선. 사용자가 이 안에 옷을 맞춰 들게 해서 거리와 위치를 일정하게 만든다.
# 화면 너비·높이에 대한 비율 (x1, y1, x2, y2). None 이면 안내선 없이 화면 전체에서 찾는다.
# 위쪽은 안내 문구가 표시되는 자리라 비워 둔다.
GUIDE_BOX = (0.24, 0.22, 0.76, 0.97)
# 세로로 세운 화면(옷장에 붙인 태블릿)에서 따로 쓸 안내선. None 이면 GUIDE_BOX 를 그대로 쓴다.
# 세로 화면은 폭이 좁아 GUIDE_BOX 그대로면 외투의 양옆이 안내선 밖으로 나가서 좌우만 넓혔다.
# 안내선이 클수록 카메라 가까이에서 찍을 수 있지만, 화면을 거의 다 쓰는 크기(0.05, 0.03, 0.95, 0.97)로
# 해 보니 탐지 영역이 화면 전체가 되어 입고 있는 옷과 배경이 후보에 섞이고 옷을 잘 잡지 못했다.
GUIDE_BOX_PORTRAIT = (0.18, 0.22, 0.82, 0.97)
GUIDE_SEARCH_PAD = 0.10  # 탐지는 안내선보다 이만큼(안내선 긴 변 대비) 넓게 본다. 살짝 벗어난 옷도 찾아서 안내하기 위함
GUIDE_MIN_INSIDE = 0.90  # 옷 박스 넓이 중 안내선 안에 들어와야 하는 비율
# 옷 박스가 안내선의 가로나 세로 중 한쪽을 이 비율 이상 채워야 한다. 멀리서 든 옷과, 몸에 걸치거나
# 입고 있어 작게 잡힌 옷을 걸러낸다. 넓이로 재면 바지처럼 길쭉한 옷이 불리해서 변 길이로 잰다.
GUIDE_MIN_SPAN = 0.65

START_DELAY = 3.0        # 시작 신호 뒤 이 시간(초) 동안은 저장하지 않는다. 옷을 들어 올릴 여유
READY_HOLD = 2.0         # 이 시간(초) 동안 계속 통과해야 저장한다. 남은 시간을 화면에 세어 준다
READY_GRACE = 0.3        # 유지 시간을 세는 동안 판정이 이 시간(초) 이하로 끊긴 것은 이어서 센다
HOLD_MIN_IOU = 0.7       # 세는 동안 박스가 처음 위치와 이만큼은 겹쳐야 한다. 덜 겹치면 움직인 것으로 보고 다시 센다
CAPTURE_COOLDOWN = 2.0   # 저장 후 다음 방향을 받기까지 기다리는 시간(초). 옷을 돌릴 여유
# 한 장을 저장한 뒤에는 옷이 움직인 것을 본 다음에만 다음 방향을 받는다. 박스가 저장 때 위치와
# FLIP_MAX_IOU 보다 덜 겹치거나 판정이 끊긴 상태가 FLIP_MIN_AWAY 초 이어지면 움직인 것으로 본다.
FLIP_MAX_IOU = 0.5
FLIP_MIN_AWAY = 0.3
# 방향 확인은 느슨하게 건다. 무지 티셔츠나 바지처럼 앞뒤가 비슷한 옷은 모델도 자주 틀리기 때문에,
# 다른 방향이라고 강하게 확신할 때만 다시 요청하고 그마저도 횟수를 넘기면 안내 순서를 믿는다.
VIEW_REJECT_CONF = 0.8
VIEW_MAX_REJECTS = 2
# 두 장을 다 찍은 뒤 LLM이 같은 면이 두 번 찍혔다고 하면 빠진 면을 다시 찍게 한다. 앞뒤가 비슷한 옷에서
# LLM이 계속 같은 면이라고 답하면 등록을 끝낼 수 없으므로, 이 횟수를 넘기면 안내한 순서를 믿는다.
VIEW_MAX_RETAKES = 1
LLM_CHECK_VIEWS = True   # 속성을 추출할 때 사진이 실제로 어느 면인지도 LLM에게 묻는다

# ---- 크롭 ----
CROP_PAD = 0.03          # 박스 바깥으로 남기는 여백(박스 긴 변 대비)
BG_COLOR = (255, 255, 255)
# 옷을 몸 앞에 들면 옷 바로 위의 얼굴이 옷 영역에 같이 묶여 크롭에 남는 경우가 있다. 크롭은 외부 API로
# 보내고 DB에도 올리므로, 얼굴을 따로 찾아 지운다. 파일이 없으면 이 단계는 건너뛴다.
FACE_WEIGHTS = WEIGHT_DIR / "face_detection_yunet_2023mar.onnx"   # OpenCV Zoo 의 YuNet (MIT)
FACE_CONF = 0.6
# 옷 박스의 위쪽 이 비율 안에 중심이 있는 얼굴만 지운다. 더 아래에 있는 얼굴은 옷에 인쇄된 그림으로 본다
FACE_ZONE = 0.25

# ---- 분류 ----
ARCH = "resnet18"
IMG_SIZE = 224

# ---- LLM ----
# 속성 추출에 쓸 LLM. "openai" 는 OpenAI API, "ollama" 는 이 PC에서 돌리는 소형 모델이다.
# 호출할 때마다 비용이 드는 API와, 비용 없이 사진을 밖으로 내보내지 않는 소형 모델을
# 같은 입력과 같은 값 목록으로 비교할 수 있게 둘 다 둔다.
LLM_BACKEND = os.getenv("FITMATE_LLM_BACKEND", "openai")
LLM_BACKENDS = {
    "openai": {"model": os.getenv("FITMATE_LLM_MODEL", "gpt-5.6")},
    # Ollama는 OpenAI와 같은 형식의 API를 제공해서 접속 주소만 바꾸면 같은 클라이언트로 호출된다
    "ollama": {"model": os.getenv("FITMATE_OLLAMA_MODEL", "gemma4:e4b"),
               "base_url": os.getenv("FITMATE_OLLAMA_URL", "http://localhost:11434/v1/")},
}
LLM_IMAGE_SIZE = 768     # 전송 전 긴 변을 이 크기로 줄인다
# 종류(상의/하의/외투)를 정하는 쪽. 속성을 추출하는 LLM과 따로 고를 수 있어서, 속성 추출은 그대로 두고
# 종류를 누가 정하느냐만 바꿔 가며 비교할 수 있다. 값은 종류를 물어볼 LLM이고 None 은 분류 모델이다
CATEGORY_SOURCES = {"resnet": None, "gemma": "ollama", "gpt": "openai"}

# LLM에 요청할 속성. 이름은 팀 DB(clothes.attributes)의 키와 같다.
# 값 목록(choices)이 있는 속성은 그 안에서만 고르게 한다. 같은 뜻이 '회색', '그레이'처럼
# 다른 말로 나오면 정답과 비교해 채점할 수도, DB에서 같은 속성끼리 묶어 찾을 수도 없기 때문이다.
# 목록에 맞는 값이 없는 옷은 "기타"로 받는다.
# 핏(apparent_fit)은 묻지 않는다. 손에 들고 찍은 사진으로는 입었을 때의 품을 판단할 근거가 없다.
CLOTHING_TYPES = {
    "top": ["티셔츠", "셔츠", "폴로셔츠", "맨투맨", "후드티", "니트", "기타"],
    "bottom": ["청바지", "슬랙스", "면바지", "조거팬츠", "카고팬츠", "반바지", "치마", "기타"],
    # 다른 옷 위에 걸쳐 입는 후드집업, 가디건, 조끼는 외투로 본다
    "outer": ["재킷", "청재킷", "코트", "트렌치코트", "패딩", "점퍼", "후드집업", "가디건", "조끼", "기타"],
}
ATTRIBUTES = {
    "clothing_type": {
        "desc": "세부 종류",
        "choices": CLOTHING_TYPES,   # 종류(상의/하의/외투)에 맞는 목록만 보여 준다
    },
    "colors": {
        "desc": "넓은 면적 순으로 최대 2개. 청바지는 연청·중청이면 파랑, 진청이면 남색",
        "choices": ["검정", "흰색", "회색", "베이지", "갈색", "남색", "파랑", "하늘색", "카키",
                    "초록", "빨강", "분홍", "노랑", "보라", "기타"],
        "max_items": 2,
    },
    "pattern": {
        "desc": ("색이나 그림으로 생긴 무늬. 작은 로고나 자수 하나만 있으면 무지, 그림이나 글자가 "
                 "넓게 들어가 있으면 프린트. 니트의 짜임은 무늬로 보지 않고 무지로 답한다"),
        "choices": ["무지", "줄무늬", "체크", "도트", "프린트", "기타"],
    },
    "sleeve_length": {
        "desc": "소매 길이. 하의는 '해당 없음'",
        "choices": ["민소매", "반소매", "긴소매", "해당 없음"],
    },
    "garment_length": {
        # 배경과 사람을 지운 사진을 보내므로 몸의 위치가 아니라 옷 자체의 모양으로 판단하게 한다
        "desc": ("옷 자체의 모양으로 본 길이. 상의·외투: 크롭 기장이면 짧음, 일반 기장이면 보통, "
                 "롱코트처럼 길면 긺. 하의: 반바지면 짧음, 7~9부면 보통, 긴바지면 긺"),
        "choices": ["짧음", "보통", "긺"],
    },
    "description": {
        "desc": "검색에 쓸 수 있게 눈에 보이는 특징을 한두 문장으로 요약",
    },
}
