"""전처리된 의류 이미지를 LLM에 보내 속성을 추출한다.

파이프라인과 독립된 모듈이라 호출하는 쪽에서 필요할 때만 가져다 쓰면 된다.
OpenAI API를 쓰려면 OPENAI_API_KEY 환경변수가, 소형 모델을 쓰려면 Ollama가 실행 중이어야 한다.
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY 가 있으면 호출 기록을 Langfuse에 남긴다.

    results = Pipeline().run_garment(["front.jpg", "back.jpg"])
    attrs = extract_attributes(results)                      # config.LLM_BACKEND 에 정한 쪽
    attrs = extract_attributes(results, backend="ollama")    # 이 PC의 소형 모델
    attrs = extract_attributes(results, category="outer")    # 종류를 정해 주고 나머지만 묻기
    attrs = analyze_garment(results, category_by="gemma")    # 종류는 소형 모델, 속성은 OpenAI API
    attrs = analyze_garment(results, on_views=session.apply_views)   # 앞뒤가 맞게 찍혔는지도 확인
    attrs = analyze_garment(results, calls=log)              # 호출별 소요 시간과 토큰 수를 log 에 받기
"""

import base64
import io
import json
import os
import time
import urllib.request

from . import config

INSTRUCTIONS = (
    "의류 사진을 보고 속성을 정리한다. 입력은 같은 옷 한 벌을 여러 방향에서 찍은 사진이다. "
    "옷을 잡고 있는 손이나 남아 있는 배경은 무시한다. "
    "값 목록이 주어진 항목은 그 안에서 고르고, 맞는 값이 없으면 '기타'를 고른다. "
    "소재나 브랜드처럼 사진으로 확인할 수 없는 것은 추측해서 쓰지 않는다."
)
# 종류를 묻는 항목의 설명. 세부 종류 표에서 만들어 두 기준이 어긋나지 않게 한다 (조끼는 외투)
CATEGORY_DESC = "옷의 종류. " + " / ".join(
    f"{config.KOREAN[c]}: {', '.join(t for t in types if t != '기타')}"
    for c, types in config.CLOTHING_TYPES.items())
CATEGORY_KEYS = {config.KOREAN[c]: c for c in config.CATEGORIES}   # LLM에는 한글 이름으로 묻는다
# 사진에 실제로 보이는 면. 무지 티셔츠처럼 앞뒤가 같은 옷이 있어서 모른다고 답할 수 있게 한다
VIEW_KEYS = {**{config.KOREAN[v]: v for v in config.VIEWS}, "모름": None}
VIEW_DESC = ("사진 {n}에 보이는 면. 여밈·단추·지퍼·앞주머니·가슴 로고가 보이면 앞면, 등 쪽이면 뒷면. "
             "구분할 단서가 없으면 모름")


def _to_data_url(image, max_side=config.LLM_IMAGE_SIZE):
    """긴 변을 max_side로 줄여 JPEG data URL로 만든다. 이미지가 클수록 토큰 비용이 늘어난다."""
    img = image.copy()
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def build_content(results, category=None, numbered=False):
    """Responses API의 user content를 만든다. 사진마다 어느 방향인지 알려 주는 문장을 앞에 붙인다.

    numbered 면 방향 대신 번호를 붙인다. 어느 면인지를 LLM에게 물을 때는 답을 미리 알려 주지 않는다.
    """
    content = []
    if category:
        content.append({"type": "input_text",
                        "text": f"종류: {config.KOREAN.get(category, category)}"})
    for i, r in enumerate(results, start=1):
        label = config.KOREAN[r.view] if r.view and not numbered else f"사진 {i}"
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


def _schema(attributes, category=None, views=0):
    """응답 형식. 값 목록이 있는 속성은 enum 으로 걸어 목록 밖의 답이 나올 수 없게 한다.

    views 가 사진 수면 사진마다 어느 면인지 묻는 항목을, 종류가 정해져 있지 않으면 종류를 묻는
    항목을 속성보다 앞에 둔다.
    """
    props = {f"view_{n}": {"type": "string", "enum": list(VIEW_KEYS), "description": VIEW_DESC.format(n=n)}
             for n in range(1, views + 1)}
    if category is None:
        props["category"] = {"type": "string", "enum": list(CATEGORY_KEYS), "description": CATEGORY_DESC}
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
        "required": list(props),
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
    return response.output_text, getattr(response, "usage", None)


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
    return response.choices[0].message.content, getattr(response, "usage", None)


def _tokens(usage):
    """응답에 실린 (입력, 출력) 토큰 수. 두 API가 같은 값을 다른 이름으로 준다."""
    def read(*names):
        return next((getattr(usage, n) for n in names if getattr(usage, n, None) is not None), None)

    return read("input_tokens", "prompt_tokens"), read("output_tokens", "completion_tokens")


def _request(results, backend, schema, name, client=None, model=None, category=None, calls=None):
    """사진과 응답 형식을 보내고 답을 dict로 받는다. 사진별 방향을 물었으면 "views" 에 모아 준다.

    calls 에 리스트를 주면 이 호출의 소요 시간과 토큰 수를 덧붙인다.
    """
    # 기록에 붙일 이름과 정보. Langfuse 클라이언트만 받는 인자라 기록을 켰을 때만 넘긴다
    extra = {}
    if client is None and tracing_enabled():
        extra = {"name": name, "metadata": {"backend": backend}}

    client = client or make_client(backend)
    model = model or config.LLM_BACKENDS[backend]["model"]
    ask = _ask_chat if backend == "ollama" else _ask_responses
    asked = "view_1" in schema["properties"]
    started = time.perf_counter()
    text, usage = ask(client, model, build_content(results, category, numbered=asked), schema, **extra)
    if calls is not None:
        tokens_in, tokens_out = _tokens(usage)
        calls.append({"name": name, "backend": backend, "model": model,
                      "seconds": time.perf_counter() - started,
                      "input_tokens": tokens_in, "output_tokens": tokens_out})
    answer = json.loads(text)
    if "base_url" in config.LLM_BACKENDS[backend]:
        try:
            keep_loaded(backend)   # 방금 요청으로 유지 시간이 기본값(5분)으로 돌아갔다
        except OSError:
            pass
    if asked:
        answer["views"] = [VIEW_KEYS[answer.pop(f"view_{n}")] for n in range(1, len(results) + 1)]
    return answer


def keep_loaded(backend="ollama"):
    """소형 모델을 메모리에 올리고, 쓰지 않는 동안에도 내려가지 않게 한다.

    Ollama는 마지막 요청 뒤 5분이 지나면 모델을 내리고, 다시 올리는 데 십여 초가 걸린다.
    OpenAI 형식의 요청에는 유지 시간을 실을 수 없어서 Ollama 자체 API로 따로 알린다.
    """
    spec = config.LLM_BACKENDS[backend]
    url = spec["base_url"].split("/v1")[0] + "/api/generate"
    body = json.dumps({"model": spec["model"], "keep_alive": -1}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=120).read()


def warm_up(backend=config.LLM_BACKEND, category_by=None):
    """이 구성에서 쓰는 소형 모델을 미리 올려 둔다. 첫 등록에서 모델을 올리느라 멈추지 않게 시작할 때 부른다."""
    used = {backend, config.CATEGORY_SOURCES[category_source(backend, category_by)]}
    for name in used:
        if name and "base_url" in config.LLM_BACKENDS[name]:
            keep_loaded(name)


def _owner(clothing_type):
    """세부 종류가 속한 종류. '기타'처럼 여러 종류에 있는 값이면 None."""
    owners = [c for c, types in config.CLOTHING_TYPES.items() if clothing_type in types]
    return owners[0] if len(owners) == 1 else None


def _misfit(answer, attributes, category):
    """종류를 모르는 채 고른 값 가운데 그 종류의 목록에 없는 것이 있는지 본다."""
    return any(
        isinstance(spec.get("choices"), dict) and answer.get(name) not in _choices(spec, category)
        for name, spec in attributes.items()
    )


def extract_attributes(results, backend=config.LLM_BACKEND, attributes=config.ATTRIBUTES,
                       client=None, model=None, category=None, ask_views=False, calls=None):
    """옷 한 벌의 처리 결과 묶음을 한 번의 요청으로 보내고 속성을 dict로 받는다.

    방향별로 따로 물으면 답이 엇갈릴 수 있고, 뒷면에만 있는 무늬처럼 여러 장을 같이 봐야
    알 수 있는 정보도 있어서 한 요청에 묶는다. 어느 쪽 LLM을 쓰든 입력과 값 목록은 같다.

    종류(상의/하의/외투)도 LLM이 정한다. 분류 모델의 결과를 먼저 알려 주면 그 답이 틀렸을 때
    세부 종류까지 틀린 목록에서 고르게 되므로 알려 주지 않는다. category 를 주면 그 종류로
    고정하고 세부 종류도 그 종류의 목록에서만 고르게 한다.
    ask_views 면 사진마다 실제로 어느 면인지도 물어 "views" 에 담는다 (사진 순서대로, 모르면 None).
    """
    views = len(results) if ask_views else 0
    answer = _request(results, backend, _schema(attributes, category, views), "garment_attributes",
                      client, model, category, calls)
    if category is None:
        # 세부 종류는 한 종류에만 속하므로 둘이 어긋나면 세부 종류 쪽을 따른다 (후드집업이면 외투)
        said = CATEGORY_KEYS[answer.pop("category")]
        category = _owner(answer.get("clothing_type")) or said
        if _misfit(answer, attributes, category):
            # 길이처럼 종류마다 목록이 다른 속성은 합친 목록에서 골랐다. 정해진 종류의 목록에 없는
            # 값이 나왔으면(하의인데 "보통") 종류를 알려 주고 속성만 다시 묻는다
            views = answer.get("views")
            answer = extract_attributes(results, backend, attributes, client, model, category,
                                        calls=calls)
            del answer["category"]
            if views is not None:
                answer["views"] = views
    for name, spec in attributes.items():
        # 개수 제한은 응답 형식으로 강제하지 않고 받은 뒤에 자른다
        if "max_items" in spec:
            answer[name] = answer[name][:spec["max_items"]]
    return {"category": category, **answer}


def classify_category(results, backend=config.LLM_BACKEND, client=None, model=None, ask_views=False,
                      calls=None):
    """종류(상의/하의/외투)만 묻는다. 속성을 추출하는 LLM과 다른 쪽에 종류를 맡길 때 쓴다.

    (종류, 사진별 방향)을 돌려준다. ask_views 가 아니면 방향은 None 이다.
    """
    schema = _schema({}, views=len(results) if ask_views else 0)
    answer = _request(results, backend, schema, "garment_category", client, model, calls=calls)
    return CATEGORY_KEYS[answer["category"]], answer.get("views")


def category_source(backend=config.LLM_BACKEND, category_by=None):
    """종류를 정하는 쪽의 이름. 따로 고르지 않으면 속성을 추출하는 LLM이 함께 정한다."""
    return category_by or next(k for k, v in config.CATEGORY_SOURCES.items() if v == backend)


def analyze_garment(results, backend=config.LLM_BACKEND, category_by=None, on_views=None, calls=None):
    """종류를 정한 뒤 속성을 추출한다. category_by 는 config.CATEGORY_SOURCES 의 이름이다.

    종류를 정하는 쪽이 속성을 추출하는 LLM과 같으면 한 번의 요청으로 함께 묻고,
    다르면 종류를 먼저 정해 그 종류로 고정한 채 속성을 묻는다.

    on_views 를 주면 사진이 실제로 어느 면인지도 묻고, 답을 넘겨 on_views 를 부른다
    (RegistrationSession.apply_views). "retake" 가 돌아오면 다시 찍어야 하는 사진이므로
    속성을 추출하지 않고 None 을 돌려준다. 방향은 가장 먼저 부르는 LLM에게 묻는다. 종류를
    소형 모델이 정하는 구성에서는 잘못 찍힌 사진이 유료 API까지 가지 않는다.

    calls 에 리스트를 주면 LLM을 부를 때마다 {name, backend, model, seconds, input_tokens,
    output_tokens} 를 덧붙인다. 구성별 시간과 토큰 수를 비교할 때 쓴다 (compare.py).
    """
    asked = config.CATEGORY_SOURCES[category_source(backend, category_by)]
    category = None
    if asked is None:
        from .pipeline import merge_category

        category = merge_category(results)
        if category is None:
            raise ValueError("분류 모델의 결과가 없어 종류를 정할 수 없습니다. weights/category.pt 가 필요합니다.")
    elif asked != backend:
        category, views = classify_category(results, asked, ask_views=on_views is not None, calls=calls)
        if views and on_views(views) == "retake":
            return None
        on_views = None   # 방향은 확인했다. 속성을 물을 때는 바로잡힌 방향을 알려 준다

    attrs = extract_attributes(results, backend, category=category, ask_views=on_views is not None,
                               calls=calls)
    if on_views and on_views(attrs.pop("views")) == "retake":
        return None
    return attrs
