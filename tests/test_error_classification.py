import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

import httpx
import openai
from chromadb.errors import InternalError as ChromaInternalError
from chromadb.errors import NotFoundError as ChromaNotFoundError
from postgrest.exceptions import APIError as PostgrestAPIError
from storage3.exceptions import StorageApiError

from DataBase.Scripts.clients import ConfigurationError
from DataBase.ui import WardrobeHandler, WardrobeUser, get_wardrobe_user
from Recommendation.error_mapping import classify
from Recommendation.errors import (
    IntentAnalysisFailed,
    InvalidRecommendationLocation,
    OutfitPlanFailed,
    RecommendationConfigError,
    RecommendationError,
    RecommendationUnavailable,
    SelectedClothingNotFound,
    TransientServiceError,
)
from Recommendation.graph import _STEPS, recommend
from Recommendation.nodes import fetch_weather, request_reentry
from Recommendation.outfit_plan import generate_outfit_plan
from Recommendation.schemas import RecommendationRequest
from Recommendation.weather import WeatherInfo, WeatherLookupError, _fetch_json

_REQUEST = httpx.Request("POST", "https://api.openai.test/v1/responses")


def _openai_status(cls, status):
    return cls("error", response=httpx.Response(status, request=_REQUEST), body=None)


class ErrorAttributeTests(unittest.TestCase):
    def test_retry_and_alert_flags(self):
        cases = [
            (SelectedClothingNotFound, "never", False),
            (InvalidRecommendationLocation, "never", False),
            (RecommendationUnavailable, "never", True),
            (RecommendationConfigError, "never", True),
            (TransientServiceError, "transient", True),
            (IntentAnalysisFailed, "once", True),
            (OutfitPlanFailed, "once", True),
        ]
        for cls, retry, alert in cases:
            with self.subTest(cls=cls.__name__):
                self.assertEqual(cls.retry, retry)
                self.assertEqual(cls.alert, alert)

    def test_new_errors_keep_existing_handlers_working(self):
        self.assertTrue(issubclass(TransientServiceError, RecommendationUnavailable))
        self.assertTrue(issubclass(RecommendationConfigError, RecommendationUnavailable))
        self.assertTrue(issubclass(OutfitPlanFailed, RuntimeError))
        self.assertTrue(issubclass(ConfigurationError, ValueError))
        self.assertEqual(TransientServiceError("x", service="openai").service, "openai")
        self.assertIsNone(RecommendationUnavailable("x").service)


class ClassifyTests(unittest.TestCase):
    def assertClassified(self, exc, cls, service):
        result = classify(exc)
        self.assertIs(type(result), cls, f"{exc!r} -> {result!r}")
        self.assertEqual(result.service, service)

    def test_openai(self):
        cases = [
            (openai.APIConnectionError(request=_REQUEST), TransientServiceError),
            (openai.APITimeoutError(_REQUEST), TransientServiceError),
            (_openai_status(openai.RateLimitError, 429), TransientServiceError),
            (_openai_status(openai.InternalServerError, 503), TransientServiceError),
            (_openai_status(openai.APIStatusError, 408), TransientServiceError),
            (_openai_status(openai.ConflictError, 409), TransientServiceError),
            (_openai_status(openai.AuthenticationError, 401), RecommendationConfigError),
            (_openai_status(openai.PermissionDeniedError, 403), RecommendationConfigError),
            (_openai_status(openai.BadRequestError, 400), RecommendationConfigError),
            (_openai_status(openai.NotFoundError, 404), RecommendationConfigError),
            (
                openai.LengthFinishReasonError(completion=SimpleNamespace(usage=None)),
                IntentAnalysisFailed,
            ),
        ]
        for exc, cls in cases:
            with self.subTest(exc=type(exc).__name__):
                self.assertClassified(exc, cls, "openai")

    def test_supabase(self):
        cases = [
            (PostgrestAPIError({"code": "503", "message": "down"}), TransientServiceError),
            (PostgrestAPIError({"code": "429", "message": "slow"}), TransientServiceError),
            (PostgrestAPIError({"code": "401", "message": "auth"}), RecommendationConfigError),
            (PostgrestAPIError({"code": "42501", "message": "rls"}), RecommendationConfigError),
            (PostgrestAPIError({"code": "PGRST301", "message": "jwt"}), RecommendationConfigError),
            (PostgrestAPIError({"code": "23505", "message": "dup"}), RecommendationUnavailable),
            (StorageApiError("down", "InternalError", 503), TransientServiceError),
            (StorageApiError("missing", "NotFound", "404"), RecommendationUnavailable),
            (httpx.ConnectTimeout("timeout"), TransientServiceError),
            (httpx.ConnectError("refused"), TransientServiceError),
            (httpx.RemoteProtocolError("closed"), TransientServiceError),
        ]
        for exc, cls in cases:
            with self.subTest(exc=repr(exc)):
                self.assertClassified(exc, cls, "supabase")

    def test_chroma_config_and_weather(self):
        self.assertClassified(ChromaNotFoundError("missing"), RecommendationConfigError, "chroma")
        self.assertClassified(ChromaInternalError("broken"), RecommendationUnavailable, "chroma")
        self.assertClassified(
            ConfigurationError("Set SUPABASE_KEY"), RecommendationConfigError, "config"
        )
        self.assertClassified(
            WeatherLookupError("down", retryable=True), TransientServiceError, "weather"
        )
        self.assertClassified(WeatherLookupError("bad"), RecommendationUnavailable, "weather")

    def test_messages_do_not_include_response_body(self):
        exc = PostgrestAPIError({"code": "503", "message": "secret-row-content"})
        self.assertNotIn("secret-row-content", str(classify(exc)))

    def test_recommendation_errors_and_unknown_errors_pass_through(self):
        for exc in (SelectedClothingNotFound("x"), RuntimeError("x"), KeyError("x")):
            with self.subTest(exc=repr(exc)):
                self.assertIs(classify(exc), exc)


class WeatherRetryableTests(unittest.TestCase):
    def fetch_error(self, side_effect):
        with patch("Recommendation.weather.urlopen", side_effect=side_effect):
            with self.assertRaises(WeatherLookupError) as caught:
                _fetch_json("https://api.open-meteo.com/v1/forecast", {})
        return caught.exception

    def test_retryable_flags(self):
        def http(code):
            return HTTPError("https://x", code, "error", {}, io.BytesIO())

        cases = [
            (http(503), True),
            (http(500), True),
            (http(429), True),
            (http(404), False),
            (http(400), False),
            (URLError("down"), True),
            (TimeoutError(), True),
        ]
        for side_effect, retryable in cases:
            with self.subTest(error=repr(side_effect)):
                self.assertEqual(self.fetch_error(side_effect).retryable, retryable)
            if isinstance(side_effect, HTTPError):
                side_effect.close()

    def test_fetch_weather_node_maps_retryable(self):
        state = {"location": "서울"}
        for retryable, cls in ((True, TransientServiceError), (False, RecommendationUnavailable)):
            error = WeatherLookupError("down", retryable=retryable)
            with patch("Recommendation.nodes.get_weather", side_effect=error):
                with self.assertRaises(RecommendationError) as caught:
                    fetch_weather(state)
            self.assertIs(type(caught.exception), cls)
            self.assertEqual(caught.exception.service, "weather")
            self.assertIs(caught.exception.__cause__, error)


class OutfitPlanFailureTests(unittest.TestCase):
    def test_incomplete_response_raises_outfit_plan_failed(self):
        client = Mock()
        client.responses.parse.return_value = SimpleNamespace(
            status="incomplete", output_parsed=None
        )
        with self.assertRaises(OutfitPlanFailed):
            generate_outfit_plan("출근 코디", WeatherInfo(temperature_c=10), client=client)


class RecommendClassificationTests(unittest.TestCase):
    def test_graph_translates_external_errors_and_keeps_cause(self):
        original = _openai_status(openai.RateLimitError, 429)
        nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
        nodes.update(
            review_intent=Mock(side_effect=original),
            request_reentry=request_reentry,
        )
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            with self.assertRaises(TransientServiceError) as caught:
                recommend(SimpleNamespace(id=uuid4()), RecommendationRequest(query="출근 코디"))
        self.assertEqual(caught.exception.service, "openai")
        self.assertIs(caught.exception.__cause__, original)


class UIConfigurationErrorTests(unittest.TestCase):
    def post(self):
        handler = object.__new__(WardrobeHandler)
        body = json.dumps({"query": "출근 코디"}).encode()
        handler.headers = {"Host": "localhost:8501", "Content-Length": str(len(body))}
        handler.path = "/api/outfit"
        handler.rfile = io.BytesIO(body)
        handler._send = Mock()
        handler.do_POST()
        status, data, _ = handler._send.call_args.args
        return status, json.loads(data)

    def test_missing_settings_return_503_without_env_names(self):
        error = ConfigurationError("Set SUPABASE_KEY in the project .env or process environment.")
        with (
            patch("DataBase.ui.get_wardrobe_user", side_effect=error),
            patch("DataBase.ui.recommend") as graph,
            self.assertLogs(level="ERROR"),
        ):
            status, data = self.post()
        self.assertEqual(status, 503)
        self.assertNotIn("SUPABASE_KEY", data["error"])
        graph.assert_not_called()

    def test_missing_owner_is_configuration_error(self):
        for owner in ("", "not-a-uuid"):
            with (
                patch.dict(os.environ, {"IMPORT_USER_ID": owner}),
                patch("DataBase.ui.get_supabase_client"),
            ):
                with self.assertRaises(ConfigurationError):
                    get_wardrobe_user()

    def test_clothes_listing_returns_503_on_configuration_error(self):
        handler = object.__new__(WardrobeHandler)
        handler.headers = {"Host": "localhost:8501"}
        handler.path = "/api/clothes"
        handler._send = Mock()
        with (
            patch.dict(os.environ, {"ALLOWED_HOSTS": "localhost"}),
            patch("DataBase.ui.load_clothes", side_effect=ConfigurationError("Set SUPABASE_URL")),
            self.assertLogs(level="ERROR"),
        ):
            handler.do_GET()
        status, data, _ = handler._send.call_args.args
        self.assertEqual(status, 503)
        self.assertNotIn("SUPABASE_URL", json.loads(data)["error"])

    def test_recommendation_errors_keep_status_codes(self):
        cases = [
            (TransientServiceError("x", service="openai"), 503),
            (RecommendationConfigError("x", service="openai"), 503),
            (OutfitPlanFailed("x"), 503),
            (SelectedClothingNotFound("x"), 404),
            (InvalidRecommendationLocation("x"), 400),
        ]
        for error, expected in cases:
            with (
                self.subTest(error=type(error).__name__),
                patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
                patch("DataBase.ui.recommend", side_effect=error),
                self.assertLogs("Recommendation.failure", level="INFO"),
            ):
                status, _ = self.post()
            self.assertEqual(status, expected)


if __name__ == "__main__":
    unittest.main()
