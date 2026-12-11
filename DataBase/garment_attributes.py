"""옷 속성 규격. 특징 추출과 추천이 같은 값 목록으로 응답하게 한다.

vision_model1/vision/config.py의 CLOTHING_TYPES, ATTRIBUTES와 같은 값이어야 한다.
운영 이미지에는 vision_model1이 들어가지 않으므로 여기에 두고,
tests/test_garment_attributes.py가 두 규격이 같은지 확인한다.
"""

CATEGORY_NAMES = {"top": "상의", "bottom": "하의", "outer": "외투"}

CLOTHING_TYPES = {
    "top": ["티셔츠", "셔츠", "폴로셔츠", "맨투맨", "후드티", "니트", "기타"],
    "bottom": ["청바지", "슬랙스", "면바지", "조거팬츠", "카고팬츠", "반바지", "치마", "기타"],
    # 다른 옷 위에 걸쳐 입는 후드집업, 가디건, 조끼는 외투로 본다
    "outer": [
        "재킷",
        "청재킷",
        "코트",
        "트렌치코트",
        "패딩",
        "점퍼",
        "후드집업",
        "가디건",
        "조끼",
        "기타",
    ],
}

ATTRIBUTES = {
    "clothing_type": {
        "desc": "세부 종류",
        "choices": CLOTHING_TYPES,  # 종류(상의/하의/외투)에 맞는 목록만 보여 준다
    },
    "colors": {
        "desc": "넓은 면적 순으로 최대 3개. 청바지는 연청·중청이면 파랑, 진청이면 남색",
        "choices": [
            "검정",
            "흰색",
            "회색",
            "베이지",
            "갈색",
            "남색",
            "파랑",
            "하늘색",
            "카키",
            "초록",
            "빨강",
            "분홍",
            "노랑",
            "보라",
            "기타",
        ],
        "max_items": 3,
    },
    "pattern": {
        "desc": (
            "색이나 그림으로 생긴 무늬. 작은 로고나 자수 하나만 있으면 무지, 그림이나 글자가 "
            "넓게 들어가 있으면 프린트. 니트의 짜임은 무늬로 보지 않고 무지로 답한다"
        ),
        "choices": ["무지", "줄무늬", "체크", "도트", "프린트", "기타"],
    },
    "sleeve_length": {
        "desc": "소매 길이. 하의는 '해당 없음'",
        "choices": ["민소매", "반소매", "긴소매", "해당 없음"],
    },
    "garment_length": {
        # 배경과 사람을 지운 사진을 보내므로 몸의 위치가 아니라 옷 자체의 모양으로 판단하게 한다
        "desc": (
            "옷 자체의 모양으로 본 길이. 상의·외투: 크롭 기장이면 짧음, 일반 기장이면 보통, "
            "롱코트처럼 길면 긺. 하의: 반바지면 짧음, 7~9부면 보통, 긴바지면 긺"
        ),
        "choices": ["짧음", "보통", "긺"],
    },
    "description": {
        "desc": "검색에 쓸 수 있게 눈에 보이는 특징을 한두 문장으로 요약",
    },
}


def choices(name: str, category: str | None = None) -> list[str]:
    """항목의 값 목록. clothing_type은 category의 목록을 돌려준다."""
    values = ATTRIBUTES[name]["choices"]
    return values[category] if isinstance(values, dict) else values


def attribute_rules() -> str:
    """프롬프트에 넣을 항목별 기준과 값 목록."""
    lines = []
    for name, spec in ATTRIBUTES.items():
        lines.append(f"- {name}: {spec['desc']}")
        values = spec.get("choices")
        if isinstance(values, dict):
            lines.append("  주어진 카테고리의 목록에서 고른다.")
            lines += [
                f"  {CATEGORY_NAMES[key]}: {', '.join(items)}" for key, items in values.items()
            ]
        elif values:
            lines.append(f"  값: {', '.join(values)}")
    return "\n".join(lines)


# 값 목록을 쓰는 모든 프롬프트(옷 분석, 코디 조건 생성)에 함께 넣는 규칙.
CHOICE_RULES = """- 값 목록이 있는 항목은 반드시 목록 안에서 고르고, 맞는 값이 없으면 '기타'를 고르세요.
- 어느 항목이든 '기타'를 골랐다면 description을 '기타'가 없을 때보다 조금 더 자세하게 쓰세요.
  '기타'로 대신한 실제 특징(예: 종류 이름, 색 이름, 무늬 모양)을 description에 구체적으로 적고,
  이때는 세 문장까지 써도 됩니다."""


# 검색 문장에 넣을 속성과 순서. 옷 색인(insertion_chroma)과 코디 검색이 같은 형식을 쓴다.
SEARCH_FIELDS = ("clothing_type", "colors", "pattern", "sleeve_length", "garment_length")
# 검색에 도움이 되지 않는 값. 실제 특징은 description에 담긴다.
UNINFORMATIVE = frozenset({"기타", "해당 없음"})


def search_text(attributes: dict, description: str | None) -> str:
    """Chroma에 저장하고 검색할 때 쓰는 문장.

    예: '셔츠. 흰색, 하늘색. 무지. 긴소매. 보통. 단정한 옥스퍼드 셔츠'
    """
    parts = []
    for name in SEARCH_FIELDS:
        value = attributes.get(name)
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value if v and v not in UNINFORMATIVE)
        if value and value not in UNINFORMATIVE:
            parts.append(str(value))
    if description and description.strip():
        parts.append(description.strip())
    return ". ".join(parts)
