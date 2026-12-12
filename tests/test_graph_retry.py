import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

import httpx
import openai

from DataBase.ui import WardrobeUser
from Recommendation.errors import (
    OutfitPlanFailed,
    RecommendationConfigError,
    SelectedClothingNotFound,
    TransientServiceError,
)
from Recommendation.graph import _STEPS, RETRY_POLICIES, recommend
from Recommendation.nodes import request_reentry
from Recommendation.schemas import RecommendationRequest, RecommendationResponse

# LangGraph RetryPolicy가 재시도 사이에 호출하는 time.sleep을 대신한다.
_SLEEP = "langgraph.pregel._retry.time.sleep"


def _weather_down():
    return TransientServiceError("Open-Meteo 연결 실패", service="weather")


class GraphRetryTests(unittest.TestCase):
    def setUp(self):
        self.response = RecommendationResponse(recommendation_id=uuid4(), outfits=[])
        self.nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
        self.nodes.update(
            review_intent=lambda state: {"is_outfit_request": True},
            request_reentry=request_reentry,
            save_recommendation=lambda state: {"response": self.response},
        )
        self.events = []

    def run_graph(self, selected=None, progress=True):
        with (
            patch("Recommendation.nodes.recommendation_nodes", self.nodes),
            patch(_SLEEP) as sleep,
        ):
            try:
                return recommend(
                    WardrobeUser(uuid4()),
                    RecommendationRequest(
                        query="출근 코디", selected_clothing_ids=[selected] if selected else []
                    ),
                    self.events.append if progress else None,
                )
            finally:
                self.sleep = sleep

    def stage_events(self, stage):
        return [event for event in self.events if event["stage"] == stage]

    def test_policies(self):
        transient, once = RETRY_POLICIES
        self.assertEqual(
            (transient.max_attempts, transient.initial_interval, transient.max_interval),
            (3, 0.5, 4.0),
        )
        self.assertEqual(once.max_attempts, 2)

    def test_transient_failure_recovers_without_error_event(self):
        weather = Mock(side_effect=[_weather_down(), _weather_down(), {}])
        self.nodes["fetch_weather"] = weather
        self.assertIs(self.run_graph(), self.response)
        self.assertEqual(weather.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(
            [(e["status"], e.get("retry")) for e in self.stage_events("weather")],
            [("running", None), ("running", 1), ("running", 2), ("completed", None)],
        )
        self.assertFalse(any(e["status"] == "error" for e in self.events))

    def test_transient_failure_gives_up_after_three_attempts(self):
        weather = Mock(side_effect=_weather_down())
        self.nodes["fetch_weather"] = weather
        with self.assertRaises(TransientServiceError) as caught:
            self.run_graph()
        self.assertEqual(weather.call_count, 3)
        self.assertEqual(caught.exception.node, "fetch_weather")
        self.assertEqual(caught.exception.service, "weather")
        self.assertEqual(
            self.events[-1], {"type": "progress", "stage": "weather", "status": "error"}
        )
        self.assertEqual(sum(e["status"] == "error" for e in self.events), 1)

    def test_supabase_connection_error_is_retried_and_mapped(self):
        retrieve = Mock(side_effect=[httpx.ConnectError("refused"), {"candidates": []}])
        self.nodes["retrieve_candidates"] = retrieve
        self.assertIs(self.run_graph(), self.response)
        self.assertEqual(retrieve.call_count, 2)

    def test_llm_incomplete_response_is_retried_once(self):
        plan = Mock(side_effect=OutfitPlanFailed("미완료", service="openai"))
        self.nodes["generate_outfit_plan"] = plan
        with self.assertRaises(OutfitPlanFailed) as caught:
            self.run_graph()
        self.assertEqual(plan.call_count, 2)
        self.assertEqual(caught.exception.node, "generate_outfit_plan")
        self.assertEqual(sum(e["status"] == "error" for e in self.events), 1)

    def test_openai_transient_error_is_left_to_sdk_retries(self):
        request = httpx.Request("POST", "https://api.openai.test/v1/responses")
        error = openai.RateLimitError(
            "slow down", response=httpx.Response(429, request=request), body=None
        )
        intent = Mock(side_effect=error)
        self.nodes["analyze_intent"] = intent
        with self.assertRaises(TransientServiceError) as caught:
            self.run_graph()
        self.assertEqual(intent.call_count, 1)
        self.assertEqual(caught.exception.service, "openai")
        self.assertEqual(caught.exception.node, "analyze_intent")
        self.assertIs(caught.exception.__cause__, error)
        self.sleep.assert_not_called()

    def test_permanent_errors_run_once_and_record_node(self):
        cases = [
            ("retrieve_candidates", RecommendationConfigError("키 오류", service="openai"), None),
            ("load_selected_clothing", SelectedClothingNotFound("없음"), uuid4()),
        ]
        for name, error, selected in cases:
            with self.subTest(node=name):
                node = Mock(side_effect=error)
                self.nodes[name] = node
                with self.assertRaises(type(error)) as caught:
                    self.run_graph(selected=selected)
                self.assertEqual(node.call_count, 1)
                self.assertEqual(caught.exception.node, name)
                self.sleep.assert_not_called()

    def test_unclassified_errors_run_once_and_pass_through(self):
        weather = Mock(side_effect=KeyError("temperature"))
        self.nodes["fetch_weather"] = weather
        with self.assertRaises(KeyError):
            self.run_graph()
        self.assertEqual(weather.call_count, 1)

    def test_nodes_without_external_calls_are_not_retried(self):
        select = Mock(side_effect=_weather_down())
        self.nodes["select_outfits"] = select
        with self.assertRaises(TransientServiceError) as caught:
            self.run_graph()
        self.assertEqual(select.call_count, 1)
        self.assertEqual(caught.exception.node, "select_outfits")

    def test_retry_works_without_progress_callback(self):
        weather = Mock(side_effect=[_weather_down(), {}])
        self.nodes["fetch_weather"] = weather
        self.assertIs(self.run_graph(progress=False), self.response)
        self.assertEqual(weather.call_count, 2)
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
