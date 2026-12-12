import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from pydantic import SecretStr

from app_tracing import graph_config, redact


class TracingTests(unittest.TestCase):
    def test_nested_secrets_and_media_are_removed_without_mutation(self):
        source = {
            "access_token": "test-token",
            "nested": [
                {
                    "photo_url": "https://example.com/photo?token=private",
                    "secret": SecretStr("private"),
                    "query": "blue jacket",
                }
            ],
        }
        result = redact(source)
        self.assertNotIn("private", str(result))
        self.assertNotIn("test-token", str(result))
        self.assertEqual(result["nested"][0]["query"], "blue jacket")
        self.assertEqual(source["access_token"], "test-token")

    def test_serialized_payload_and_error_redaction(self):
        result = redact(json.dumps({"image_url": "data:image/png;base64,abc"}))
        self.assertNotIn("base64", result)
        self.assertNotIn("secret-token", redact("Authorization: Bearer secret-token"))

    def test_disabled_callbacks(self):
        self.assertNotIn("callbacks", graph_config())

    def test_both_backends_have_one_callback(self):
        from langchain_core.tracers.langchain import LangChainTracer

        client = Mock()
        with (
            patch("app_tracing.TRACING_ENABLED", True),
            patch("app_tracing.langsmith_client", client),
            patch("langfuse.langchain.CallbackHandler") as handler,
        ):
            callbacks = graph_config()["callbacks"]
        self.assertEqual(len(callbacks), 2)
        self.assertIs(callbacks[0], handler.return_value)
        self.assertIsInstance(callbacks[1], LangChainTracer)
        self.assertIs(callbacks[1].client, client)

    def test_openai_wrapper_uses_shared_masked_client(self):
        import app_tracing

        client = Mock()
        with (
            patch.object(app_tracing, "langsmith_client", client),
            patch.object(app_tracing, "LangfuseOpenAI") as factory,
            patch.object(app_tracing, "wrap_openai") as wrap,
        ):
            result = app_tracing.create_openai_client(timeout=30)
        factory.assert_called_once_with(timeout=30)
        wrap.assert_called_once_with(factory.return_value, tracing_extra={"client": client})
        self.assertIs(result, wrap.return_value)

    def test_graph_routes_and_response_preserved_with_tracing_disabled(self):
        from Recommendation.graph import _STEPS, recommend
        from Recommendation.schemas import RecommendationRequest, RecommendationResponse

        response = RecommendationResponse(recommendation_id=uuid4(), outfits=[])
        user = SimpleNamespace(id=uuid4())
        for selected in (None, uuid4()):
            visited = []

            def node(name):
                def run(state):
                    visited.append(name)
                    self.assertNotIn("access_token", state)
                    if name == "review_intent":
                        return {"is_outfit_request": True}
                    return {"response": response} if name == "save_recommendation" else {}

                return run

            nodes = {
                name: node(name)
                for name in (*_STEPS, "load_selected_clothing", "review_intent", "request_reentry")
            }
            with patch("Recommendation.nodes.recommendation_nodes", nodes):
                result = recommend(
                    user,
                    RecommendationRequest(
                        query="blue jacket", selected_clothing_ids=[selected] if selected else []
                    ),
                )
            self.assertIs(result, response)
            self.assertEqual(
                visited,
                ["review_intent"] + (["load_selected_clothing"] if selected else []) + list(_STEPS),
            )

    def test_graph_errors_are_not_swallowed(self):
        from Recommendation.graph import _STEPS, recommend
        from Recommendation.schemas import RecommendationRequest

        nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
        nodes["review_intent"] = lambda state: {"is_outfit_request": True}
        nodes["request_reentry"] = lambda state: {}

        def fail(state):
            raise RuntimeError("synthetic failure")

        nodes["fetch_weather"] = fail
        with patch("Recommendation.nodes.recommendation_nodes", nodes):
            with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                recommend(SimpleNamespace(id=uuid4()), RecommendationRequest(query="blue jacket"))


if __name__ == "__main__":
    unittest.main()
