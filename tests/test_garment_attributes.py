import io
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from PIL import Image
from pydantic import ValidationError

from DataBase import garment_attributes
from DataBase.prompts import CLOTHES_ANALYSIS_PROMPT
from DataBase.Scripts.analyze_clothes import analysis_schema, analyze_image
from DataBase.Scripts.insertion_chroma import index_one
from Recommendation.prompts import OUTFIT_PLAN_PROMPT
from Recommendation.schemas import OutfitPlan, TopSpec
from vision_model1.vision import config as vision_config


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")
    return buffer.getvalue()


VALID = {
    "is_single_clothing_item": True,
    "clothing_type": "청바지",
    "colors": ["파랑"],
    "pattern": "무지",
    "sleeve_length": "해당 없음",
    "garment_length": "긺",
    "description": "연청 일자 청바지.",
}


class GarmentAttributeSpecTests(unittest.TestCase):
    def test_spec_matches_vision_model1_config(self):
        # 색 개수만 다르게 정했다: 여기는 최대 3개, vision_model1은 최대 2개.
        self.assertEqual(garment_attributes.ATTRIBUTES["colors"]["max_items"], 3)
        self.assertIn("최대 3개", garment_attributes.ATTRIBUTES["colors"]["desc"])

        def without_color_count(attributes):
            colors = {"choices": attributes["colors"]["choices"]}
            return {**attributes, "colors": colors}

        self.assertEqual(garment_attributes.CLOTHING_TYPES, vision_config.CLOTHING_TYPES)
        self.assertEqual(
            without_color_count(garment_attributes.ATTRIBUTES),
            without_color_count(vision_config.ATTRIBUTES),
        )

    def test_prompt_lists_every_choice_and_rule(self):
        for name, spec in garment_attributes.ATTRIBUTES.items():
            self.assertIn(f"- {name}: {spec['desc']}", CLOTHES_ANALYSIS_PROMPT)
            values = spec.get("choices") or []
            groups = values.values() if isinstance(values, dict) else [values]
            for group in groups:
                self.assertIn(", ".join(group), CLOTHES_ANALYSIS_PROMPT)
        self.assertIn("'기타'를 골랐다면 description을", CLOTHES_ANALYSIS_PROMPT)
        for removed in ("apparent_fit", "visible_details", "style_suggestions"):
            self.assertNotIn(removed, CLOTHES_ANALYSIS_PROMPT)

    def test_schema_accepts_spec_values_only(self):
        schema = analysis_schema("bottom")
        self.assertEqual(schema.model_validate(VALID).clothing_type, "청바지")
        for field, bad in (
            ("clothing_type", "셔츠"),  # 상의 목록의 값은 하의에서 고를 수 없다
            ("colors", ["네이비"]),
            ("pattern", "꽃무늬"),
            ("sleeve_length", "7부"),
            ("garment_length", "롱"),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                schema.model_validate({**VALID, field: bad})
        with self.assertRaises(ValidationError):
            schema.model_validate({**VALID, "apparent_fit": "슬림"})

    def test_analyze_image_sends_category_schema_and_trims_colors(self):
        schema = analysis_schema("bottom")
        parsed = schema.model_validate({**VALID, "colors": ["파랑", "흰색", "검정", "회색"]})
        ai = Mock()
        ai.responses.parse.return_value = SimpleNamespace(status="completed", output_parsed=parsed)

        result = analyze_image(ai, png(), "test-model", "bottom")

        kwargs = ai.responses.parse.call_args.kwargs
        self.assertIs(kwargs["text_format"], schema)
        self.assertEqual(kwargs["instructions"], CLOTHES_ANALYSIS_PROMPT)
        self.assertIn("카테고리: 하의", kwargs["input"][0]["content"][0]["text"])
        self.assertEqual(result.colors, ["파랑", "흰색", "검정"])

    def test_outfit_plan_prompt_uses_the_same_rules(self):
        self.assertIn(garment_attributes.attribute_rules(), OUTFIT_PLAN_PROMPT)
        self.assertIn(garment_attributes.CHOICE_RULES, OUTFIT_PLAN_PROMPT)
        self.assertIn(garment_attributes.CHOICE_RULES, CLOTHES_ANALYSIS_PROMPT)
        self.assertNotIn("details에는", OUTFIT_PLAN_PROMPT)

    def test_outfit_plan_accepts_spec_values_only(self):
        spec = {
            "colors": ["흰색"],
            "pattern": "무지",
            "sleeve_length": "긴소매",
            "garment_length": "보통",
            "description": "단정한 셔츠",
        }
        plan = OutfitPlan.model_validate(
            {
                "top": {**spec, "clothing_type": "셔츠"},
                "bottom": {**spec, "clothing_type": "슬랙스", "sleeve_length": "해당 없음"},
                "outer": None,
                "reason": "출근",
            }
        )
        self.assertEqual(plan.top.clothing_type, "셔츠")
        for bad in (
            {"clothing_type": "청바지"},  # 하의 목록의 값은 상의에서 고를 수 없다
            {"clothing_type": "셔츠", "colors": ["네이비"]},
            {"clothing_type": "셔츠", "style": "캐주얼"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                TopSpec.model_validate({**spec, **bad})

    def test_search_text_skips_uninformative_values_and_limits_colors(self):
        limit = garment_attributes.ATTRIBUTES["colors"]["max_items"]
        colors = ["검정", "흰색", "회색", "기타"][: limit + 1]
        spec = TopSpec(
            clothing_type="기타",
            colors=colors,
            pattern="기타",
            sleeve_length="해당 없음",
            garment_length="보통",
            description="허리를 묶는 랩 블라우스",
        )
        self.assertEqual(spec.colors, colors[:limit])
        self.assertEqual(
            spec.search_text(),
            ". ".join(
                [
                    ", ".join(c for c in colors[:limit] if c != "기타"),
                    "보통",
                    "허리를 묶는 랩 블라우스",
                ]
            ),
        )

    def test_unknown_category_is_rejected_before_any_call(self):
        ai = Mock()
        with self.assertRaises(ValueError):
            analyze_image(ai, png(), "test-model", "shoes")
        ai.responses.parse.assert_not_called()


class IndexFormatTests(unittest.TestCase):
    ANALYSIS = {
        "is_single_clothing_item": True,
        "clothing_type": "셔츠",
        "colors": ["흰색", "하늘색"],
        "pattern": "줄무늬",
        "sleeve_length": "긴소매",
        "garment_length": "보통",
    }
    DESCRIPTION = "가는 세로 줄무늬의 단정한 셔츠"

    def index(self, row):
        collection = Mock()
        collection.get.return_value = {"ids": [], "metadatas": []}
        ai = Mock()
        ai.embeddings.create.return_value.data = [SimpleNamespace(embedding=[0.0, 1.0])]
        self.assertEqual(index_one(collection, ai, row, "test-embedding", 2), "saved")
        return ai, collection

    def row(self, **changes):
        return {
            "id": "item-1",
            "user_id": "user-1",
            "category": "top",
            "image_sha256": "sha",
            "attributes": self.ANALYSIS,
            "description": self.DESCRIPTION,
            **changes,
        }

    def test_index_and_search_embed_the_same_sentence(self):
        ai, collection = self.index(self.row())
        expected = "셔츠. 흰색, 하늘색. 줄무늬. 긴소매. 보통. 가는 세로 줄무늬의 단정한 셔츠"
        self.assertEqual(ai.embeddings.create.call_args.kwargs["input"], expected)
        self.assertEqual(collection.upsert.call_args.kwargs["documents"], [expected])
        spec = TopSpec(
            **{k: v for k, v in self.ANALYSIS.items() if k != "is_single_clothing_item"},
            description=self.DESCRIPTION,
        )
        self.assertEqual(spec.search_text(), expected)

    def test_attribute_change_reindexes_even_with_same_description(self):
        _, first = self.index(self.row())
        _, second = self.index(self.row(attributes={**self.ANALYSIS, "pattern": "무지"}))
        hash_of = lambda c: c.upsert.call_args.kwargs["metadatas"][0]["index_hash"]  # noqa: E731
        self.assertNotEqual(hash_of(first), hash_of(second))

    def test_missing_or_uninformative_attributes_fall_back_to_description(self):
        ai, _ = self.index(self.row(attributes=None))
        self.assertEqual(ai.embeddings.create.call_args.kwargs["input"], self.DESCRIPTION)
        ai, _ = self.index(
            self.row(attributes={"clothing_type": "기타", "colors": ["기타"], "pattern": None})
        )
        self.assertEqual(ai.embeddings.create.call_args.kwargs["input"], self.DESCRIPTION)


if __name__ == "__main__":
    unittest.main()
