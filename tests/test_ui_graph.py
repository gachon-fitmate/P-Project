import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from DataBase.ui import WardrobeHandler, WardrobeUser, get_wardrobe_user
from Recommendation.graph import _STEPS
from Recommendation.nodes import request_reentry
from Recommendation.schemas import RecommendationResponse


class UIGraphTests(unittest.TestCase):
    def test_health_does_not_call_external_services(self):
        handler = object.__new__(WardrobeHandler)
        handler.headers = {"Host": "localhost:8501"}
        handler.path = "/healthz"
        handler._send = Mock()
        with (
            patch.dict(os.environ, {"ALLOWED_HOSTS": "localhost,127.0.0.1"}),
            patch("DataBase.ui.get_supabase_client") as db,
            patch("DataBase.ui.recommend") as recommend,
        ):
            handler.do_GET()
        self.assertEqual(handler._send.call_args.args[0], 200)
        self.assertEqual(json.loads(handler._send.call_args.args[1]), {"status": "ok"})
        db.assert_not_called()
        recommend.assert_not_called()

    def test_configured_host_and_https_origin(self):
        handler = object.__new__(WardrobeHandler)
        handler._send = Mock()
        settings = {
            "ALLOWED_HOSTS": "localhost,wardrobe.example.com",
            "ALLOWED_ORIGINS": "https://wardrobe.example.com",
        }
        with patch.dict(os.environ, settings):
            for host, origin, expected in [
                ("wardrobe.example.com", "https://wardrobe.example.com", True),
                ("wardrobe.example.com", "https://evil.example", False),
                ("evil.example", "https://wardrobe.example.com", False),
                ("wardrobe.example.com:bad", "https://wardrobe.example.com", False),
                ("wardrobe.example.com/path", "https://wardrobe.example.com", False),
            ]:
                with self.subTest(host=host, origin=origin):
                    handler.headers = {"Host": host, "Origin": origin}
                    self.assertEqual(handler._validate_access(check_origin=True), expected)

    def test_main_accepts_container_bind_options(self):
        from DataBase.ui import main

        with (
            patch("sys.argv", ["ui", "--host", "0.0.0.0", "--port", "8501"]),
            patch("DataBase.ui.ThreadingHTTPServer") as server,
            patch("DataBase.ui.install_email_alerts", return_value=None),
            patch("builtins.print"),
        ):
            main()
        server.assert_called_once_with(("0.0.0.0", 8501), WardrobeHandler)

    def test_stream_flushes_progress_before_result(self):
        handler = object.__new__(WardrobeHandler)
        body = json.dumps({"query": "출근 코디"}).encode()
        handler.headers = {
            "Host": "localhost:8501",
            "Content-Length": str(len(body)),
            "Accept": "application/x-ndjson",
        }
        handler.path = "/api/outfit"
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()

        def run(user, request, on_progress):
            on_progress({"type": "progress", "stage": "review", "status": "running"})
            self.assertIn(b"progress", handler.wfile.getvalue())
            return RecommendationResponse(recommendation_id=uuid4(), outfits=[])

        with (
            patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
            patch("DataBase.ui.recommend", side_effect=run),
        ):
            handler.do_POST()
        events = [json.loads(line) for line in handler.wfile.getvalue().splitlines()]
        self.assertEqual([event["type"] for event in events], ["progress", "result"])

    def test_progress_matches_real_graph_boundaries(self):
        from Recommendation.graph import recommend
        from Recommendation.schemas import RecommendationRequest

        events = []
        response = RecommendationResponse(recommendation_id=uuid4(), outfits=[])

        def review(state):
            self.assertEqual(
                events[-1], {"type": "progress", "stage": "review", "status": "running"}
            )
            return {"is_outfit_request": True}

        nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
        nodes.update(
            review_intent=review,
            request_reentry=request_reentry,
            save_recommendation=lambda state: {"response": response},
        )
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            result = recommend(
                WardrobeUser(uuid4()), RecommendationRequest(query="출근 코디"), events.append
            )
        self.assertIs(result, response)
        self.assertEqual(
            [(e["stage"], e["status"]) for e in events],
            [
                (stage, status)
                for stage in ("review", "weather", "plan", "combine")
                for status in ("running", "completed")
            ],
        )
        events.clear()
        nodes["fetch_weather"] = Mock(side_effect=RuntimeError("weather unavailable"))
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            with self.assertRaisesRegex(RuntimeError, "weather unavailable"):
                recommend(
                    WardrobeUser(uuid4()), RecommendationRequest(query="출근 코디"), events.append
                )
        self.assertEqual(events[-1], {"type": "progress", "stage": "weather", "status": "error"})
        self.assertFalse(any(e["stage"] == "plan" for e in events))
        events.clear()
        nodes["review_intent"] = lambda state: {"is_outfit_request": False}
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            result = recommend(
                WardrobeUser(uuid4()), RecommendationRequest(query="안녕"), events.append
            )
        self.assertEqual(result.status, "needs_clarification")
        self.assertTrue(all(e["stage"] == "review" for e in events))

    def request(self, payload):
        handler = object.__new__(WardrobeHandler)
        body = json.dumps(payload).encode()
        handler.headers = {"Host": "localhost:8501", "Content-Length": str(len(body))}
        handler.path = "/api/outfit"
        handler.rfile = io.BytesIO(body)
        handler._send = Mock()
        handler.do_POST()
        status, data, _ = handler._send.call_args.args
        return status, json.loads(data)

    def test_http_runs_graph_and_returns_serialized_outfits(self):
        user = WardrobeUser(uuid4())
        for selected in (None, str(uuid4())):
            visited = []
            response = RecommendationResponse(recommendation_id=uuid4(), outfits=[])

            def make_node(name):
                def run(state):
                    visited.append(name)
                    self.assertEqual(state["user_id"], user.id)
                    self.assertNotIn("access_token", state)
                    if name == "review_intent":
                        return {"is_outfit_request": True}
                    return {"response": response} if name == "save_recommendation" else {}

                return run

            nodes = {
                name: make_node(name)
                for name in (*_STEPS, "review_intent", "load_selected_clothing")
            }
            nodes["request_reentry"] = request_reentry
            with (
                patch("DataBase.ui.get_wardrobe_user", return_value=user),
                patch("Recommendation.nodes.recommendation_nodes", nodes),
            ):
                status, data = self.request(
                    {"query": "출근 코디", "selected_clothing_ids": [selected] if selected else []}
                )
            self.assertEqual(status, 200)
            self.assertEqual(data, response.model_dump(mode="json"))
            self.assertEqual(
                visited,
                ["review_intent"] + (["load_selected_clothing"] if selected else []) + list(_STEPS),
            )

    def test_clarification_exits_graph_before_services(self):
        nodes = {
            name: Mock(side_effect=AssertionError("Must not run"))
            for name in (*_STEPS, "load_selected_clothing")
        }
        nodes.update(
            review_intent=lambda state: {"is_outfit_request": False},
            request_reentry=request_reentry,
        )
        with (
            patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
            patch("Recommendation.nodes.recommendation_nodes", nodes),
        ):
            status, data = self.request({"query": "안녕"})
        self.assertEqual(status, 422)
        self.assertEqual(data["status"], "needs_clarification")
        self.assertIn("다시 입력", data["error"])

    def test_invalid_payload_and_missing_owner_do_not_run_graph(self):
        with patch("DataBase.ui.recommend") as graph:
            status, _ = self.request({"query": ""})
            self.assertEqual(status, 400)
            with patch("DataBase.ui.get_wardrobe_user", side_effect=ValueError("missing owner")):
                status, _ = self.request({"query": "코디 추천"})
            self.assertEqual(status, 400)
            graph.assert_not_called()

    def test_identity_comes_from_import_user_without_token(self):
        owner = uuid4()
        with (
            patch.dict(os.environ, {"SUPABASE_ACCESS_TOKEN": "", "IMPORT_USER_ID": str(owner)}),
            patch("DataBase.ui.get_supabase_client") as factory,
        ):
            user = get_wardrobe_user()
            self.assertEqual(user.id, owner)
            factory.return_value.auth.get_user.assert_not_called()

    def test_missing_or_invalid_owner_is_rejected(self):
        for owner in ("", "not-a-uuid"):
            with (
                patch.dict(os.environ, {"IMPORT_USER_ID": owner}),
                patch("DataBase.ui.get_supabase_client"),
            ):
                with self.assertRaises(ValueError):
                    get_wardrobe_user()


if __name__ == "__main__":
    unittest.main()
