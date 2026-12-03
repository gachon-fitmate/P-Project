import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from Recommendation.nodes import retrieve_candidates, save_recommendation
from Recommendation.schemas import GarmentSpec, OutfitPlan


class SearchQueryTests(unittest.TestCase):
    def test_actual_embedding_inputs_reach_response_even_without_matches(self):
        spec = GarmentSpec(clothing_type="셔츠", style="단정한", details=["면 소재"])
        state = {
            "user_id": uuid4(),
            "outfit_plan": OutfitPlan(top=spec, bottom=spec, outer=None, reason="출근"),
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
            {"top": "셔츠. 단정한. 면 소재", "bottom": "셔츠. 단정한. 면 소재"},
        )
        self.assertEqual(
            ai.embeddings.create.call_args.kwargs["input"], list(state["search_queries"].values())
        )
        with patch("Recommendation.nodes.get_supabase_client"):
            response = save_recommendation(state)["response"].model_dump(mode="json")
        self.assertEqual(response["search_queries"], state["search_queries"])
        self.assertEqual(response["outfits"], [])
