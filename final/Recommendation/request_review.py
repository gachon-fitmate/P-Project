"""외부 조회 전에 코디 추천 요청인지 검사한다."""

import json
import os
from datetime import datetime

from app_tracing import OpenAI

from .errors import IntentAnalysisFailed
from .prompts import REQUEST_INTENT_REVIEW_PROMPT
from .schemas import RequestIntentReview
from .timeouts import OPENAI_MAX_RETRIES, OPENAI_TIMEOUT_REVIEW
from .weather import _WEEKDAYS, KST


def review_request_intent(
    query: str, *, selected_clothing: bool = False, today: datetime | None = None
) -> RequestIntentReview:
    """추천 요청인지 분류하고, 요청이 말하는 날(day_offset)과 시간대(time_of_day)를 뽑는다."""
    today = (today or datetime.now(KST)).astimezone(KST)
    model = (
        os.getenv("OPENAI_RECOMMENDATION_MODEL", "").strip()
        or os.getenv("OPENAI_VISION_MODEL", "").strip()
        or "gpt-4.1-mini"
    )
    with OpenAI(timeout=OPENAI_TIMEOUT_REVIEW, max_retries=OPENAI_MAX_RETRIES) as ai:
        response = ai.responses.parse(
            model=model,
            instructions=REQUEST_INTENT_REVIEW_PROMPT,
            input=json.dumps(
                {
                    "query": query,
                    "selected_clothing": selected_clothing,
                    "today": f"{today:%Y-%m-%d} ({_WEEKDAYS[today.weekday()]}요일)",
                },
                ensure_ascii=False,
            ),
            text_format=RequestIntentReview,
            max_output_tokens=200,
            store=False,
        )
    if response.status != "completed" or response.output_parsed is None:
        raise IntentAnalysisFailed("추천 요청인지 확인하지 못했습니다. 잠시 후 다시 시도해 주세요.")
    return response.output_parsed
