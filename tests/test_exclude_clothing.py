"""'이 옷 빼기'로 고른 옷을 추천 후보에서 빼는 흐름을 검사한다."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from pydantic import ValidationError

from Recommendation.nodes import retrieve_candidates
from Recommendation.schemas import (
    MAX_EXCLUDED,
    BottomSpec,
    OutfitPlan,
    RecommendationRequest,
    TopSpec,
)


def _plan():
    top = TopSpec(
        clothing_type="셔츠",
        colors=["흰색"],
        pattern="무지",
        sleeve_length="긴소매",
        garment_length="보통",
        description="단정한",
    )
    bottom = BottomSpec(
        clothing_type="슬랙스",
        colors=["회색"],
        pattern="무지",
        sleeve_length="해당 없음",
        garment_length="긺",
        description="단정한",
    )
    return OutfitPlan(top=top, bottom=bottom, outer=None, reason="출근")


class ExcludedRequestTests(unittest.TestCase):
    def test_default_is_empty_and_duplicates_are_removed(self):
        self.assertEqual(RecommendationRequest(query="출근").excluded_clothing_ids, [])
        item = uuid4()
        request = RecommendationRequest(query="출근", excluded_clothing_ids=[item, item])
        self.assertEqual(request.excluded_clothing_ids, [item])

    def test_limit_and_format(self):
        with self.assertRaises(ValidationError):
            RecommendationRequest(
                query="출근", excluded_clothing_ids=[uuid4() for _ in range(MAX_EXCLUDED + 1)]
            )
        with self.assertRaises(ValidationError):
            RecommendationRequest(query="출근", excluded_clothing_ids=["not-a-uuid"])

    def test_selected_item_cannot_also_be_excluded(self):
        item = uuid4()
        with self.assertRaises(ValidationError) as caught:
            RecommendationRequest(
                query="출근", selected_clothing_ids=[item], excluded_clothing_ids=[item]
            )
        self.assertIn("동시에 뺄 수는 없습니다", str(caught.exception))


class ExcludedRetrievalTests(unittest.TestCase):
    def _retrieve(self, excluded, ids):
        collection = Mock()
        collection.metadata = {
            "embedding_model": "test",
            "embedding_dimensions": 3,
            "hnsw:space": "cosine",
        }
        collection.query.return_value = {"ids": [ids], "distances": [[0.1] * len(ids)]}
        ai = Mock()
        ai.embeddings.create.return_value.data = [
            SimpleNamespace(index=i, embedding=[0, 0, 1]) for i in range(2)
        ]
        db = Mock()
        query = db.table.return_value.select.return_value.eq.return_value.in_.return_value
        query.execute.return_value.data = []
        state = {"user_id": uuid4(), "outfit_plan": _plan(), "excluded_clothing_ids": excluded}
        with (
            patch("Recommendation.nodes.get_chroma_client") as chroma,
            patch("Recommendation.nodes.OpenAI") as factory,
            patch("Recommendation.nodes.get_supabase_client", return_value=db),
        ):
            chroma.return_value.get_collection.return_value = collection
            factory.return_value.__enter__.return_value = ai
            retrieve_candidates(state)
        looked_up = db.table.return_value.select.return_value.eq.return_value.in_.call_args
        return collection.query.call_args.kwargs["n_results"], looked_up.args[1]

    def test_excluded_items_never_become_candidates(self):
        keep, drop = str(uuid4()), str(uuid4())
        n_results, looked_up = self._retrieve([drop], [drop, keep])
        self.assertEqual(n_results, 6)  # 빠진 만큼 더 가져온다.
        self.assertEqual(looked_up, [keep])

    def test_without_exclusions_search_is_unchanged(self):
        ids = [str(uuid4()) for _ in range(2)]
        n_results, looked_up = self._retrieve([], ids)
        self.assertEqual(n_results, 5)
        self.assertEqual(looked_up, ids)

    def test_keeps_at_most_five_per_category_after_exclusions(self):
        drop = str(uuid4())
        ids = [drop] + [str(uuid4()) for _ in range(6)]
        n_results, looked_up = self._retrieve([drop], ids)
        self.assertEqual(n_results, 6)
        self.assertEqual(looked_up, ids[1:6])


if __name__ == "__main__":
    unittest.main()
