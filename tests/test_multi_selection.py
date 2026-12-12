"""기준 옷을 최대 2벌(영역마다 한 벌)까지 고르는 흐름을 검사한다."""

import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from pydantic import ValidationError

from Recommendation.errors import InvalidSelectedClothing, SelectedClothingNotFound
from Recommendation.nodes import load_selected_clothing, retrieve_candidates, select_outfits
from Recommendation.schemas import (
    MAX_SELECTED,
    ClothingItem,
    OuterSpec,
    RecommendationRequest,
)
from tests.test_exclude_clothing import _plan


def _row(category, name):
    return {"id": str(uuid4()), "name": name, "category": category, "description": f"{name} 설명"}


def _load(ids, rows):
    db = Mock()
    query = db.table.return_value.select.return_value.eq.return_value.in_.return_value
    query.execute.return_value.data = rows
    with patch("Recommendation.nodes.get_supabase_client", return_value=db):
        return load_selected_clothing({"user_id": uuid4(), "selected_clothing_ids": ids})


def _item(category, name):
    return ClothingItem(id=uuid4(), name=name, category=category)


def _with_outer(plan):
    outer = OuterSpec(
        clothing_type="코트",
        colors=["검정"],
        pattern="무지",
        sleeve_length="긴소매",
        garment_length="긺",
        description="따뜻한",
    )
    return plan.model_copy(update={"outer": outer})


class SelectedRequestTests(unittest.TestCase):
    def test_up_to_two_and_duplicates_removed(self):
        self.assertEqual(RecommendationRequest(query="출근").selected_clothing_ids, [])
        a, b = uuid4(), uuid4()
        request = RecommendationRequest(query="출근", selected_clothing_ids=[a, b])
        self.assertEqual(request.selected_clothing_ids, [a, b])
        request = RecommendationRequest(query="출근", selected_clothing_ids=[a, a])
        self.assertEqual(request.selected_clothing_ids, [a])
        with self.assertRaises(ValidationError):
            RecommendationRequest(
                query="출근", selected_clothing_ids=[uuid4() for _ in range(MAX_SELECTED + 1)]
            )

    def test_selected_and_excluded_cannot_overlap(self):
        a, b = uuid4(), uuid4()
        with self.assertRaises(ValidationError):
            RecommendationRequest(
                query="출근", selected_clothing_ids=[a, b], excluded_clothing_ids=[b]
            )


class LoadSelectedTests(unittest.TestCase):
    def test_two_categories_are_loaded_in_request_order(self):
        top, bottom = _row("top", "흰 셔츠"), _row("bottom", "검정 바지")
        result = _load([bottom["id"], top["id"]], [top, bottom])
        loaded = result["selected_clothing"]
        self.assertEqual([entry["item"].name for entry in loaded], ["검정 바지", "흰 셔츠"])
        self.assertEqual(loaded[0]["description"], "검정 바지 설명")

    def test_same_category_twice_is_rejected(self):
        a, b = _row("top", "셔츠"), _row("top", "니트")
        with self.assertRaises(InvalidSelectedClothing):
            _load([a["id"], b["id"]], [a, b])

    def test_missing_item_is_not_found(self):
        top = _row("top", "셔츠")
        with self.assertRaises(SelectedClothingNotFound):
            _load([top["id"], str(uuid4())], [top])


class FixedSearchTests(unittest.TestCase):
    def test_all_needed_categories_fixed_skips_search(self):
        state = {
            "user_id": uuid4(),
            "outfit_plan": _plan(),  # 외투 없음
            "selected_clothing": [
                {"item": _item("top", "흰 셔츠")},
                {"item": _item("bottom", "검정 바지")},
            ],
        }
        with (
            patch("Recommendation.nodes.get_chroma_client") as chroma,
            patch("Recommendation.nodes.OpenAI") as openai,
        ):
            result = retrieve_candidates(state)
        self.assertEqual(result, {"candidates": [], "search_queries": {}})
        chroma.assert_not_called()
        openai.assert_not_called()

    def test_only_unfixed_category_is_searched(self):
        collection = Mock()
        collection.metadata = {
            "embedding_model": "test",
            "embedding_dimensions": 3,
            "hnsw:space": "cosine",
        }
        collection.query.return_value = {"ids": [[]], "distances": [[]]}
        ai = Mock()
        ai.embeddings.create.return_value.data = [Mock(index=0, embedding=[0, 0, 1])]
        state = {
            "user_id": uuid4(),
            "outfit_plan": _with_outer(_plan()),
            "selected_clothing": [
                {"item": _item("top", "흰 셔츠")},
                {"item": _item("bottom", "검정 바지")},
            ],
        }
        with (
            patch("Recommendation.nodes.get_chroma_client") as chroma,
            patch("Recommendation.nodes.OpenAI") as factory,
        ):
            chroma.return_value.get_collection.return_value = collection
            factory.return_value.__enter__.return_value = ai
            result = retrieve_candidates(state)
        self.assertEqual(list(result["search_queries"]), ["outer"])
        where = collection.query.call_args.kwargs["where"]["$and"]
        self.assertIn({"category": "outer"}, where)


class FixedCombinationTests(unittest.TestCase):
    def test_both_fixed_items_are_in_every_outfit(self):
        top, bottom = _item("top", "흰 셔츠"), _item("bottom", "검정 바지")
        coats = [_item("outer", f"코트{i}") for i in range(2)]
        state = {
            "outfit_plan": _with_outer(_plan()),
            "selected_clothing": [{"item": top}, {"item": bottom}],
            "candidates": [
                {"item": coat, "similarity": 0.9 - i / 10} for i, coat in enumerate(coats)
            ],
        }
        outfits = select_outfits(state)["outfits"]
        self.assertEqual(len(outfits), 2)
        for outfit in outfits:
            ids = {item.id for item in outfit.items}
            self.assertTrue({top.id, bottom.id} <= ids)
        self.assertEqual(outfits[0].items[2].name, "코트0")

    def test_only_fixed_items_make_one_outfit(self):
        top, bottom = _item("top", "흰 셔츠"), _item("bottom", "검정 바지")
        state = {
            "outfit_plan": _plan(),
            "selected_clothing": [{"item": top}, {"item": bottom}],
            "candidates": [],
        }
        outfits = select_outfits(state)["outfits"]
        self.assertEqual(len(outfits), 1)
        self.assertEqual([item.id for item in outfits[0].items], [top.id, bottom.id])


if __name__ == "__main__":
    unittest.main()
