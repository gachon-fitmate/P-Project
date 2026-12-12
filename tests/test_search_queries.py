import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from Recommendation.nodes import retrieve_candidates, save_recommendation
from Recommendation.schemas import BottomSpec, OutfitPlan, TopSpec


class SearchQueryTests(unittest.TestCase):
    def test_actual_embedding_inputs_reach_response_even_without_matches(self):
        common = {"pattern": "무지", "garment_length": "보통", "description": "단정한 면 소재"}
        top = TopSpec(clothing_type="셔츠", colors=["흰색"], sleeve_length="긴소매", **common)
        bottom = BottomSpec(
            clothing_type="슬랙스", colors=["남색"], sleeve_length="해당 없음", **common
        )
        state = {
            "user_id": uuid4(),
            "outfit_plan": OutfitPlan(top=top, bottom=bottom, outer=None, reason="출근"),
            "outfits": [],
        }
        collection = Mock()
        collection.metadata = {
            "embedding_model": "test",
            "embedding_dimensions": 3,
            "hnsw:space": "cosine",
        }
        collection.query.return_value = {"ids": [[]], "distances": [[]]}
        ai = Mock()
        ai.embeddings.create.return_value.data = [
            SimpleNamespace(index=i, embedding=[0, 0, 1]) for i in range(2)
        ]
        with (
            patch("Recommendation.nodes.get_chroma_client") as chroma,
            patch("Recommendation.nodes.OpenAI") as factory,
        ):
            chroma.return_value.get_collection.return_value = collection
            factory.return_value.__enter__.return_value = ai
            state.update(retrieve_candidates(state))
        self.assertEqual(
            state["search_queries"],
            {
                "top": "셔츠. 흰색. 무지. 긴소매. 보통. 단정한 면 소재",
                "bottom": "슬랙스. 남색. 무지. 보통. 단정한 면 소재",
            },
        )
        self.assertEqual(
            ai.embeddings.create.call_args.kwargs["input"], list(state["search_queries"].values())
        )
        with patch("Recommendation.nodes.get_supabase_client"):
            response = save_recommendation(state)["response"].model_dump(mode="json")
        self.assertEqual(response["search_queries"], state["search_queries"])
        self.assertEqual(response["outfits"], [])


class OutfitSummaryTests(unittest.TestCase):
    def test_each_outfit_gets_its_own_summary_and_reason_is_shared_once(self):
        from Recommendation.nodes import _clothing_item, select_outfits

        def item(name, category, color, kind):
            return _clothing_item(
                {
                    "id": str(uuid4()),
                    "name": name,
                    "category": category,
                    "color": color,
                    "attributes": {"clothing_type": kind},
                }
            )

        shirt = item("top-01", "top", "흰색, 하늘색", "셔츠")
        black = item("bottom-01", "bottom", "검정", "슬랙스")
        other = item("bottom-02", "bottom", "기타", "기타")
        common = {"pattern": "무지", "garment_length": "보통", "description": "단정한"}
        plan = OutfitPlan(
            top=TopSpec(clothing_type="셔츠", colors=["흰색"], sleeve_length="긴소매", **common),
            bottom=BottomSpec(
                clothing_type="슬랙스", colors=["검정"], sleeve_length="해당 없음", **common
            ),
            outer=None,
            reason="출근에 맞는 단정한 코디",
        )
        state = {
            "user_id": uuid4(),
            "outfit_plan": plan,
            "candidates": [
                {"item": shirt, "similarity": 0.9},
                {"item": black, "similarity": 0.8},
                {"item": other, "similarity": 0.6},
            ],
        }
        state.update(select_outfits(state))
        self.assertEqual(
            [outfit.summary for outfit in state["outfits"]],
            [
                # 유사도는 순서에만 쓰고 요약 문장에는 넣지 않는다.
                "흰색 셔츠 + 검정 슬랙스",
                # 세부 종류와 색이 '기타'면 옷 이름으로 표시한다.
                "흰색 셔츠 + bottom-02",
            ],
        )
        with patch("Recommendation.nodes.get_supabase_client"):
            response = save_recommendation(state)["response"].model_dump(mode="json")
        self.assertEqual(response["reason"], "출근에 맞는 단정한 코디")
        self.assertTrue(all("reason" not in outfit for outfit in response["outfits"]))
