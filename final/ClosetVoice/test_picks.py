import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from ClosetVoice import api
from ClosetVoice.api import Handler, load_clothes, outfit
from ClosetVoice.picks import recommend
from DataBase import ui
from DataBase.ui import WardrobeUser
from Recommendation.errors import RecommendationUnavailable
from Recommendation.schemas import RecommendationClarification, RecommendationRequest
from Recommendation.weather import WeatherLookupError


class PicksTests(unittest.TestCase):
    def run_picks(self, is_outfit=True, weather="맑음", index=None, **request):
        events, user = [], SimpleNamespace(id=uuid4())
        with (
            patch("ClosetVoice.picks.review_request_intent") as review,
            patch("ClosetVoice.picks.get_weather", side_effect=[weather]),
            patch("ClosetVoice.picks.generate_outfit_with_images", return_value="top3") as generate,
            patch("ClosetVoice.picks.index_new", side_effect=index) as self.index,
        ):
            review.return_value.is_outfit_request = is_outfit
            result = recommend(user, RecommendationRequest(query="출근 코디", **request), events.append)
        return result, events, generate, user

    def test_three_per_category_for_this_user(self):
        result, events, generate, user = self.run_picks()
        self.assertEqual(result, "top3")
        self.assertEqual(generate.call_args.args, ("출근 코디", "맑음"))
        self.assertEqual(generate.call_args.kwargs["top_k"], 3)
        self.assertEqual(generate.call_args.kwargs["user_id"], str(user.id))
        self.assertEqual(
            [(e["stage"], e["status"]) for e in events],
            [(s, d) for s in ("review", "weather", "plan") for d in ("running", "completed")],
        )

    def test_the_first_chosen_clothing_is_the_base(self):
        first, second = uuid4(), uuid4()
        _, _, generate, _ = self.run_picks(selected_clothing_ids=[first, second])
        self.assertEqual(generate.call_args.kwargs["selected_clothing_id"], first)
        _, _, generate, _ = self.run_picks()
        self.assertIsNone(generate.call_args.kwargs["selected_clothing_id"])

    def test_new_clothes_are_indexed_first_and_a_failure_does_not_stop_the_recommendation(self):
        _, _, _, user = self.run_picks()
        self.index.assert_called_once_with(str(user.id))
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.run_picks(index=RuntimeError("끊김"))[0], "top3")

    def test_unrelated_request_stops_before_search(self):
        result, _, generate, _ = self.run_picks(is_outfit=False)
        self.assertIsInstance(result, RecommendationClarification)
        generate.assert_not_called()

    def test_weather_failure_is_reported_as_unavailable(self):
        with self.assertRaises(RecommendationUnavailable):
            self.run_picks(weather=WeatherLookupError("끊김"))

    def post(self, path):
        handler = object.__new__(Handler)
        body = json.dumps({"query": "출근 코디"}).encode()
        handler.headers = {"Host": "localhost:8501", "Content-Length": str(len(body))}
        handler.path, handler.rfile, handler._send = path, io.BytesIO(body), Mock()
        with (
            patch("DataBase.ui.get_wardrobe_user", return_value=WardrobeUser(uuid4())),
            patch("ClosetVoice.api.team_recommend") as team,
            patch("ClosetVoice.picks.recommend") as three,
            patch("ClosetVoice.picks.index_new") as index,
        ):
            team.return_value.model_dump.return_value = {"outfits": []}
            three.return_value.model_dump.return_value = {"matches": {}}
            handler.do_POST()
        self.assertEqual(handler._send.call_args.args[0], 200)
        return team, three, index

    def test_outfit_is_the_team_recommendation_after_indexing_new_clothes(self):
        team, three, index = self.post("/api/outfit")
        index.assert_called_once()
        team.assert_called_once()
        three.assert_not_called()

    def test_picks_is_served_at_its_own_address(self):
        team, three, _ = self.post("/api/picks")
        three.assert_called_once()
        team.assert_not_called()
        self.post("/api/outfit")  # 다음 요청은 다시 원래 추천으로 간다

    def test_a_failed_indexing_does_not_stop_the_recommendation(self):
        with (
            patch("ClosetVoice.picks.index_new", side_effect=RuntimeError("끊김")),
            patch("ClosetVoice.api.team_recommend", return_value="코디") as team,
            self.assertLogs(level="ERROR"),
        ):
            self.assertEqual(outfit(WardrobeUser(uuid4()), "요청"), "코디")
        team.assert_called_once()

    def test_closet_signs_all_photos_at_once(self):
        rows = [
            {"id": i, "name": f"top-{i}", "image_bucket": "b", "image_path": f"{i}.png"}
            | {"attributes": {"clothing_type": "셔츠"} if i else None}
            | {"storage_location": ["32번 칸", "3", "8번 칸"][i]}
            for i in range(3)
        ]
        db = Mock()
        query = db.table.return_value.select.return_value.eq.return_value.order.return_value
        query.range.return_value.execute.side_effect = [Mock(data=rows)]
        sign = db.storage.from_.return_value.create_signed_urls
        sign.return_value = [
            {"path": "2.png", "signedURL": "two", "error": None},
            {"path": "0.png", "signedURL": "zero", "error": None},
            {"path": "1.png", "signedURL": "", "error": "not found"},
        ]
        with (
            patch("DataBase.ui.get_supabase_client"),
            patch("ClosetVoice.api.get_supabase_client", return_value=db),
            patch("ClosetVoice.assistant.get_supabase_client", return_value=db),
            patch.dict(os.environ, {"IMPORT_USER_ID": str(uuid4())}),
        ):
            clothes = load_clothes()
        sign.assert_called_once()
        self.assertEqual([item["photo_url"] for item in clothes], ["zero", None, "two"])
        self.assertEqual([item["clothing_type"] for item in clothes], [None, "셔츠", "셔츠"])
        self.assertEqual([item["storage_location"] for item in clothes], [None, "3", "8"])

    def test_each_request_opens_only_its_own_closet(self):
        main, mine = uuid4(), uuid4()
        handler = object.__new__(Handler)
        handler.headers = {"Host": "localhost:8501"}
        with (
            patch("DataBase.ui.get_supabase_client"),
            patch.dict(os.environ, {"IMPORT_USER_ID": str(main)}),
        ):
            for closet, owner in ((str(mine), mine), (None, main)):
                handler.headers["X-Closet"] = closet
                self.assertTrue(handler._validate_access())
                self.assertEqual(ui.get_wardrobe_user().id, owner)
            handler.headers["X-Closet"] = "남의 것"
            with self.assertRaises(ValueError):
                handler._validate_access()

    def test_new_closets_have_no_login_and_an_hourly_limit(self):
        with (
            patch("ClosetVoice.api.get_supabase_client") as db,
            patch("ClosetVoice.api._made", []),
        ):
            create = db.return_value.auth.admin.create_user
            for _ in range(api.NEW_PER_HOUR):
                self.assertEqual(api.new_closet(), create.return_value.user.id)
            self.assertNotIn("password", create.call_args.args[0])
            with self.assertRaises(RuntimeError):
                api.new_closet()
            self.assertEqual(create.call_count, api.NEW_PER_HOUR)


if __name__ == "__main__":
    unittest.main()
