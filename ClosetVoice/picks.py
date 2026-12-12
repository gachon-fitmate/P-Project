"""종류별 추천: 등록된 모든 옷에서 상의·하의·외투마다 상위 3벌을 찾는다.

사용자가 종류마다 한 벌씩 골라 코디를 정한다. 옷이 없는 종류는 빈 목록으로 돌려준다.
"""

import logging
import os

from app_tracing import OpenAI
from DataBase.Scripts.clients import get_chroma_client, get_supabase_client
from DataBase.Scripts.insertion_chroma import eligible, index_one, iter_rows
from Recommendation.errors import InvalidRecommendationLocation, RecommendationUnavailable
from Recommendation.outfit_plan import generate_outfit_with_images
from Recommendation.request_review import review_request_intent
from Recommendation.schemas import RecommendationClarification
from Recommendation.weather import WeatherLookupError, get_weather


def index_new(user_id):
    """등록 화면으로 방금 등록한 옷도 찾히도록, 검색 목록에 없거나 설명이 바뀐 옷만 넣는다(나머지는 건너뛴다)."""
    collection = get_chroma_client().get_collection(
        os.getenv("CHROMA_COLLECTION", "clothes_descriptions_v1"), embedding_function=None
    )
    model = collection.metadata["embedding_model"]
    dimensions = collection.metadata["embedding_dimensions"]
    with OpenAI(timeout=30, max_retries=2) as ai:
        for row in filter(eligible, iter_rows(get_supabase_client(), user_id)):
            index_one(collection, ai, row, model, dimensions)


def recommend(user, request, on_progress=lambda event: None):
    """OutfitWithImages 를 돌려준다. 코디 요청이 아니면 RecommendationClarification."""

    def step(stage, run):
        on_progress({"type": "progress", "stage": stage, "status": "running"})
        result = run()
        on_progress({"type": "progress", "stage": stage, "status": "completed"})
        return result

    def weather():
        try:
            if request.location:
                return get_weather(request.location)
            return get_weather("Seoul", country_code="KR")
        except ValueError as exc:
            raise InvalidRecommendationLocation(str(exc)) from exc
        except WeatherLookupError as exc:
            raise RecommendationUnavailable(str(exc)) from exc

    # 종류별 추천은 기준 옷을 한 벌만 받는다. 여러 벌을 고르면 첫 옷을 쓴다
    selected = request.selected_clothing_ids[0] if request.selected_clothing_ids else None
    review = step(
        "review",
        lambda: review_request_intent(request.query, selected_clothing=selected is not None),
    )
    if not review.is_outfit_request:
        return RecommendationClarification()
    now = step("weather", weather)

    def search():
        try:
            index_new(str(user.id))
        except Exception:  # 새 옷만 빠질 뿐 이미 들어 있는 옷으로는 추천할 수 있다
            logging.exception("새 옷을 검색 목록에 넣지 못했습니다")
        return generate_outfit_with_images(
            request.query, now, user_id=str(user.id), top_k=3, selected_clothing_id=selected
        )

    return step("plan", search)
