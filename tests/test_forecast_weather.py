"""요청 문장의 날짜·시간대로 국내 날씨 예보를 고르는 흐름을 검사한다."""

import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from Recommendation import nodes
from Recommendation.errors import InvalidRecommendationDate
from Recommendation.request_review import review_request_intent
from Recommendation.schemas import RecommendationResponse, RequestIntentReview
from Recommendation.weather import (
    KST,
    MAX_FORECAST_DAYS,
    WeatherInfo,
    _place_name,
    forecast_target,
    get_weather,
)

# 2026-12-11(금) 10:00 KST
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=KST)


class ForecastTargetTests(unittest.TestCase):
    def test_no_date_or_today_only_uses_current_weather(self):
        self.assertEqual(forecast_target(None, None, NOW), (None, None))
        self.assertEqual(forecast_target(0, None, NOW), (None, None))

    def test_past_time_today_uses_current_weather(self):
        self.assertEqual(forecast_target(0, "아침", NOW), (None, None))
        self.assertEqual(forecast_target(None, "아침", NOW), (None, None))

    def test_time_of_day_hours(self):
        for part, hour in (("아침", 8), ("낮", 13), ("저녁", 19), ("밤", 22)):
            target, label = forecast_target(1, part, NOW)
            self.assertEqual((target.day, target.hour, target.tzinfo), (12, hour, KST))
            self.assertEqual(label, f"12월 12일(토) {part}")

    def test_later_today_and_default_part(self):
        target, label = forecast_target(None, "저녁", NOW)
        self.assertEqual((target.day, target.hour), (11, 19))
        self.assertEqual(label, "12월 11일(금) 저녁")
        target, label = forecast_target(3, None, NOW)
        self.assertEqual((target.day, target.hour), (14, 13))
        self.assertEqual(label, "12월 14일(월) 낮")

    def test_out_of_range(self):
        self.assertIsNotNone(forecast_target(MAX_FORECAST_DAYS, None, NOW)[0])
        for offset in (MAX_FORECAST_DAYS + 1, -1):
            with self.assertRaises(ValueError):
                forecast_target(offset, None, NOW)


class PlaceNameTests(unittest.TestCase):
    def test_place_name(self):
        self.assertEqual(
            _place_name({"name": "강남구", "admin1": "서울특별시"}), "서울특별시 강남구"
        )
        self.assertEqual(_place_name({"name": "서울", "admin1": "서울특별시"}), "서울특별시")
        self.assertEqual(_place_name({"name": "제주시"}), "제주시")
        self.assertIsNone(_place_name({}))


class GetWeatherForecastTests(unittest.TestCase):
    def test_forecast_hour_and_names(self):
        geo = {
            "results": [
                {"latitude": 37.5, "longitude": 127.0, "name": "강남구", "admin1": "서울특별시"}
            ]
        }
        hourly = {
            "hourly": {
                "time": ["2026-12-12T09:00", "2026-12-12T10:00"],
                "temperature_2m": [1.0, 2.5],
                "apparent_temperature": [-2.0, -1.0],
                "weather_code": [0, 3],
            }
        }
        calls = []

        def fake(url, params):
            calls.append(params)
            return geo if "geocoding" in url else hourly

        target = datetime(2026, 12, 12, 19, 0, tzinfo=KST)  # 10:00 UTC
        with (
            patch("Recommendation.weather._kakao_key", return_value=None),
            patch("Recommendation.weather._fetch_json", side_effect=fake),
        ):
            weather = get_weather("강남구", at=target, country_code="KR")
        self.assertEqual(calls[0]["countryCode"], "KR")
        self.assertEqual(weather.temperature_c, 2.5)
        self.assertEqual(weather.conditions, "흐림")
        self.assertEqual(weather.location_name, "서울특별시 강남구")
        self.assertEqual(weather.target_time, target.isoformat())


class FetchWeatherNodeTests(unittest.TestCase):
    def setUp(self):
        self.now = patch.object(nodes, "datetime", SimpleNamespace(now=lambda tz=None: NOW))
        self.now.start()
        self.addCleanup(self.now.stop)

    def test_forecast_in_korea_with_label(self):
        info = WeatherInfo(temperature_c=3.0, location_name="서울특별시")
        with patch.object(nodes, "get_weather", return_value=info) as get:
            result = nodes.fetch_weather({"location": None, "day_offset": 1, "time_of_day": "저녁"})
        self.assertEqual(get.call_args.args, ("서울",))
        self.assertEqual(get.call_args.kwargs["country_code"], "KR")
        self.assertEqual(get.call_args.kwargs["at"].hour, 19)
        self.assertEqual(result["weather"].target_label, "12월 12일(토) 저녁")

    def test_current_weather_without_date(self):
        info = WeatherInfo(temperature_c=3.0)
        with patch.object(nodes, "get_weather", return_value=info) as get:
            result = nodes.fetch_weather({"location": "부산"})
        self.assertIsNone(get.call_args.kwargs["at"])
        self.assertIsNone(result["weather"].target_label)

    def test_too_far_date_is_invalid(self):
        with (
            patch.object(nodes, "get_weather") as get,
            self.assertRaises(InvalidRecommendationDate),
        ):
            nodes.fetch_weather({"location": "서울", "day_offset": MAX_FORECAST_DAYS + 1})
        get.assert_not_called()

    def test_review_intent_returns_date(self):
        review = RequestIntentReview(is_outfit_request=True, day_offset=2, time_of_day="아침")
        with patch.object(nodes, "review_request_intent", return_value=review) as call:
            result = nodes.review_intent({"query": "모레 출근룩"})
        self.assertEqual(call.call_args.kwargs["today"], NOW)
        self.assertEqual(
            result, {"is_outfit_request": True, "day_offset": 2, "time_of_day": "아침"}
        )


class ReviewInputTests(unittest.TestCase):
    def test_today_is_sent_to_classifier(self):
        with patch("Recommendation.request_review.OpenAI") as client:
            parse = client.return_value.__enter__.return_value.responses.parse
            parse.return_value = SimpleNamespace(
                status="completed",
                output_parsed=RequestIntentReview(
                    is_outfit_request=True, day_offset=1, time_of_day=None
                ),
            )
            review_request_intent("내일 뭐 입지?", today=NOW)
        sent = json.loads(parse.call_args.kwargs["input"])
        self.assertEqual(sent["today"], "2026-12-11 (금요일)")


class ResponseWeatherTests(unittest.TestCase):
    def test_response_carries_weather(self):
        weather = WeatherInfo(temperature_c=1.5, target_label="12월 12일(토) 저녁")
        response = RecommendationResponse.model_validate(
            {
                "recommendation_id": "00000000-0000-0000-0000-000000000001",
                "search_queries": {},
                "reason": None,
                "plan": None,
                "weather": weather.model_dump(),
                "outfits": [],
            }
        )
        self.assertEqual(
            response.model_dump(mode="json")["weather"]["target_label"], "12월 12일(토) 저녁"
        )


if __name__ == "__main__":
    unittest.main()
