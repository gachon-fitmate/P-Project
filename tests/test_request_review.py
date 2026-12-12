import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from Recommendation.errors import IntentAnalysisFailed
from Recommendation.graph import _STEPS, recommend
from Recommendation.nodes import request_reentry
from Recommendation.request_review import review_request_intent
from Recommendation.schemas import RecommendationRequest, RequestIntentReview


class RequestReviewTests(unittest.TestCase):
    def test_unrelated_input_skips_all_services_even_with_selected_clothing(self):
        for selected in (None, uuid4()):
            services = {
                name: Mock(side_effect=AssertionError("Must not run"))
                for name in (*_STEPS, "load_selected_clothing")
            }
            nodes = {
                **services,
                "review_intent": lambda state: {"is_outfit_request": False},
                "request_reentry": request_reentry,
            }
            with patch("Recommendation.nodes.recommendation_nodes", nodes):
                result = recommend(
                    SimpleNamespace(id=uuid4()),
                    RecommendationRequest(
                        query="안녕", selected_clothing_ids=[selected] if selected else []
                    ),
                )
            self.assertEqual(result.status, "needs_clarification")
            self.assertIn("다시 입력", result.message)
            for service in services.values():
                service.assert_not_called()

    def test_classifier_uses_structured_result(self):
        for allowed in (True, False):
            with patch("Recommendation.request_review.OpenAI") as client:
                parse = client.return_value.__enter__.return_value.responses.parse
                parse.return_value = SimpleNamespace(
                    status="completed",
                    output_parsed=RequestIntentReview(
                        is_outfit_request=allowed, day_offset=None, time_of_day=None
                    ),
                )
                result = review_request_intent("오늘 뭐 입지?")
                self.assertEqual(result.is_outfit_request, allowed)
                self.assertIs(parse.call_args.kwargs["text_format"], RequestIntentReview)

    def test_incomplete_or_refused_classification_does_not_approve_request(self):
        for status, parsed in (
            (
                "incomplete",
                RequestIntentReview(is_outfit_request=True, day_offset=None, time_of_day=None),
            ),
            ("completed", None),
        ):
            with patch("Recommendation.request_review.OpenAI") as client:
                client.return_value.__enter__.return_value.responses.parse.return_value = (
                    SimpleNamespace(status=status, output_parsed=parsed)
                )
                with self.assertRaises(IntentAnalysisFailed):
                    review_request_intent("입력")


if __name__ == "__main__":
    unittest.main()
