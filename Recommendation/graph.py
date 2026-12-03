from collections.abc import Callable, Mapping
from typing import Literal

from langgraph.graph import END, START, StateGraph

from app_tracing import graph_config, langfuse, propagate_attributes

from .errors import RecommendationUnavailable

"""코디 추천의 분기와 실행 순서를 정의한다.

state.py와 nodes.py가 구현되면 build_graph에 상태 타입과 노드를 전달한다.
각 노드는 상태를 받고 갱신할 필드의 딕셔너리를 반환한다.
"""
"""
# ┌──────────────────────────────────┐
# │ START · 코디 추천 요청           │
# └────────────────┬─────────────────┘
#                  ▼
# review_intent · 코디 추천 의도 검토
#   아니오 → request_reentry · 재입력 안내 → END
#   예 → 아래 기존 추천 흐름
#                  ▼
# ┌──────────────────────────────────┐
# │ 선택한 옷 ID가 있는가?           │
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
# │ 현재 날씨 조회 · 지역 생략 시 서울 │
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
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ retrieve_candidates              │
# │ ChromaDB에서 보유 의류 검색       │
# │ 종류별 후보 확보 · 전체 최대 10개 │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ rank_by_preferences              │
# │ Supabase 선호도순 ·동점은 유사도순│
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ select_outfits                   │
# │ 상위 3개 + 평균 유사도 0.85 이상  │
# │ 최대 3개 추가 · 선택한 옷은 고정  │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ save_recommendation              │
# │ 사진 URL 생성 및 추천 이력 저장   │
# └────────────────┬─────────────────┘
#                  ▼
# ┌──────────────────────────────────┐
# │ END · 추천 ID와 코디 목록 반환   │
# └──────────────────────────────────┘
"""
_STEPS = (
    "fetch_weather",
    "analyze_intent",
    "generate_outfit_plan",
    "retrieve_candidates",
    # "rank_by_preferences",  # Disabled until preference ranking is implemented.
    "select_outfits",
    "save_recommendation",
)


def _route_request(
    state: Mapping[str, object],
) -> Literal["selected_clothing", "text_only", "reenter"]:
    if state.get("is_outfit_request") is not True:
        return "reenter"
    if state.get("selected_clothing_id") is not None:
        return "selected_clothing"
    return "text_only"


def build_graph(
    state_schema: type,
    nodes: Mapping[str, Callable],
):
    """추천 실행에 사용할 컴파일된 LangGraph를 반환한다.

    입력 상태에는 query, user_id, location과 선택적인 selected_clothing_id가 있다.
    review_intent가 먼저 코디 추천 의도를 검토한다. 무관하거나 불명확한 요청은
    request_reentry에서 재입력 안내를 반환하고 종료한다. 새 입력은 새 실행으로 받는다.
    load_selected_clothing은 사용자 소유의 옷 한 벌을 조회해 selected_clothing에
    기록한다. 사용자 소유의 옷을 찾지 못하면 오류를 발생시킨다.
    analyze_intent와 generate_outfit_plan은 query, weather 및 selected_clothing이
    있으면 해당 옷의 속성도 LLM 입력에 포함한다. 선택한 옷은 코디 조합에 고정한다.

    retrieve_candidates는 사용자 보유 의류에서 필요한 종류별 최고 후보를 먼저
    확보하고 유사도 순으로 최대 10개 후보를 채운다.
    선호도 정렬은 비활성화되어 검색 후보를 유사도 기준으로 조합합니다.
    select_outfits는 상위 3개와 유사도가 매우 높은 후보를 최대 3개 더 선택한다.
    save_recommendation은 표시용 결과를 만들고 반환 전에 추천 이력을 저장한다.
    """
    graph = StateGraph(state_schema)
    graph.add_node("review_intent", nodes["review_intent"])
    graph.add_node("request_reentry", nodes["request_reentry"])
    graph.add_edge(START, "review_intent")
    graph.add_node("load_selected_clothing", nodes["load_selected_clothing"])
    for step in _STEPS:
        graph.add_node(step, nodes[step])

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
    graph.add_edge("load_selected_clothing", _STEPS[0])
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

    nodes = recommendation_nodes
    if on_progress is not None:
        # Emit at the real node boundaries; no timer-based simulated progress.
        boundaries = {
            "review_intent": ("review", True, True),
            "fetch_weather": ("weather", True, True),
            "analyze_intent": ("plan", True, False),
            "generate_outfit_plan": ("plan", False, True),
            "retrieve_candidates": ("combine", True, False),
            "select_outfits": ("combine", False, False),
            "save_recommendation": ("combine", False, True),
            "load_selected_clothing": ("review", False, False),
        }

        def wrap_node(name, node):
            def run(state):
                stage, starts, finishes = boundaries[name]
                if starts:
                    on_progress({"type": "progress", "stage": stage, "status": "running"})
                try:
                    result = node(state)
                except Exception:
                    on_progress({"type": "progress", "stage": stage, "status": "error"})
                    raise
                if finishes:
                    on_progress({"type": "progress", "stage": stage, "status": "completed"})
                return result

            return run

        nodes = {
            name: wrap_node(name, node) if name in boundaries else node
            for name, node in nodes.items()
        }
    graph = build_graph(RecommendationState, nodes)
    with propagate_attributes(user_id=str(user.id), tags=["recommendation"]):
        with langfuse.start_as_current_observation(
            name="recommend-outfits",
            as_type="chain",
            input=payload.model_dump(),
        ) as span:
            result = graph.invoke(
                {
                    "user_id": user.id,
                    **payload.model_dump(),
                },
                config=graph_config(),
            )
            span.update(output=result["response"].model_dump(mode="json"))
            return result["response"]
