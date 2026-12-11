import io
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from DataBase.Scripts.clients import get_supabase_client
from Recommendation import timeouts
from Recommendation.nodes import _signed_photo_urls, analyze_intent, save_recommendation
from Recommendation.outfit_plan import generate_outfit_plan
from Recommendation.request_review import review_request_intent
from Recommendation.schemas import ClothingItem, Outfit
from Recommendation.weather import WeatherInfo, _fetch_json

_SUPABASE_ENV = {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_KEY": "x" * 40}


def _openai_factory():
    factory = MagicMock()
    ai = factory.return_value.__enter__.return_value
    ai.responses.create.return_value = SimpleNamespace(status="completed", output_text="출근")
    ai.responses.parse.return_value = SimpleNamespace(
        status="completed", output_parsed=SimpleNamespace(is_outfit_request=True)
    )
    return factory


class SupabaseClientTimeoutTests(unittest.TestCase):
    def test_timeout_applies_to_queries_and_storage(self):
        with patch.dict(os.environ, _SUPABASE_ENV):
            client = get_supabase_client(timeout=10)
        self.assertEqual(client.postgrest.session.timeout.read, 10)
        self.assertEqual(client.storage.session.timeout.read, 10)

    def test_library_defaults_are_kept_without_timeout(self):
        with patch.dict(os.environ, _SUPABASE_ENV):
            client = get_supabase_client()
        self.assertEqual(client.postgrest.session.timeout.read, 120)
        self.assertEqual(client.storage.session.timeout.read, 20)


class ExternalCallTimeoutTests(unittest.TestCase):
    def test_openai_calls_use_configured_timeouts(self):
        factory = _openai_factory()
        with patch("Recommendation.request_review.OpenAI", factory):
            review_request_intent("출근 코디")
        self.assertEqual(
            factory.call_args.kwargs,
            {"timeout": timeouts.OPENAI_TIMEOUT_REVIEW, "max_retries": timeouts.OPENAI_MAX_RETRIES},
        )

        factory = _openai_factory()
        state = {"query": "출근 코디", "weather": WeatherInfo(temperature_c=10)}
        with patch("Recommendation.nodes.OpenAI", factory):
            analyze_intent(state)
        self.assertEqual(factory.call_args.kwargs["timeout"], timeouts.OPENAI_TIMEOUT_INTENT)

        client = Mock()
        client.responses.parse.return_value = SimpleNamespace(
            status="completed", output_parsed=object()
        )
        with patch("Recommendation.outfit_plan.OpenAI") as plan_factory:
            plan_factory.return_value = client
            generate_outfit_plan("출근 코디", WeatherInfo(temperature_c=10))
        self.assertEqual(plan_factory.call_args.kwargs["timeout"], timeouts.OPENAI_TIMEOUT_PLAN)

    def test_weather_request_uses_configured_timeout(self):
        response = MagicMock()
        response.__enter__.return_value = io.BytesIO(b'{"results": []}')
        with patch("Recommendation.weather.urlopen", return_value=response) as urlopen:
            _fetch_json("https://api.open-meteo.com/v1/forecast", {})
        self.assertEqual(urlopen.call_args.kwargs["timeout"], timeouts.WEATHER_TIMEOUT)


class PhotoUrlTests(unittest.TestCase):
    def test_one_request_per_bucket_and_failures_leave_photo_empty(self):
        ids = [str(uuid4()) for _ in range(4)]
        rows = [
            {"id": ids[0], "image_bucket": "a", "image_path": "u/1.jpg"},
            {"id": ids[1], "image_bucket": "a", "image_path": "u/2.jpg"},
            {"id": ids[2], "image_bucket": "b", "image_path": "u/3.jpg"},
            {"id": ids[3], "image_bucket": None, "image_path": None},
        ]
        buckets = {"a": Mock(), "b": Mock()}
        buckets["a"].create_signed_urls.return_value = [
            {"path": "u/1.jpg", "signedURL": "https://signed/1", "error": None},
            {"path": "u/2.jpg", "signedURL": None, "error": "Object not found"},
        ]
        buckets["b"].create_signed_urls.side_effect = TimeoutError()
        db = Mock()
        db.storage.from_.side_effect = buckets.__getitem__
        with self.assertLogs(level="WARNING") as logs:
            photos = _signed_photo_urls(db, rows)
        self.assertEqual(photos, {ids[0]: "https://signed/1"})
        buckets["a"].create_signed_urls.assert_called_once_with(["u/1.jpg", "u/2.jpg"], 600)
        self.assertIn("TimeoutError", logs.output[0])

    def test_save_recommendation_succeeds_when_storage_fails(self):
        item = ClothingItem(id=uuid4(), name="셔츠", category="top")
        db = MagicMock()
        db.table.return_value.select.return_value.eq.return_value.in_.return_value.execute.return_value.data = [
            {"id": str(item.id), "image_bucket": "a", "image_path": "u/1.jpg"}
        ]
        db.storage.from_.return_value.create_signed_urls.side_effect = TimeoutError()
        state = {
            "user_id": uuid4(),
            "outfits": [Outfit(id=uuid4(), items=[item], summary="셔츠 · 평균 유사도 80.0%")],
        }
        with (
            patch("Recommendation.nodes.get_supabase_client", return_value=db) as factory,
            self.assertLogs(level="WARNING"),
        ):
            response = save_recommendation(state)["response"]
        self.assertEqual(factory.call_args.kwargs, {"timeout": timeouts.SUPABASE_TIMEOUT})
        self.assertIsNone(response.outfits[0].items[0].photo_url)


if __name__ == "__main__":
    unittest.main()
