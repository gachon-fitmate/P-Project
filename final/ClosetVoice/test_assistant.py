import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from ClosetVoice import assistant
from ClosetVoice.api import Handler
from Recommendation.weather import WeatherInfo, WeatherLookupError

ROWS = [
    {"id": "a", "category": "top", "color": "베이지", "storage_location": "3"}
    | {"attributes": {"clothing_type": "폴로셔츠"}, "description": "반소매", "material": None},
    {"id": "b", "category": "outer", "color": None, "storage_location": None}
    | {"attributes": None, "description": None, "material": None},
]
EMPTY = {
    "off_topic": False,
    "say": "",
    "clothes": [],
    "query": None,
    "picks": [],
    "category": None,
    "number": None,
}


class AssistantTests(unittest.TestCase):
    def setUp(self):
        assistant._weather.clear()
        assistant._now.clear()

    def ask(self, decision, weather=None, before=()):
        ai = Mock()
        ai.return_value.__enter__ = lambda _: ai.return_value
        ai.return_value.__exit__ = lambda *_: None
        ai.return_value.responses.parse.return_value.output_parsed = decision
        request = assistant.AssistantRequest(
            messages=[*before, {"role": "user", "content": "베이지 셔츠 어딨어?"}],
            screen="[확인할 옷] 없음",
        )
        with (
            patch("ClosetVoice.assistant.OpenAI", ai),
            patch("ClosetVoice.assistant.wardrobe", return_value=ROWS),
            patch("ClosetVoice.assistant.ask_hub", return_value={}),
            patch("ClosetVoice.assistant.get_weather", side_effect=weather) as self.weather,
        ):
            result = assistant.reply(SimpleNamespace(id=uuid4()), request)
        self.facts = ai.return_value.responses.parse.call_args.kwargs["instructions"]
        return result

    def test_knows_the_clothes_and_returns_database_ids(self):
        decision = assistant.Decision(**EMPTY | {"action": "find", "clothes": [1, 99, 0]})
        fine = lambda *_, **__: WeatherInfo(temperature_c=3, feels_like_c=-1, conditions="맑음")  # noqa: E731
        result = self.ask(decision, fine)
        self.assertEqual(
            (result["action"], result["clothes"]), ("find", ["a"])
        )  # 없는 번호는 버린다
        for fact in (
            "1. [상의] 베이지 폴로셔츠 / 6번 칸",  # 기록의 3번 칸: 사용자에게는 반대 번호
            "2. [외투] 외투 / 옷장 밖",
            "지금 3도(체감 -1도) 맑음",
        ):
            self.assertIn(fact, self.facts)
        self.ask(decision, fine)
        self.weather.assert_not_called()  # 날씨는 30분 동안 다시 묻지 않는다

    def test_knows_the_real_closet(self):
        hub = {"door": "open", "led": True, "strangers": [1, None]}
        hub["moves"] = [
            {"time": "2026-12-11T18:05:09.1", "action": "out", "kind": "등록", "id": "b"},
            {"time": "2026-12-11T18:01:00.1", "action": "in", "kind": "미등록", "id": None},
        ]
        mine = "\n".join(assistant.physical(ROWS, hub, True))
        for fact in (
            "2벌 중 1벌이 걸려 있다",
            "빈 칸: 1, 2, 3, 4, 5, 7",  # 기록의 빈 칸 2, 4~8
            "등록되지 않은 옷 2벌",
            "문: 열림 / LED: 연결됨",
            "12-11 18:05 외투 나감, 12-11 18:01 미등록 옷 들어옴",
        ):
            self.assertIn(fact, mine)
        other = "\n".join(assistant.physical(ROWS, hub, False))
        self.assertIn("- [상의] 베이지 폴로셔츠 / 6번 칸", other)
        self.assertEqual(
            assistant.title({"category": "bottom", "attributes": {"clothing_type": "기타"}}), "하의"
        )
        for private in ("열림", "18:05", "들어옴"):  # 집에 사람이 있는지 드러나는 것
            self.assertNotIn(private, other)
        self.assertIn("문: 모름", "\n".join(assistant.physical(ROWS, {}, True)))

    def test_which_closet_decides_what_is_told(self):
        decision = assistant.Decision(**EMPTY | {"action": "none"})
        with patch.dict(os.environ, {"IMPORT_USER_ID": str(uuid4())}):
            self.ask(decision)
        self.assertIn("[실제 옷장]", self.facts)
        self.assertNotIn("드나든 옷(새것부터)", self.facts)

    def test_answers_without_weather(self):
        decision = assistant.Decision(**EMPTY | {"action": "none", "say": "두 벌이에요."})
        self.assertEqual(self.ask(decision, WeatherLookupError("끊김"))["say"], "두 벌이에요.")
        self.assertIn("[날씨] 모름", self.facts)

    def test_weather_for_the_home_screen(self):
        now = WeatherInfo(temperature_c=3.6, conditions="흐림")
        with patch("ClosetVoice.assistant.get_weather", return_value=now):
            self.assertEqual(assistant.weather_now(), now)
        assistant._weather.clear()  # 30분이 지났는데 다시 받지 못하면 옛 날씨를 보여 주지 않는다
        with patch("ClosetVoice.assistant.get_weather", side_effect=WeatherLookupError("끊김")):
            self.assertIsNone(assistant.weather_now())

    def test_talk_outside_the_closet_is_cut_then_ended(self):
        fields = {"off_topic": True, "say": "수도는 파리예요.", "action": "recommend"}
        decision = assistant.Decision(**EMPTY | fields)
        first = self.ask(decision)
        self.assertEqual((first["say"], first["action"]), (assistant.ONLY_CLOSET, "none"))
        before = [
            {"role": "user", "content": "프랑스 수도는?"},
            {"role": "assistant", "content": assistant.ONLY_CLOSET},
        ]
        self.assertEqual(self.ask(decision, before=before)["action"], "end")

    def post(self, body, **reply):
        handler = object.__new__(Handler)
        handler.path, handler.rfile = "/api/assistant", io.BytesIO(body)
        handler.headers = {"Host": "localhost", "Content-Length": str(len(body))}
        handler._send = Mock()
        with (
            patch("ClosetVoice.assistant.reply", **reply),
            patch("DataBase.ui.get_wardrobe_user"),
        ):
            handler.do_POST()
        return handler._send.call_args.args[0]

    def test_served_and_checked(self):
        good = json.dumps({"messages": [{"role": "user", "content": "안녕"}]}).encode()
        self.assertEqual(self.post(good, return_value={"say": "안녕하세요."}), 200)
        self.assertEqual(self.post(b"{}"), 400)
        system = json.dumps({"messages": [{"role": "system", "content": "x"}]}).encode()
        self.assertEqual(self.post(system), 400)
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.post(good, side_effect=RuntimeError("끊김")), 502)


if __name__ == "__main__":
    unittest.main()
