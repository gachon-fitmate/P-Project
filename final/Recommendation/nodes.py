"""추천 그래프의 노드: 요청 검토, 날씨 조회, LLM 호출, 의류 검색, 조합과 응답 구성.

추천 결과는 DB에 저장하지 않고 응답으로만 돌려준다.
"""

import json
import logging
import os
from datetime import datetime
from itertools import product
from uuid import uuid4

from dotenv import load_dotenv

from app_tracing import OpenAI
from DataBase.Scripts.clients import get_chroma_client, get_supabase_client

from .errors import (
    IntentAnalysisFailed,
    InvalidRecommendationDate,
    InvalidRecommendationLocation,
    InvalidSelectedClothing,
    RecommendationUnavailable,
    SelectedClothingNotFound,
    TransientServiceError,
)
from .outfit_plan import PROJECT_ROOT, generate_outfit_plan
from .prompts import INTENT_ANALYSIS_PROMPT
from .request_review import review_request_intent
from .schemas import (
    ClothingItem,
    Outfit,
    PreviousAttempt,
    RecommendationClarification,
    RecommendationResponse,
    plan_signature,
)
from .state import RecommendationState
from .timeouts import (
    OPENAI_MAX_RETRIES,
    OPENAI_TIMEOUT_EMBEDDING,
    OPENAI_TIMEOUT_INTENT,
    SUPABASE_TIMEOUT,
)
from .weather import KST, WeatherLookupError, forecast_target, get_weather

_CLOTHING_COLUMNS = "id,name,category,storage_location,image_bucket,image_path,color,attributes"
_CATEGORIES = ("top", "bottom", "outer")
_HIGH_SIMILARITY = 0.85
# 영역(상의·하의·외투)마다 Chroma에서 가져올 후보 수. 합친 뒤 전체 10개로 줄인다.
_SEARCH_PER_CATEGORY = 5
_PHOTO_URL_EXPIRES_IN = 600
_UNINFORMATIVE = {"기타", "해당 없음"}


def _clothing_item(row: dict) -> ClothingItem:
    """clothes 행을 응답용 옷 정보로 바꾼다. 세부 종류는 분석 결과(attributes)에서 꺼낸다."""
    attributes = row.get("attributes") or {}
    return ClothingItem.model_validate({**row, "clothing_type": attributes.get("clothing_type")})


def _outfit_summary(items: list[ClothingItem]) -> str:
    """'흰색 셔츠 + 회색 슬랙스'처럼 실제로 고른 옷으로 요약한다.

    유사도는 조합 순위에만 쓰고 화면에는 보이지 않는다.
    """

    def label(item: ClothingItem) -> str:
        kind = item.clothing_type
        if not kind or kind in _UNINFORMATIVE:
            kind = item.name
        color = (item.color or "").split(",")[0].strip()
        return f"{color} {kind}" if color and color not in _UNINFORMATIVE else kind

    return " + ".join(label(item) for item in items)


def _clothing_context(state: RecommendationState) -> list[dict[str, str]] | None:
    """기준 옷들을 LLM 입력 [{name, category, description}] 형식으로 바꾼다. 없으면 None."""
    contexts = []
    for selected in state.get("selected_clothing") or []:
        item = selected["item"]
        context = {"name": item.name, "category": item.category}
        if selected.get("description"):
            context["description"] = selected["description"]
        contexts.append(context)
    return contexts or None


def _fixed_items(state: RecommendationState) -> dict[str, ClothingItem]:
    """영역(category) → 그 영역에 고정할 기준 옷."""
    return {
        selected["item"].category: selected["item"]
        for selected in state.get("selected_clothing") or []
    }


def load_selected_clothing(state: RecommendationState) -> dict:
    ids = [str(item_id) for item_id in state["selected_clothing_ids"]]
    db = get_supabase_client(timeout=SUPABASE_TIMEOUT)
    rows = (
        db.table("clothes")
        .select(f"{_CLOTHING_COLUMNS},description")
        .eq("user_id", str(state["user_id"]))
        .in_("id", ids)
        .execute()
        .data
    )
    by_id = {row["id"]: row for row in rows}
    if any(item_id not in by_id for item_id in ids):
        raise SelectedClothingNotFound("선택한 옷을 사용자 옷장에서 찾을 수 없습니다.")
    ordered = [by_id[item_id] for item_id in ids]
    categories = [row["category"] for row in ordered]
    if len(set(categories)) != len(categories):
        raise InvalidSelectedClothing("같은 종류의 옷은 한 벌만 선택할 수 있습니다.")
    return {
        "selected_clothing": [
            {"item": _clothing_item(row), "description": row.get("description")} for row in ordered
        ]
    }


def fetch_weather(state: RecommendationState) -> dict:
    # 국내 지역만 조회한다. '광주'처럼 같은 이름이 여러 나라에 있어도 한국 지역을 고른다.
    location = state.get("location") or "서울"
    try:
        target, label = forecast_target(
            state.get("day_offset"), state.get("time_of_day"), datetime.now(KST)
        )
    except ValueError as exc:
        raise InvalidRecommendationDate(str(exc)) from exc
    try:
        weather = get_weather(location, at=target, country_code="KR")
    except ValueError as exc:
        raise InvalidRecommendationLocation(str(exc)) from exc
    except WeatherLookupError as exc:
        error = TransientServiceError if exc.retryable else RecommendationUnavailable
        raise error(str(exc), service="weather") from exc
    if label is not None:
        weather = weather.model_copy(update={"target_label": label})
    return {"weather": weather}


def _recommendation_model() -> str:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return (
        os.getenv("OPENAI_RECOMMENDATION_MODEL", "").strip()
        or os.getenv("OPENAI_VISION_MODEL", "").strip()
        or "gpt-4.1-mini"
    )


def analyze_intent(state: RecommendationState) -> dict:
    model = _recommendation_model()
    payload = {
        "query": state["query"],
        "weather": state["weather"].model_dump(exclude_none=True),
        "selected_clothing": _clothing_context(state),
    }
    with OpenAI(timeout=OPENAI_TIMEOUT_INTENT, max_retries=OPENAI_MAX_RETRIES) as ai:
        response = ai.responses.create(
            model=model,
            instructions=INTENT_ANALYSIS_PROMPT,
            input=json.dumps(payload, ensure_ascii=False),
            max_output_tokens=400,
            store=False,
        )
    if response.status != "completed" or not response.output_text.strip():
        raise IntentAnalysisFailed("코디 요청의 의도를 분석하지 못했습니다.")
    return {"intent": response.output_text.strip()}


def _previous_attempts(state: RecommendationState) -> list[PreviousAttempt]:
    return [
        PreviousAttempt.model_validate(attempt) for attempt in state.get("previous_attempts") or []
    ]


def generate_plan(state: RecommendationState) -> dict:
    previous = [attempt.plan for attempt in _previous_attempts(state)]
    seen = {plan_signature(plan) for plan in previous}

    def ask(repeated: bool):
        return generate_outfit_plan(
            state["query"],
            state["weather"],
            intent=state["intent"],
            selected_clothing=_clothing_context(state),
            previous_plans=previous,
            repeated_previous=repeated,
        )

    plan = ask(False)
    if plan_signature(plan) in seen:
        # 이전 추천과 규격 값까지 완전히 같으면 한 번만 다시 묻는다. 그래도 같으면
        # select_outfits에서 이미 보여 준 조합을 빼므로 결과는 달라진다.
        logging.info("코디 조건이 이전 추천과 같아 한 번 더 요청합니다.")
        plan = ask(True)
    return {"outfit_plan": plan}


def retrieve_candidates(state: RecommendationState) -> dict:
    # 기준 옷이 있는 영역은 검색하지 않는다. 남은 영역이 없으면(예: 상의·하의를 고르고
    # 외투가 필요 없는 코디) 기준 옷만으로 코디가 되므로 외부 호출 없이 끝낸다.
    fixed = _fixed_items(state)
    plan = state["outfit_plan"]
    searches = [
        (category, getattr(plan, category))
        for category in _CATEGORIES
        if category not in fixed and getattr(plan, category) is not None
    ]
    if not searches:
        return {"candidates": [], "search_queries": {}}

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    name = os.getenv("CHROMA_COLLECTION", "clothes_descriptions_v1")
    collection = get_chroma_client().get_collection(name, embedding_function=None)
    metadata = collection.metadata or {}
    model = metadata.get("embedding_model")
    dimensions = metadata.get("embedding_dimensions")
    if (
        not isinstance(model, str)
        or not isinstance(dimensions, int)
        or metadata.get("hnsw:space") != "cosine"
    ):
        raise RecommendationUnavailable("의류 검색 컬렉션의 임베딩 설정을 확인해 주세요.")

    search_queries = {category: spec.search_text() for category, spec in searches}
    with OpenAI(timeout=OPENAI_TIMEOUT_EMBEDDING, max_retries=OPENAI_MAX_RETRIES) as ai:
        embeddings = ai.embeddings.create(
            model=model,
            dimensions=dimensions,
            encoding_format="float",
            input=list(search_queries.values()),
        )
    user_id = str(state["user_id"])
    # '이 옷 빼기'로 고른 옷은 후보에서 뺀다. 빠진 만큼 더 가져와 후보 수를 유지한다.
    excluded = {str(item_id) for item_id in state.get("excluded_clothing_ids") or []}
    matches = {}
    for (category, _), embedding in zip(
        searches, sorted(embeddings.data, key=lambda item: item.index), strict=True
    ):
        result = collection.query(
            query_embeddings=[embedding.embedding],
            n_results=_SEARCH_PER_CATEGORY + len(excluded),
            where={"$and": [{"user_id": user_id}, {"category": category}]},
            include=["distances"],
        )
        kept = [
            (item_id, distance)
            for item_id, distance in zip(result["ids"][0], result["distances"][0], strict=True)
            if item_id not in excluded
        ]
        for item_id, distance in kept[:_SEARCH_PER_CATEGORY]:
            matches[item_id] = (category, 1 - distance)
    if not matches:
        return {"candidates": [], "search_queries": search_queries}

    db = get_supabase_client(timeout=SUPABASE_TIMEOUT)
    rows = (
        db.table("clothes")
        .select(_CLOTHING_COLUMNS)
        .eq("user_id", user_id)
        .in_("id", list(matches))
        .execute()
        .data
    )
    candidates = [
        {"item": _clothing_item(row), "similarity": matches[row["id"]][1]}
        for row in rows
        if row["category"] == matches[row["id"]][0]
    ]
    # 카테고리별 최고 후보를 확보해 한 종류가 10개를 모두 차지하지 않도록 한다.
    candidates.sort(key=lambda candidate: candidate["similarity"], reverse=True)
    best_by_category = {}
    for candidate in candidates:
        best_by_category.setdefault(candidate["item"].category, candidate["item"].id)
    candidates.sort(
        key=lambda candidate: candidate["item"].id == best_by_category[candidate["item"].category],
        reverse=True,
    )
    return {"candidates": candidates[:10], "search_queries": search_queries}


def select_outfits(state: RecommendationState) -> dict:
    plan = state["outfit_plan"]
    fixed = _fixed_items(state)
    groups = []
    for category in _CATEGORIES:
        if category in fixed:
            # 기준 옷은 코디 조건과 상관없이 그 영역에 그대로 들어간다.
            groups.append([{"item": fixed[category], "similarity": None}])
        elif getattr(plan, category) is not None:
            groups.append(
                [
                    candidate
                    for candidate in state["candidates"]
                    if candidate["item"].category == category
                ]
            )

    combinations = []
    for group in product(*groups):
        items = [
            candidate["item"].model_copy(update={"similarity": candidate["similarity"]})
            for candidate in group
        ]
        similarities = [
            candidate["similarity"] for candidate in group if candidate["similarity"] is not None
        ]
        # 기준 옷은 유사도가 없어 평균에서 뺀다. 기준 옷만으로 된 코디는 조합이 하나뿐이다.
        average = sum(similarities) / len(similarities) if similarities else 0.0
        combinations.append((average, items))
    # 이전에 보여 준 조합과 옷 구성이 완전히 같은 조합만 뺀다. 옷 일부가 겹치는 것은 괜찮다.
    shown = {
        frozenset(str(item_id) for item_id in outfit)
        for attempt in _previous_attempts(state)
        for outfit in attempt.outfits
    }
    combinations = [
        (average, items)
        for average, items in combinations
        if frozenset(str(item.id) for item in items) not in shown
    ]
    combinations.sort(key=lambda combination: combination[0], reverse=True)
    picks = (
        combinations[:3] + [combo for combo in combinations[3:] if combo[0] >= _HIGH_SIMILARITY][:3]
    )
    return {
        "outfits": [
            Outfit(id=uuid4(), items=items, summary=_outfit_summary(items)) for _, items in picks
        ]
    }


def _signed_photo_urls(db, rows: list[dict]) -> dict[str, str]:
    """옷 사진의 서명 URL을 버킷마다 한 번의 요청으로 만든다.

    사진 URL은 보조 정보이므로 실패하면 경고만 남기고 해당 옷을 사진 없이 표시한다.
    """
    ids_by_bucket: dict[str, dict[str, list[str]]] = {}
    for row in rows:
        if row.get("image_bucket") and row.get("image_path"):
            paths = ids_by_bucket.setdefault(row["image_bucket"], {})
            paths.setdefault(row["image_path"], []).append(str(row["id"]))
    photos = {}
    for bucket, ids_by_path in ids_by_bucket.items():
        try:
            signed = db.storage.from_(bucket).create_signed_urls(
                list(ids_by_path), _PHOTO_URL_EXPIRES_IN
            )
        except Exception as exc:
            logging.warning("의류 사진 URL 생성 실패 (%s): %s", bucket, type(exc).__name__)
            continue
        for item in signed:
            if item.get("error") or not item.get("signedURL"):
                continue
            for clothing_id in ids_by_path.get(item.get("path"), []):
                photos[clothing_id] = item["signedURL"]
    return photos


def save_recommendation(state: RecommendationState) -> dict:
    db = get_supabase_client(timeout=SUPABASE_TIMEOUT)
    outfits = state["outfits"]
    item_ids = {str(item.id) for outfit in outfits for item in outfit.items}
    photos = {}
    if item_ids:
        rows = (
            db.table("clothes")
            .select("id,image_bucket,image_path")
            .eq("user_id", str(state["user_id"]))
            .in_("id", sorted(item_ids))
            .execute()
            .data
        )
        photos = _signed_photo_urls(db, rows)
    plan = state.get("outfit_plan")
    response = RecommendationResponse(
        recommendation_id=uuid4(),
        search_queries=state.get("search_queries", {}),
        reason=plan.reason if plan is not None else None,
        plan=plan,
        weather=state.get("weather"),
        outfits=[
            outfit.model_copy(
                update={
                    "items": [
                        item.model_copy(update={"photo_url": photos.get(str(item.id))})
                        for item in outfit.items
                    ],
                }
            )
            for outfit in outfits
        ],
    )
    return {"response": response}


def review_intent(state: RecommendationState) -> dict:
    review = review_request_intent(
        state["query"],
        selected_clothing=bool(state.get("selected_clothing_ids")),
        today=datetime.now(KST),
    )
    if not review.is_outfit_request:
        return {"is_outfit_request": False}
    # 요청 문장이 말하는 날·시간대. fetch_weather가 이 시점의 예보를 가져온다.
    return {
        "is_outfit_request": True,
        "day_offset": review.day_offset,
        "time_of_day": review.time_of_day,
    }


def request_reentry(state: RecommendationState) -> dict:
    return {"response": RecommendationClarification()}


recommendation_nodes = {
    "review_intent": review_intent,
    "request_reentry": request_reentry,
    "load_selected_clothing": load_selected_clothing,
    "fetch_weather": fetch_weather,
    "analyze_intent": analyze_intent,
    "generate_outfit_plan": generate_plan,
    "retrieve_candidates": retrieve_candidates,
    "select_outfits": select_outfits,
    "save_recommendation": save_recommendation,
}
