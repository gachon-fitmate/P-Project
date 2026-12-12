"""코디 추천의 분기와 실행 순서를 정의하고 실행한다.

build_graph()는 state.py의 상태 타입과 nodes.py의 노드로 LangGraph를 만든다.
각 노드는 상태를 받고 갱신할 필드의 딕셔너리를 반환한다.
recommend()는 노드마다 진행 상황을 보내며 그래프를 실행하고, 실패하면 오류를 분류한다.

# ┌──────────────────────────────────┐
# │ START · 코디 추천 요청           │
# └────────────────┬─────────────────┘
#                  ▼
# 다시 받기이고 보관한 앞 결과(context_cache, 30분)가 있으면
#   review_intent · fetch_weather · analyze_intent를 건너뛰고
#   (고른 옷이 있으면 load_selected_clothing을 거쳐) generate_outfit_plan으로 간다.
#                  ▼
# review_intent · 코디 추천 의도 검토, 날짜·시간대 추출
#   아니오 → request_reentry · 재입력 안내 → END
#   예 → 아래 추천 흐름
#                  ▼
# ┌──────────────────────────────────┐
# │ 선택한 옷(최대 2벌)이 있는가?    │
# └────────┬──────────────────┬──────┘
#          │ 없음             │ 있음
#          │                  ▼
#          │   ┌────────────────────────────────┐
#          │   │ load_selected_clothing         │
#          │   │ 사용자 소유 확인 및 옷 정보 조회 │
#          │   └───────────────┬────────────────┘
#          │                   │
#          └───────┬───────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ fetch_weather                    │
# │ 국내 날씨 · 날짜가 있으면 예보    │
# │ 지역 생략 시 서울                 │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ analyze_intent                   │
# │ LLM으로 요청·날씨·선택 의류 분석  │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ generate_outfit_plan             │
# │ LLM으로 상의·하의·외투 조건 생성  │
# │ 이전 추천과 같으면 한 번 다시     │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ retrieve_candidates              │
# │ ChromaDB에서 보유 의류 검색       │
# │ 영역별 5개 · 뺀 옷 제외 · 최대 10개│
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ select_outfits                   │
# │ 상위 3개 + 평균 유사도 0.85 이상  │
# │ 최대 3개 추가 · 선택한 옷은 고정  │
# │ 이미 보여 준 조합은 제외          │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ save_recommendation              │
# │ 사진 URL 생성 및 응답 구성        │
# │ (DB에 저장하지 않음)              │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ END · 코디 목록·날씨·추천 이유    │
# └──────────────────────────────────┘
"""

from collections.abc import Callable, Mapping
from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from app_tracing import graph_config, langfuse, propagate_attributes

from .errors import RecommendationError, RecommendationUnavailable
from .schemas import RecommendationResponse

_STEPS = (
    "fetch_weather",
    "analyze_intent",
    "generate_outfit_plan",
    "retrieve_candidates",
    "select_outfits",
    "save_recommendation",
)

# 외부 호출이 있는 노드만 재시도한다. select_outfits, request_reentry는 제외한다.
_RETRIED_NODES = frozenset(
    {
        "review_intent",
        "load_selected_clothing",
        "fetch_weather",
        "analyze_intent",
        "generate_outfit_plan",
        "retrieve_candidates",
        "save_recommendation",
    }
)


def _retry_mode(exc: Exception) -> str:
    """classify() 결과로 재시도 방식을 정한다. 분류할 수 없는 예외는 재시도하지 않는다."""
    from .error_mapping import classify

    error = classify(exc)
    if not isinstance(error, RecommendationError):
        return "never"
    if error.retry == "transient" and error.service == "openai":
        # OpenAI SDK가 max_retries로 Retry-After를 따르며 이미 재시도했다.
        return "never"
    return error.retry


# LangGraph는 목록에서 처음 일치하는 정책을 쓴다. 대기 시간에는 0~1초 지터가 더해진다.
RETRY_POLICIES = (
    RetryPolicy(
        initial_interval=0.5,
        backoff_factor=2.0,
        max_interval=4.0,
        max_attempts=3,
        retry_on=lambda exc: _retry_mode(exc) == "transient",
    ),
    RetryPolicy(
        initial_interval=0.5,
        max_attempts=2,
        retry_on=lambda exc: _retry_mode(exc) == "once",
    ),
)


def _retry_limit(exc: Exception) -> int:
    """exc에 적용될 정책의 최대 시도 횟수. 재시도하지 않는 오류는 0."""
    for policy in RETRY_POLICIES:
        if policy.retry_on(exc):
            return policy.max_attempts
    return 0


def _route_start(state: Mapping[str, object]) -> Literal["review", "reuse_selected", "reuse"]:
    """다시 받기에서 앞 결과를 다시 쓰면 요청 검토·날씨·의도 분석을 건너뛴다."""
    if not state.get("reused_context"):
        return "review"
    return "reuse_selected" if state.get("selected_clothing_ids") else "reuse"


def _route_after_selected(state: Mapping[str, object]) -> Literal["weather", "plan"]:
    return "plan" if state.get("reused_context") else "weather"


def _route_request(
    state: Mapping[str, object],
) -> Literal["selected_clothing", "text_only", "reenter"]:
    if state.get("is_outfit_request") is not True:
        return "reenter"
    if state.get("selected_clothing_ids"):
        return "selected_clothing"
    return "text_only"


def build_graph(
    state_schema: type,
    nodes: Mapping[str, Callable],
):
    """추천 실행에 사용할 컴파일된 LangGraph를 반환한다.

    입력 상태에는 user_id, query, location과 선택적인 selected_clothing_ids(기준 옷,
    최대 2벌), previous_attempts(다시 받기 전의 추천), excluded_clothing_ids(뺀 옷)가 있다.
    review_intent가 먼저 코디 추천 의도를 검토하고 요청이 말하는 날짜·시간대를 뽑는다.
    무관하거나 불명확한 요청은 request_reentry에서 재입력 안내를 반환하고 종료한다.
    새 입력은 새 실행으로 받는다.
    fetch_weather는 국내 지역의 현재 날씨나 그 날짜·시간대의 예보를 조회한다.
    load_selected_clothing은 사용자 소유의 선택한 옷들을 조회해 selected_clothing에
    기록한다. 찾지 못한 옷이 있거나 같은 영역의 옷이 두 벌이면 오류를 발생시킨다.
    analyze_intent와 generate_outfit_plan은 query, weather 및 selected_clothing이
    있으면 해당 옷들의 속성도 LLM 입력에 포함한다. 선택한 옷은 각 영역에 고정하고
    그 영역은 검색하지 않는다.

    generate_outfit_plan은 이전 추천과 규격 값까지 같은 조건이 나오면 한 번 더 요청한다.

    retrieve_candidates는 사용자 보유 의류에서 종류별로 5개씩 검색하고(뺀 옷 제외),
    필요한 종류별 최고 후보를 먼저 확보한 뒤 유사도 순으로 최대 10개 후보를 채운다.
    select_outfits는 후보를 유사도 기준으로 조합해 상위 3개와 유사도가 매우 높은
    조합을 최대 3개 더 선택한다. 이전에 보여 준 조합과 완전히 같은 조합은 뺀다.
    save_recommendation은 사진 URL을 붙여 표시용 결과를 만든다. 결과는 저장하지 않는다.

    외부 호출이 있는 노드는 RETRY_POLICIES로 재시도한다. 일시적 오류(날씨, Supabase,
    Chroma)는 최대 3회, LLM 응답 미완료는 최대 2회 실행한다.
    """

    def add(name: str) -> None:
        policy = RETRY_POLICIES if name in _RETRIED_NODES else None
        graph.add_node(name, nodes[name], retry_policy=policy)

    graph = StateGraph(state_schema)
    add("review_intent")
    add("request_reentry")
    add("load_selected_clothing")
    graph.add_conditional_edges(
        START,
        _route_start,
        {
            "review": "review_intent",
            "reuse_selected": "load_selected_clothing",
            "reuse": "generate_outfit_plan",
        },
    )
    for step in _STEPS:
        add(step)

    graph.add_conditional_edges(
        "review_intent",
        _route_request,
        {
            "selected_clothing": "load_selected_clothing",
            "text_only": _STEPS[0],
            "reenter": "request_reentry",
        },
    )
    graph.add_edge("request_reentry", END)
    graph.add_conditional_edges(
        "load_selected_clothing",
        _route_after_selected,
        {"weather": _STEPS[0], "plan": "generate_outfit_plan"},
    )
    for source, target in zip(_STEPS, _STEPS[1:]):
        graph.add_edge(source, target)
    graph.add_edge(_STEPS[-1], END)
    return graph.compile()


def recommend(user, payload, on_progress=None):
    """사용자와 요청을 받아 추천 그래프를 실행한다."""
    try:
        from .nodes import recommendation_nodes
        from .state import RecommendationState
    except ModuleNotFoundError as exc:
        if exc.name not in {f"{__package__}.nodes", f"{__package__}.state"}:
            raise
        raise RecommendationUnavailable(
            "추천 그래프에 상태와 노드가 아직 연결되지 않았습니다."
        ) from None
    from . import context_cache
    from .error_mapping import classify
    from .failure import attach_context

    inputs = payload.model_dump(exclude={"context_id"})
    key = context_cache.context_key(
        user.id, payload.query, payload.location, payload.selected_clothing_ids
    )
    # 다시 받기(previous_attempts가 있음)이고 같은 조건으로 보관한 값이 있을 때만 다시 쓴다.
    reused = context_cache.load(payload.context_id, key) if payload.previous_attempts else None
    if reused is not None:
        inputs.update(reused, reused_context=True)

    # Emit at the real node boundaries; no timer-based simulated progress.
    boundaries = {
        "review_intent": ("review", True, True),
        "fetch_weather": ("weather", True, True),
        "analyze_intent": ("plan", True, False),
        # 의도 분석을 건너뛰면 코디 생성 단계는 여기서 시작한다.
        "generate_outfit_plan": ("plan", reused is not None, True),
        "retrieve_candidates": ("combine", True, False),
        "select_outfits": ("combine", False, False),
        "save_recommendation": ("combine", False, True),
        "load_selected_clothing": ("review", False, False),
    }
    # 요청마다 새로 만들어 최종 실패한 노드 이름을 기록한다.
    failure: dict[str, str] = {}

    def emit(stage: str, status: str, **extra) -> None:
        if on_progress is not None:
            on_progress({"type": "progress", "stage": stage, "status": status, **extra})

    def wrap_node(name, node):
        failures = 0  # 이 요청에서 이 노드가 재시도 대상 오류로 실패한 횟수

        def run(state):
            nonlocal failures
            stage, starts, finishes = boundaries[name]
            if failures:
                # 재시도 중에도 화면에는 진행 중으로 보이고 retry 횟수만 함께 보낸다.
                emit(stage, "running", retry=failures)
            elif starts:
                emit(stage, "running")
            try:
                result = node(state)
            except Exception as exc:
                limit = _retry_limit(exc) if name in _RETRIED_NODES else 0
                if limit:
                    failures += 1
                if failures and failures < limit:
                    raise  # LangGraph RetryPolicy가 이 노드를 다시 실행한다.
                failure["node"] = name
                emit(stage, "error")
                raise
            if finishes:
                emit(stage, "completed")
            return result

        return run

    nodes = {
        name: wrap_node(name, node) if name in boundaries else node
        for name, node in recommendation_nodes.items()
    }
    graph = build_graph(RecommendationState, nodes)
    if reused is not None:
        # 건너뛴 단계는 앞 결과를 쓴다고 화면에 바로 알린다.
        emit("review", "completed", reused=True)
        emit("weather", "completed", reused=True)
    with propagate_attributes(user_id=str(user.id), tags=["recommendation"]):
        with langfuse.start_as_current_observation(
            name="recommend-outfits",
            as_type="chain",
            input=payload.model_dump(),
        ) as span:
            try:
                result = graph.invoke(
                    {"user_id": user.id, **inputs},
                    config=graph_config(),
                )
            except Exception as exc:
                # 외부 라이브러리 예외를 재요청·알림 속성을 가진 추천 오류로 바꾸고
                # 최종 실패한 노드와 Langfuse trace ID를 남긴다(6단계 실패 보고에 사용).
                error = classify(exc)
                node = failure.get("node")
                if isinstance(error, RecommendationError):
                    error.node = node
                attach_context(error, node=node, trace_id=span.trace_id)
                span.update(level="ERROR", status_message=f"{type(error).__name__} at {node}")
                if error is exc:
                    raise
                raise error from exc
            response = result["response"]
            if isinstance(response, RecommendationResponse) and "intent" in result:
                # 다시 받기에서 쓸 앞 단계 결과를 보관한다. 다시 쓴 경우에는 같은 열쇠를 이어 쓴다.
                context_id = (
                    payload.context_id
                    if reused is not None
                    else context_cache.store(
                        key,
                        {
                            "is_outfit_request": True,
                            "day_offset": result.get("day_offset"),
                            "time_of_day": result.get("time_of_day"),
                            "weather": result["weather"],
                            "intent": result["intent"],
                        },
                    )
                )
                response = response.model_copy(update={"context_id": context_id})
            span.update(output=response.model_dump(mode="json"))
            return response
