"""'다른 코디 추천받기'에서 요청 검토·날씨·의도 분석 결과를 다시 쓰는 흐름을 검사한다."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from Recommendation import context_cache
from Recommendation.graph import _STEPS, recommend
from Recommendation.schemas import RecommendationRequest, RecommendationResponse
from Recommendation.weather import WeatherInfo
from tests.test_exclude_clothing import _plan

WEATHER = WeatherInfo(temperature_c=3.0, location_name="서울특별시", target_label="내일 저녁")


class ContextReuseTests(unittest.TestCase):
    def setUp(self):
        context_cache.clear()
        self.user = SimpleNamespace(id=uuid4())
        self.visited = []
        self.states = {}

        def node(name):
            def run(state):
                self.visited.append(name)
                self.states[name] = dict(state)
                if name == "review_intent":
                    return {"is_outfit_request": True, "day_offset": 1, "time_of_day": "저녁"}
                if name == "fetch_weather":
                    return {"weather": WEATHER}
                if name == "analyze_intent":
                    return {"intent": "내일 저녁 출근, 단정하게"}
                if name == "save_recommendation":
                    return {
                        "response": RecommendationResponse(recommendation_id=uuid4(), outfits=[])
                    }
                return {}

            return run

        self.nodes = {
            name: node(name)
            for name in (*_STEPS, "load_selected_clothing", "review_intent", "request_reentry")
        }

    def run_graph(self, events=None, **fields):
        self.visited.clear()
        request = RecommendationRequest(query="출근 코디", location="서울", **fields)
        with patch("Recommendation.nodes.recommendation_nodes", self.nodes):
            return recommend(
                self.user, request, on_progress=None if events is None else events.append
            )

    def retry_fields(self, context_id, **extra):
        attempt = {"plan": _plan().model_dump(), "outfits": [[str(uuid4())]]}
        return {"previous_attempts": [attempt], "context_id": context_id, **extra}

    def test_first_run_stores_context_and_retry_skips_three_nodes(self):
        first = self.run_graph()
        self.assertIsNotNone(first.context_id)
        self.assertEqual(self.visited, ["review_intent", *_STEPS])

        events = []
        second = self.run_graph(events=events, **self.retry_fields(first.context_id))
        self.assertEqual(self.visited, list(_STEPS[2:]))  # 코디 조건 생성부터
        self.assertEqual(second.context_id, first.context_id)
        plan_state = self.states["generate_outfit_plan"]
        self.assertEqual(plan_state["intent"], "내일 저녁 출근, 단정하게")
        self.assertEqual(plan_state["weather"], WEATHER)
        self.assertEqual(plan_state["day_offset"], 1)
        # 건너뛴 단계는 '앞 결과 사용'으로, 코디 생성은 정상적으로 진행 이벤트를 보낸다.
        self.assertIn(
            {"type": "progress", "stage": "review", "status": "completed", "reused": True}, events
        )
        self.assertIn(
            {"type": "progress", "stage": "weather", "status": "completed", "reused": True}, events
        )
        self.assertIn({"type": "progress", "stage": "plan", "status": "running"}, events)

    def test_retry_with_selected_clothing_still_loads_it(self):
        selected = [uuid4()]
        first = self.run_graph(selected_clothing_ids=selected)
        self.run_graph(**self.retry_fields(first.context_id, selected_clothing_ids=selected))
        self.assertEqual(self.visited, ["load_selected_clothing", *_STEPS[2:]])

    def test_changed_conditions_or_new_request_run_everything(self):
        first = self.run_graph()
        # 고른 옷이 다르면 의도 분석 입력이 달라지므로 다시 쓰지 않는다.
        self.run_graph(**self.retry_fields(first.context_id, selected_clothing_ids=[uuid4()]))
        self.assertEqual(self.visited[0], "review_intent")
        # 다시 받기가 아니면(previous_attempts 없음) 열쇠가 있어도 처음부터 실행한다.
        self.run_graph(context_id=first.context_id)
        self.assertEqual(self.visited[0], "review_intent")
        # 모르는 열쇠도 처음부터 실행한다.
        self.run_graph(**self.retry_fields("unknown"))
        self.assertEqual(self.visited[0], "review_intent")

    def test_expired_context_is_not_reused(self):
        first = self.run_graph()
        later = context_cache.time.monotonic() + context_cache.TTL_SECONDS + 1
        with patch.object(context_cache.time, "monotonic", return_value=later):
            self.run_graph(**self.retry_fields(first.context_id))
        self.assertEqual(self.visited, ["review_intent", *_STEPS])

    def test_cache_keeps_at_most_max_entries(self):
        key = context_cache.context_key(uuid4(), "q", None, [])
        first = context_cache.store(key, {"intent": "a"})
        with patch.object(context_cache, "MAX_ENTRIES", 2):
            context_cache.store(key, {"intent": "b"})
            context_cache.store(key, {"intent": "c"})
        self.assertIsNone(context_cache.load(first, key))


if __name__ == "__main__":
    unittest.main()
