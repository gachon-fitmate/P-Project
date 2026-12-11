import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from DataBase.Scripts.clients import ConfigurationError
from DataBase.ui import WardrobeHandler, WardrobeUser
from Recommendation.errors import (
    InvalidRecommendationLocation,
    SelectedClothingNotFound,
    TransientServiceError,
)
from Recommendation.failure import (
    attach_context,
    build_report,
    report_failure,
    set_alert_handler,
)
from Recommendation.graph import _STEPS, recommend
from Recommendation.nodes import request_reentry
from Recommendation.schemas import RecommendationRequest, RecommendationResponse

_TRACE_ID = "a" * 32


class BuildReportTests(unittest.TestCase):
    def test_report_fields_and_fingerprint(self):
        error = TransientServiceError("Open-Meteo 연결 실패", service="weather")
        attach_context(error, node="fetch_weather", trace_id=_TRACE_ID)
        report = build_report(error, status=503, endpoint="/api/outfit")
        self.assertEqual(
            (report.node, report.error_type, report.service, report.trace_id, report.alert),
            ("fetch_weather", "TransientServiceError", "weather", _TRACE_ID, True),
        )
        self.assertEqual(report.message, "Open-Meteo 연결 실패")
        self.assertEqual(
            report.fingerprint, "/api/outfit|fetch_weather|TransientServiceError|weather"
        )
        self.assertEqual(report.as_dict()["status"], 503)

    def test_disabled_tracing_has_no_trace_id(self):
        error = KeyError("x")
        attach_context(error, node="select_outfits", trace_id="0" * 32)
        self.assertIsNone(build_report(error, status=502, endpoint="/api/outfit").trace_id)

    def test_alert_targets(self):
        cases = [
            (SelectedClothingNotFound("없음"), False, None),
            (InvalidRecommendationLocation("지역 없음"), False, None),
            (TransientServiceError("x", service="supabase"), True, "supabase"),
            (ConfigurationError("Set SUPABASE_KEY"), True, "config"),
            (KeyError("temperature"), True, None),
        ]
        for error, alert, service in cases:
            with self.subTest(error=type(error).__name__):
                report = build_report(error, status=500, endpoint="/api/outfit")
                self.assertEqual((report.alert, report.service), (alert, service))

    def test_message_is_redacted_and_truncated(self):
        report = build_report(
            RuntimeError("Authorization: Bearer abc.def " + "x" * 400),
            status=502,
            endpoint="/api/outfit",
        )
        self.assertNotIn("abc.def", report.message)
        self.assertLessEqual(len(report.message), 301)


class ReportFailureTests(unittest.TestCase):
    def setUp(self):
        self.handler = Mock()
        set_alert_handler(self.handler)
        self.addCleanup(set_alert_handler, None)

    def test_user_errors_are_logged_as_info_without_alert(self):
        with self.assertLogs("Recommendation.failure", level="INFO") as logs:
            report = report_failure(SelectedClothingNotFound("없음"), status=404, endpoint="/x")
        self.assertFalse(report.alert)
        self.assertEqual(logs.records[0].levelname, "INFO")
        self.handler.assert_not_called()

    def test_alert_errors_are_logged_and_sent_to_handler(self):
        error = TransientServiceError("x", service="weather")
        with self.assertLogs("Recommendation.failure", level="ERROR") as logs:
            report = report_failure(error, status=503, endpoint="/api/outfit")
        self.handler.assert_called_once_with(report)
        self.assertIsNone(logs.records[0].exc_info)  # 예상한 오류는 traceback 없이

    def test_unexpected_errors_keep_traceback(self):
        try:
            raise KeyError("temperature")
        except KeyError as error:
            with self.assertLogs("Recommendation.failure", level="ERROR") as logs:
                report_failure(error, status=502, endpoint="/api/outfit")
        self.assertIsNotNone(logs.records[0].exc_info)
        self.handler.assert_called_once()

    def test_handler_or_report_errors_do_not_escape(self):
        self.handler.side_effect = RuntimeError("smtp down")
        with self.assertLogs("Recommendation.failure", level="ERROR") as logs:
            self.assertIsNotNone(report_failure(KeyError("x"), status=502, endpoint="/x"))
        self.assertTrue(any("알림 처리 실패" in line for line in logs.output))
        with (
            patch("Recommendation.failure.build_report", side_effect=ValueError("bug")),
            self.assertLogs("Recommendation.failure", level="ERROR"),
        ):
            self.assertIsNone(report_failure(KeyError("x"), status=502, endpoint="/x"))


class GraphContextTests(unittest.TestCase):
    def run_failing(self, error):
        nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
        nodes.update(
            review_intent=lambda state: {"is_outfit_request": True},
            request_reentry=request_reentry,
            select_outfits=Mock(side_effect=error),
        )
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            with self.assertRaises(type(error)) as caught:
                recommend(WardrobeUser(uuid4()), RecommendationRequest(query="출근 코디"))
        return build_report(caught.exception, status=502, endpoint="/api/outfit")

    def test_failed_node_is_attached_to_classified_and_unclassified_errors(self):
        for error in (TransientServiceError("x", service="chroma"), KeyError("temperature")):
            with self.subTest(error=type(error).__name__):
                report = self.run_failing(error)
                self.assertEqual(report.node, "select_outfits")
                self.assertIsNone(report.trace_id)  # 테스트에서는 추적이 꺼져 있다


class UIReportTests(unittest.TestCase):
    def setUp(self):
        self.handler = Mock()
        set_alert_handler(self.handler)
        self.addCleanup(set_alert_handler, None)

    def post(self, error):
        handler = object.__new__(WardrobeHandler)
        body = json.dumps({"query": "출근 코디"}).encode()
        handler.headers = {"Host": "localhost:8501", "Content-Length": str(len(body))}
        handler.path = "/api/outfit"
        handler.rfile = io.BytesIO(body)
        handler._send = Mock()
        with (
            patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
            patch("DataBase.ui.recommend", side_effect=error),
            self.assertLogs("Recommendation.failure", level="INFO"),
        ):
            handler.do_POST()
        return handler._send.call_args.args[0]

    def test_outfit_failures_are_reported_once(self):
        cases = [
            (TransientServiceError("x", service="weather"), 503, True),
            (ConfigurationError("Set SUPABASE_KEY"), 503, True),
            (KeyError("temperature"), 502, True),
            (SelectedClothingNotFound("없음"), 404, False),
        ]
        for error, status, alerted in cases:
            with self.subTest(error=type(error).__name__):
                self.handler.reset_mock()
                self.assertEqual(self.post(error), status)
                self.assertEqual(self.handler.call_count, 1 if alerted else 0)
                if alerted:
                    report = self.handler.call_args.args[0]
                    self.assertEqual((report.endpoint, report.status), ("/api/outfit", status))

    def test_successful_requests_are_not_reported(self):
        handler = object.__new__(WardrobeHandler)
        body = json.dumps({"query": "출근 코디"}).encode()
        handler.headers = {"Host": "localhost:8501", "Content-Length": str(len(body))}
        handler.path = "/api/outfit"
        handler.rfile = io.BytesIO(body)
        handler._send = Mock()
        response = RecommendationResponse(recommendation_id=uuid4(), outfits=[])
        with (
            patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
            patch("DataBase.ui.recommend", return_value=response),
            patch("DataBase.ui.report_failure") as report,
        ):
            handler.do_POST()
        self.assertEqual(handler._send.call_args.args[0], 200)
        report.assert_not_called()

    def test_clothes_failure_is_reported(self):
        handler = object.__new__(WardrobeHandler)
        handler.headers = {"Host": "localhost:8501"}
        handler.path = "/api/clothes"
        handler._send = Mock()
        with (
            patch.dict(os.environ, {"ALLOWED_HOSTS": "localhost"}),
            patch("DataBase.ui.load_clothes", side_effect=TimeoutError()),
            self.assertLogs("Recommendation.failure", level="ERROR"),
        ):
            handler.do_GET()
        self.assertEqual(handler._send.call_args.args[0], 502)
        report = self.handler.call_args.args[0]
        self.assertEqual((report.endpoint, report.error_type), ("/api/clothes", "TimeoutError"))


if __name__ == "__main__":
    unittest.main()
