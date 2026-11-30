"""전처리된 의류 이미지를 LLM에 보내 속성을 추출한다.

파이프라인과 독립된 모듈이라 호출하는 쪽에서 필요할 때만 가져다 쓰면 된다.
OpenAI API를 쓰려면 OPENAI_API_KEY 환경변수가, 소형 모델을 쓰려면 Ollama가 실행 중이어야 한다.
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY 가 있으면 호출 기록을 Langfuse에 남긴다.

    results = Pipeline().run_garment(["front.jpg", "back.jpg"])
    attrs = extract_attributes(results)                      # config.LLM_BACKEND 에 정한 쪽
    attrs = extract_attributes(results, backend="ollama")    # 이 PC의 소형 모델
"""

import base64
import io
import json
import os

from . import config
from .pipeline import merge_category

INSTRUCTIONS = (
    "의류 사진을 보고 속성을 정리한다. 입력은 같은 옷 한 벌을 여러 방향에서 찍은 사진이다. "
    "옷을 잡고 있는 손이나 남아 있는 배경은 무시한다. "
    "값 목록이 주어진 항목은 그 안에서 고르고, 맞는 값이 없으면 '기타'를 고른다. "
    "소재나 브랜드처럼 사진으로 확인할 수 없는 것은 추측해서 쓰지 않는다."
)


def _to_data_url(image, max_side=config.LLM_IMAGE_SIZE):
    """긴 변을 max_side로 줄여 JPEG data URL로 만든다. 이미지가 클수록 토큰 비용이 늘어난다."""
    img = image.copy()
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def build_content(results, category=None):
    """Responses API의 user content를 만든다. 사진마다 어느 방향인지 알려 주는 문장을 앞에 붙인다."""
    content = []
    if category:
        content.append({"type": "input_text",
                        "text": f"종류: {config.KOREAN.get(category, category)}"})
    for i, r in enumerate(results, start=1):
        label = config.KOREAN[r.view] if r.view else f"사진 {i}"
        content.append({"type": "input_text", "text": f"[{label}]"})
        content.append({"type": "input_image", "image_url": _to_data_url(r.image), "detail": "auto"})
    return content


def _choices(spec, category):
    """속성의 값 목록을 돌려준다. 종류별로 목록이 다른 속성은 해당 종류의 것만 쓴다."""
    choices = spec.get("choices")
    if not isinstance(choices, dict):
        return choices
    if category in choices:
        return choices[category]
    # 종류를 모를 때는 전체에서 고르게 한다. 겹치는 값을 빼고 "기타"는 맨 뒤에 한 번만 둔다
    merged = dict.fromkeys(v for values in choices.values() for v in values if v != "기타")
    return [*merged, "기타"]


def _schema(attributes, category=None):
    """응답 형식. 값 목록이 있는 속성은 enum 으로 걸어 목록 밖의 답이 나올 수 없게 한다."""
    props = {}
    for name, spec in attributes.items():
        prop = {"type": "string"}
        choices = _choices(spec, category)
        if choices:
            prop["enum"] = choices
        if "max_items" in spec:
            prop = {"type": "array", "items": prop}
        props[name] = {**prop, "description": spec["desc"]}
    return {
        "type": "object",
        "properties": props,
        "required": list(attributes),
        "additionalProperties": False,
    }


def tracing_enabled():
    """Langfuse 키가 있는지 본다. 키는 환경변수나 vision_model1/.env 에서 읽는다."""
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env", override=False)
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def flush():
    """아직 보내지 않은 호출 기록을 마저 보낸다. 프로그램을 끝내기 전에 부른다."""
    if tracing_enabled():
        from langfuse import get_client

        get_client().flush()


def make_client(backend=config.LLM_BACKEND):
    if tracing_enabled():
        # 쓰는 법은 원래 클라이언트와 같고, 호출할 때마다 입력·응답·소요 시간·토큰 수를 Langfuse로 보낸다.
        # 원본 사진과 전처리한 사진, API와 소형 모델을 비교할 때 호출별 기록을 나란히 볼 수 있다.
        from langfuse.openai import OpenAI
    else:
        from openai import OpenAI

    spec = config.LLM_BACKENDS[backend]
    if "base_url" in spec:
        # 로컬 서버는 키를 확인하지 않지만 클라이언트가 빈 값을 받지 않아 아무 값이나 넣는다
        return OpenAI(base_url=spec["base_url"], api_key="local")
    return OpenAI()


def _ask_responses(client, model, content, schema, **extra):
    response = client.responses.create(
        model=model,
        instructions=INSTRUCTIONS,
        input=[{"role": "user", "content": content}],
        text={"format": {"type": "json_schema", "name": "garment_attributes",
                         "schema": schema, "strict": True}},
        **extra,
    )
    return response.output_text


def _ask_chat(client, model, content, schema, **extra):
    """Chat Completions 형식으로 묻는다. Ollama는 응답 형식 제한을 이 형식으로 받는다."""
    parts = [{"type": "text", "text": c["text"]} if c["type"] == "input_text"
             else {"type": "image_url", "image_url": {"url": c["image_url"]}}
             for c in content]
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": INSTRUCTIONS},
                  {"role": "user", "content": parts}],
        response_format={"type": "json_schema",
                         "json_schema": {"name": "garment_attributes", "schema": schema, "strict": True}},
        temperature=0,
        **extra,
    )
    return response.choices[0].message.content


def extract_attributes(results, backend=config.LLM_BACKEND, attributes=config.ATTRIBUTES,
                       client=None, model=None):
    """옷 한 벌의 처리 결과 묶음을 한 번의 요청으로 보내고 속성을 dict로 받는다.

    방향별로 따로 물으면 답이 엇갈릴 수 있고, 뒷면에만 있는 무늬처럼 여러 장을 같이 봐야
    알 수 있는 정보도 있어서 한 요청에 묶는다. 어느 쪽 LLM을 쓰든 입력과 값 목록은 같다.
    """
    # 기록에 붙일 이름과 정보. Langfuse 클라이언트만 받는 인자라 기록을 켰을 때만 넘긴다
    extra = {}
    if client is None and tracing_enabled():
        extra = {"name": "garment_attributes", "metadata": {"backend": backend}}

    client = client or make_client(backend)
    model = model or config.LLM_BACKENDS[backend]["model"]
    category = merge_category(results)
    ask = _ask_chat if backend == "ollama" else _ask_responses
    answer = json.loads(ask(client, model, build_content(results, category),
                            _schema(attributes, category), **extra))
    for name, spec in attributes.items():
        # 개수 제한은 응답 형식으로 강제하지 않고 받은 뒤에 자른다
        if "max_items" in spec:
            answer[name] = answer[name][:spec["max_items"]]
    return {"category": category, **answer}
