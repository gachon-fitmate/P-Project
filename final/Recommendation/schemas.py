"""추천 API 입력, LLM 입출력, 최종 응답 모델."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from DataBase.garment_attributes import ATTRIBUTES, choices, search_text

from .weather import WeatherInfo

UserQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]

# "다른 코디 추천받기"로 다시 받을 수 있는 최대 횟수. 요청에는 이전 추천이 이만큼까지 담긴다.
MAX_RETRIES = 3
# 사용자가 보내온 이전 추천의 description 길이 상한 (LLM 입력에 그대로 들어간다).
_PREVIOUS_DESCRIPTION_MAX = 500
# 추천에서 뺄 수 있는 옷의 최대 개수.
MAX_EXCLUDED = 30
# 기준으로 고를 수 있는 옷의 최대 개수. 상의·하의·외투 중 서로 다른 영역에서 한 벌씩.
MAX_SELECTED = 2


class RecommendationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: UserQuery
    location: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    # 사용자가 고른 기준 옷(최대 2벌). 영역이 겹치는지는 옷을 조회한 뒤 확인한다.
    selected_clothing_ids: list[UUID] = Field(default_factory=list, max_length=MAX_SELECTED)
    # 같은 조건으로 이미 받아 본 추천들. 새 추천은 이 중 어느 것과도 완전히 같으면 안 된다.
    previous_attempts: list["PreviousAttempt"] = Field(default_factory=list, max_length=MAX_RETRIES)
    # 사용자가 '이 옷 빼기'로 고른 옷. 후보 검색에서 아예 제외한다.
    excluded_clothing_ids: list[UUID] = Field(default_factory=list, max_length=MAX_EXCLUDED)
    # 앞 추천 응답의 context_id. 다시 받기(previous_attempts가 있을 때)에서만 쓰이며,
    # 서버에 보관한 요청 검토·날씨·의도 분석 결과를 다시 쓰게 한다.
    context_id: str | None = Field(default=None, max_length=64)

    @field_validator("excluded_clothing_ids", "selected_clothing_ids")
    @classmethod
    def _unique_ids(cls, ids: list[UUID]) -> list[UUID]:
        return list(dict.fromkeys(ids))

    @model_validator(mode="after")
    def _selected_not_excluded(self) -> "RecommendationRequest":
        if set(self.selected_clothing_ids) & set(self.excluded_clothing_ids):
            raise ValueError("기준으로 고른 옷을 동시에 뺄 수는 없습니다.")
        return self


class ClothingItem(BaseModel):
    id: UUID
    name: str
    category: Literal["top", "bottom", "outer"]
    photo_url: str | None = None
    storage_location: str | None = None
    color: str | None = None
    clothing_type: str | None = None
    similarity: float | None = None


class Outfit(BaseModel):
    id: UUID
    items: list[ClothingItem]
    # 실제로 고른 옷과 평균 유사도로 만든 한 줄 요약. 예: '흰색 셔츠 + 회색 슬랙스 · 평균 유사도 82.4%'
    summary: str


class RecommendationResponse(BaseModel):
    recommendation_id: UUID
    outfits: list[Outfit]
    search_queries: dict[str, str] = Field(default_factory=dict)
    # 코디 조건을 만든 이유. 모든 코디에 공통이므로 응답에 한 번만 담는다.
    reason: str | None = None
    # 이번 코디 조건. 화면이 "다른 코디 추천받기" 요청에 previous_attempts로 돌려보낸다.
    plan: "OutfitPlan | None" = None
    # 추천에 쓴 날씨(지역 이름, 예보 시점 포함). 화면의 날씨 카드에 표시한다.
    weather: WeatherInfo | None = None
    # 서버에 보관한 앞 단계 결과의 열쇠. 화면이 "다른 코디 추천받기" 요청에 돌려보낸다.
    context_id: str | None = None


class RequestIntentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_outfit_request: bool
    # 요청 문장이 말하는 날. 오늘=0, 내일=1. 언급이 없으면 None. 실제 날짜는 코드가 계산한다.
    day_offset: int | None
    time_of_day: Literal["아침", "낮", "저녁", "밤"] | None


class RecommendationClarification(BaseModel):
    status: Literal["needs_clarification"] = "needs_clarification"
    message: str = "코디 추천을 원하시는 상황이나 원하는 옷차림을 다시 입력해 주세요. 예: 내일 출근할 때 입을 단정한 코디를 추천해 줘."


def _one_of(name: str, category: str | None = None):
    """DataBase.garment_attributes 규격의 값 목록만 허용하는 타입."""
    return Literal[tuple(choices(name, category))]


class GarmentSpec(BaseModel):
    """한 카테고리에서 검색할 옷의 조건. 옷 분석과 같은 속성 규격을 따른다."""

    model_config = ConfigDict(extra="forbid")

    clothing_type: str
    colors: list[_one_of("colors")]
    pattern: _one_of("pattern")
    sleeve_length: _one_of("sleeve_length")
    garment_length: _one_of("garment_length")
    description: str

    @field_validator("colors")
    @classmethod
    def _limit_colors(cls, colors: list[str]) -> list[str]:
        # 개수 제한은 응답 형식으로 강제하지 않고 받은 뒤에 자른다 (옷 분석과 같은 방식).
        return colors[: ATTRIBUTES["colors"]["max_items"]]

    def search_text(self) -> str:
        """Chroma 검색 문장. 옷 색인(insertion_chroma)과 같은 형식으로 만든다."""
        return search_text(self.model_dump(), self.description)


class TopSpec(GarmentSpec):
    clothing_type: _one_of("clothing_type", "top")


class BottomSpec(GarmentSpec):
    clothing_type: _one_of("clothing_type", "bottom")


class OuterSpec(GarmentSpec):
    clothing_type: _one_of("clothing_type", "outer")


class OutfitPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top: TopSpec
    bottom: BottomSpec
    outer: OuterSpec | None
    reason: str


class PreviousAttempt(BaseModel):
    """사용자가 이미 받아 본 추천 한 번. 코디 조건과 화면에 보여 준 조합의 옷 id."""

    model_config = ConfigDict(extra="forbid")

    plan: OutfitPlan
    outfits: list[Annotated[list[UUID], Field(min_length=1, max_length=3)]] = Field(
        default_factory=list, max_length=6
    )

    @field_validator("plan")
    @classmethod
    def _limit_descriptions(cls, plan: OutfitPlan) -> OutfitPlan:
        specs = [plan.top, plan.bottom, plan.outer]
        if any(spec and len(spec.description) > _PREVIOUS_DESCRIPTION_MAX for spec in specs):
            raise ValueError("이전 추천의 description이 너무 깁니다.")
        return plan


class OutfitPlanInput(BaseModel):
    query: UserQuery
    weather: WeatherInfo
    intent: str | None = None
    # 사용자가 고른 기준 옷 목록(영역마다 최대 한 벌). 없으면 None.
    selected_clothing: list[dict[str, str]] | None = None
    # 이미 받아 본 코디 조건(reason 제외). 새 조건은 이 중 어느 것과도 완전히 같으면 안 된다.
    previous_plans: list[dict] | None = None
    # 직전 응답이 이전 추천과 완전히 같아 다시 요청할 때 true.
    repeated_previous: bool | None = None


def plan_signature(plan: OutfitPlan) -> tuple:
    """두 코디 조건이 '완전히 같은지' 비교하는 기준. 규격 값만 보고 description·reason은 뺀다."""

    def spec(value: GarmentSpec | None):
        if value is None:
            return None
        return (
            value.clothing_type,
            tuple(value.colors),
            value.pattern,
            value.sleeve_length,
            value.garment_length,
        )

    return spec(plan.top), spec(plan.bottom), spec(plan.outer)


RecommendationRequest.model_rebuild()
RecommendationResponse.model_rebuild()
