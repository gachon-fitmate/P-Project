"""LLM에게 묻는 형식과, 받은 답을 속성으로 정리하는 규칙. 실제 API는 부르지 않는다."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image
from vision import config, llm
from vision.pipeline import Result


def photos():
    return [Result(image=Image.new("RGB", (32, 32), "white"), ready=True, reason="ok", view=view)
            for view in config.VIEWS]


class FakeClient:
    """Responses API 처럼 답한다. answers 를 차례로 돌려주고, 받은 요청을 calls 에 남긴다."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **request):
        self.calls.append(request)
        usage = SimpleNamespace(input_tokens=100, output_tokens=20)
        return SimpleNamespace(output_text=json.dumps(self.answers.pop(0), ensure_ascii=False), usage=usage)


def answer(**values):
    base = {"clothing_type": "티셔츠", "colors": ["흰색"], "pattern": "무지", "sleeve_length": "반소매",
            "garment_length": "보통", "description": "흰색 무지 반소매 티셔츠로, 라운드넥이다"}
    return {**base, **values}


def schema_of(call):
    return call["text"]["format"]["schema"]["properties"]


class Schema(unittest.TestCase):
    def test_known_category_offers_only_its_own_values(self):
        props = llm._schema(config.ATTRIBUTES, "bottom")
        self.assertEqual(props["properties"]["clothing_type"]["enum"], config.CLOTHING_TYPES["bottom"])
        self.assertEqual(props["properties"]["garment_length"]["enum"], ["반바지", "긴바지", "해당 없음"])
        self.assertNotIn("category", props["properties"])

    def test_unknown_category_merges_lists_without_repeating_etc(self):
        props = llm._schema(config.ATTRIBUTES)["properties"]
        types = props["clothing_type"]["enum"]
        self.assertEqual(types.count("기타"), 1)
        self.assertEqual(types[-1], "기타")
        self.assertIn("category", props)

    def test_every_field_is_required_and_nothing_else_is_allowed(self):
        schema = llm._schema(config.ATTRIBUTES, "top", views=2)
        self.assertEqual(set(schema["required"]), set(schema["properties"]))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(list(schema["properties"])[:2], ["view_1", "view_2"])   # 방향을 먼저 묻는다


class Extract(unittest.TestCase):
    def test_clothing_type_decides_the_category(self):
        # 후드집업은 외투 목록에만 있다. LLM이 상의라고 해도 외투로 둔다
        client = FakeClient({**answer(clothing_type="후드집업"), "category": "상의"})
        attrs = llm.extract_attributes(photos(), client=client)
        self.assertEqual(attrs["category"], "outer")
        self.assertEqual(len(client.calls), 1)

    def test_a_value_outside_the_decided_category_is_asked_again(self):
        # 하의인데 길이를 상의 목록의 '보통'으로 골랐다 → 하의라고 알려 주고 다시 묻는다
        client = FakeClient({**answer(clothing_type="청바지", garment_length="보통"), "category": "하의",
                             "view_1": "앞면", "view_2": "뒷면"},
                            answer(clothing_type="청바지", garment_length="긴바지"))
        attrs = llm.extract_attributes(photos(), client=client, ask_views=True)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(schema_of(client.calls[1])["garment_length"]["enum"], ["반바지", "긴바지", "해당 없음"])
        self.assertEqual(attrs["category"], "bottom")
        self.assertEqual(attrs["garment_length"], "긴바지")
        self.assertEqual(attrs["views"], ["front", "back"])   # 처음 물은 방향은 그대로 남는다

    def test_colors_are_cut_to_the_limit(self):
        client = FakeClient(answer(colors=["흰색", "검정", "회색"]))
        attrs = llm.extract_attributes(photos(), client=client, category="top")
        self.assertEqual(attrs["colors"], ["흰색", "검정"])

    def test_the_answer_is_not_given_away_when_asking_for_sides(self):
        client = FakeClient({**answer(), "view_1": "뒷면", "view_2": "모름"})
        attrs = llm.extract_attributes(photos(), client=client, category="top", ask_views=True)
        labels = [part["text"] for part in client.calls[0]["input"][0]["content"] if part["type"] == "input_text"]
        self.assertNotIn("[앞면]", labels)
        self.assertEqual(attrs["views"], ["back", None])


class Analyze(unittest.TestCase):
    def run_with(self, client, **options):
        with mock.patch.object(llm, "make_client", return_value=client), \
                mock.patch.object(llm, "tracing_enabled", return_value=False):
            return llm.analyze_garment(photos(), "openai", **options)

    def test_same_side_twice_stops_before_extracting(self):
        client = FakeClient({**answer(), "category": "상의", "view_1": "앞면", "view_2": "앞면"})
        seen = []
        attrs = self.run_with(client, on_views=lambda views: seen.append(views) or "retake")
        self.assertIsNone(attrs)
        self.assertEqual(seen, [["front", "front"]])

    def test_classifier_category_is_fixed_before_asking(self):
        results = photos()
        for r in results:
            r.category_scores = {"top": 0.1, "bottom": 0.8, "outer": 0.1}
        client = FakeClient(answer(clothing_type="청바지", sleeve_length="해당 없음", garment_length="긴바지"))
        with mock.patch.object(llm, "make_client", return_value=client), \
                mock.patch.object(llm, "tracing_enabled", return_value=False):
            attrs = llm.analyze_garment(results, "openai", category_by="resnet")
        self.assertEqual(attrs["category"], "bottom")
        self.assertNotIn("category", schema_of(client.calls[0]))


if __name__ == "__main__":
    unittest.main()
