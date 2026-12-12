"""추천 그래프의 입력과 노드별 결과를 정의한다."""

from uuid import UUID

from typing_extensions import Required, TypedDict

from .outfit_plan import OutfitPlan
from .schemas import ClothingItem, Outfit, RecommendationClarification, RecommendationResponse
from .weather import WeatherInfo


class SelectedClothing(TypedDict, total=False):
    """사용자가 고른 의류의 기본 정보와 LLM에 전달할 설명."""

    item: Required[ClothingItem]
    description: str | None


class ClothingCandidate(TypedDict):
    """의류 검색 결과 한 건. 유사도가 높을수록 코디 조건에 가깝다."""

    item: ClothingItem
    similarity: float


class RecommendationState(TypedDict, total=False):
    """한 추천 요청의 상태. 각 노드는 자신이 생성한 필드만 반환한다."""

    user_id: Required[UUID]
    query: Required[str]
    location: str | None
    selected_clothing_ids: list[UUID]  # 기준으로 고른 옷 (최대 2벌, 영역마다 한 벌)
    previous_attempts: list[dict]  # 같은 조건으로 이미 받아 본 추천 (PreviousAttempt 형식)
    excluded_clothing_ids: list[UUID]  # 후보 검색에서 뺄 옷
    # 다시 받기에서 보관한 요청 검토·날씨·의도 분석 결과를 다시 쓰는지. True면 그 노드들을 건너뛴다.
    reused_context: bool
    is_outfit_request: bool
    day_offset: int | None  # 요청이 말하는 날 (오늘=0). review_intent가 채운다.
    time_of_day: str | None  # 아침·낮·저녁·밤

    selected_clothing: list[SelectedClothing]
    weather: WeatherInfo
    intent: str
    outfit_plan: OutfitPlan
    search_queries: dict[str, str]

    candidates: list[ClothingCandidate]  # 보유 의류에서 검색한 상위 후보
    outfits: list[Outfit]
    response: RecommendationResponse | RecommendationClarification
