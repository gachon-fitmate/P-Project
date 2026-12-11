import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from pydantic import ValidationError

from Recommendation.nodes import _clothing_item, generate_plan, save_recommendation, select_outfits
from Recommendation.outfit_plan import generate_outfit_plan
from Recommendation.prompts import OUTFIT_PLAN_PROMPT
from Recommendation.schemas import (
    MAX_RETRIES,
    OutfitPlan,
    RecommendationRequest,
    plan_signature,
)
from Recommendation.weather import WeatherInfo


def spec(kind, color, sleeve="긴소매", description="단정한"):
    return {
        "clothing_type": kind,
        "colors": [color],
        "pattern": "무지",
        "sleeve_length": sleeve,
        "garment_length": "보통",
        "description": description,
    }


def plan(top="셔츠", bottom="슬랙스", color="흰색", description="단정한"):
    return OutfitPlan.model_validate(
        {
            "top": spec(top, color, description=description),
            "bottom": spec(bottom, "회색", sleeve="해당 없음"),
            "outer": None,
            "reason": "출근",
        }
    )


def item(name, category):
    return _clothing_item({"id": str(uuid4()), "name": name, "category": category})


class RetryRequestTests(unittest.TestCase):
    def test_request_accepts_up_to_max_retries_previous_attempts(self):
        attempt = {"plan": plan().model_dump(), "outfits": [[str(uuid4()), str(uuid4())]]}
        request = RecommendationRequest.model_validate(
            {"query": "출근 코디", "previous_attempts": [attempt] * MAX_RETRIES}
        )
        self.assertEqual(len(request.previous_attempts), 3)
        with self.assertRaises(ValidationError):
            RecommendationRequest.model_validate(
                {"query": "출근 코디", "previous_attempts": [attempt] * (MAX_RETRIES + 1)}
            )

    def test_request_rejects_out_of_spec_or_oversized_previous_plans(self):
        bad_color = plan().model_dump()
        bad_color["top"]["colors"] = ["네이비"]
        long_text = plan(description="가" * 501).model_dump()
        for bad in (bad_color, long_text):
            with self.subTest(), self.assertRaises(ValidationError):
                RecommendationRequest.model_validate(
                    {"query": "출근", "previous_attempts": [{"plan": bad}]}
                )

    def test_signature_ignores_description_and_reason_only(self):
        self.assertEqual(plan_signature(plan()), plan_signature(plan(description="다른 설명")))
        self.assertNotEqual(plan_signature(plan()), plan_signature(plan(color="검정")))


class RetryPromptTests(unittest.TestCase):
    def test_prompt_forbids_identical_outfits_but_allows_overlap(self):
        self.assertIn(
            "previous_plans 중 어느 것과도 완전히 같은 코디를 내지 않는다", OUTFIT_PLAN_PROMPT
        )
        self.assertIn("옷 일부는 이전 추천과 겹쳐도 되지만", OUTFIT_PLAN_PROMPT)
        self.assertIn("repeated_previous", OUTFIT_PLAN_PROMPT)

    def test_previous_plans_reach_the_model_input_without_reason(self):
        ai = Mock()
        ai.responses.parse.return_value = SimpleNamespace(status="completed", output_parsed=plan())
        generate_outfit_plan(
            "출근 코디",
            WeatherInfo.model_construct(),
            client=ai,
            model="test",
            previous_plans=[plan()],
            repeated_previous=True,
        )
        sent = json.loads(ai.responses.parse.call_args.kwargs["input"])
        self.assertEqual(sent["previous_plans"][0]["top"]["clothing_type"], "셔츠")
        self.assertNotIn("reason", sent["previous_plans"][0])
        self.assertTrue(sent["repeated_previous"])

    def test_first_request_sends_no_previous_fields(self):
        ai = Mock()
        ai.responses.parse.return_value = SimpleNamespace(status="completed", output_parsed=plan())
        generate_outfit_plan("출근", WeatherInfo.model_construct(), client=ai, model="test")
        sent = json.loads(ai.responses.parse.call_args.kwargs["input"])
        self.assertNotIn("previous_plans", sent)
        self.assertNotIn("repeated_previous", sent)


class GeneratePlanNodeTests(unittest.TestCase):
    def state(self, *previous):
        return {
            "user_id": uuid4(),
            "query": "출근",
            "weather": WeatherInfo.model_construct(),
            "intent": "출근",
            "previous_attempts": [{"plan": p.model_dump(), "outfits": []} for p in previous],
        }

    def test_identical_plan_is_asked_once_more_with_repeated_flag(self):
        with patch(
            "Recommendation.nodes.generate_outfit_plan", side_effect=[plan(), plan(color="검정")]
        ) as ask:
            result = generate_plan(self.state(plan()))
        self.assertEqual(ask.call_count, 2)
        self.assertEqual(
            [call.kwargs["repeated_previous"] for call in ask.call_args_list], [False, True]
        )
        self.assertEqual(result["outfit_plan"].top.colors, ["검정"])

    def test_partly_overlapping_plan_is_accepted_without_retry(self):
        overlap = plan(color="검정")  # 하의는 같고 상의 색만 다르다
        with patch("Recommendation.nodes.generate_outfit_plan", return_value=overlap) as ask:
            result = generate_plan(self.state(plan()))
        self.assertEqual(ask.call_count, 1)
        self.assertIs(result["outfit_plan"], overlap)

    def test_first_request_has_no_retry(self):
        with patch("Recommendation.nodes.generate_outfit_plan", return_value=plan()) as ask:
            generate_plan(self.state())
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(ask.call_args.kwargs["previous_plans"], [])


class SelectOutfitTests(unittest.TestCase):
    def test_only_exactly_repeated_combinations_are_removed(self):
        shirt, knit = item("top-01", "top"), item("top-02", "top")
        slacks, jeans = item("bottom-01", "bottom"), item("bottom-02", "bottom")
        state = {
            "outfit_plan": plan(),
            "candidates": [
                {"item": shirt, "similarity": 0.9},
                {"item": knit, "similarity": 0.7},
                {"item": slacks, "similarity": 0.8},
                {"item": jeans, "similarity": 0.6},
            ],
            "previous_attempts": [
                {"plan": plan().model_dump(), "outfits": [[str(shirt.id), str(slacks.id)]]}
            ],
        }
        outfits = select_outfits(state)["outfits"]
        combos = [{i.id for i in outfit.items} for outfit in outfits]
        self.assertNotIn({shirt.id, slacks.id}, combos)  # 완전히 같은 조합은 빠진다
        self.assertIn({shirt.id, jeans.id}, combos)  # 셔츠가 겹쳐도 된다
        self.assertIn({knit.id, slacks.id}, combos)  # 슬랙스가 겹쳐도 된다

    def test_response_carries_plan_for_the_next_retry(self):
        state = {"user_id": uuid4(), "outfit_plan": plan(), "outfits": []}
        with patch("Recommendation.nodes.get_supabase_client"):
            response = save_recommendation(state)["response"].model_dump(mode="json")
        self.assertEqual(response["plan"]["top"]["clothing_type"], "셔츠")
        RecommendationRequest.model_validate(
            {"query": "출근", "previous_attempts": [{"plan": response["plan"], "outfits": []}]}
        )


if __name__ == "__main__":
    unittest.main()
