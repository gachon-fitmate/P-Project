"""카카오 로컬 API로 지역 찾기 테스트. 실제 카카오·Open-Meteo는 부르지 않는다."""

import io
import json
import unittest
from datetime import datetime
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from Recommendation import weather
from Recommendation.weather import KST, _kakao_place, _region_name, get_weather

FAKE_KEY = "test-kakao-key"
CURRENT = {"current": {"temperature_2m": 3.0, "apparent_temperature": 1.0, "weather_code": 0}}


class FakeKakao:
    """주소 검색·장소 검색 URL별로 정해 둔 documents를 돌려주고 요청을 기록한다."""

    def __init__(self, address=(), keyword=(), error=None):
        self.answers = {"address": list(address), "keyword": list(keyword)}
        self.error = error
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        kind = "address" if "address" in request.full_url else "keyword"
        body = json.dumps({"documents": self.answers[kind]}).encode()
        return io.BytesIO(body)

    def kinds(self):
        return ["address" if "address" in r.full_url else "keyword" for r in self.requests]


def _doc(x="127.1", y="37.5", **extra):
    return {"x": x, "y": y, **extra}


class KakaoPlaceTests(unittest.TestCase):
    def run_kakao(self, location, fake, key=FAKE_KEY):
        with (
            patch("Recommendation.weather._kakao_key", return_value=key),
            patch("Recommendation.weather.urlopen", side_effect=fake),
        ):
            return _kakao_place(location)

    def test_address_search_first_with_key_header(self):
        fake = FakeKakao(address=[_doc("127.01", "37.29", address_name="경기 수원시")])
        match, display = self.run_kakao("경기도 수원시", fake)
        self.assertEqual(match, {"latitude": 37.29, "longitude": 127.01})
        self.assertEqual(display, "경기 수원시")
        self.assertEqual(fake.kinds(), ["address"])
        request = fake.requests[0]
        self.assertEqual(request.get_header("Authorization"), f"KakaoAK {FAKE_KEY}")
        self.assertEqual(parse_qs(urlparse(request.full_url).query)["query"], ["경기도 수원시"])

    def test_keyword_search_when_no_address(self):
        place = _doc(
            place_name="가천대학교 글로벌캠퍼스", address_name="경기 성남시 수정구 복정동 495"
        )
        fake = FakeKakao(keyword=[place])
        match, display = self.run_kakao("가천대", fake)
        self.assertIsNotNone(match)
        self.assertEqual(display, "가천대학교 글로벌캠퍼스(경기 성남시 수정구 복정동)")
        self.assertEqual(fake.kinds(), ["address", "keyword"])

    def test_skips_documents_without_coordinates(self):
        fake = FakeKakao(address=[{"address_name": "좌표 없음"}, _doc(address_name="서울 송파구")])
        match, display = self.run_kakao("송파구", fake)
        self.assertIsNotNone(match)
        self.assertEqual(display, "서울 송파구")

    def test_no_key_makes_no_request(self):
        fake = FakeKakao(address=[_doc()])
        self.assertEqual(self.run_kakao("서울", fake, key=None), (None, None))
        self.assertEqual(fake.requests, [])

    def test_errors_fall_back_quietly(self):
        errors = [
            HTTPError("https://dapi.kakao.com", 401, "Unauthorized", {}, None),
            HTTPError("https://dapi.kakao.com", 429, "Too Many", {}, None),
            URLError("connection refused"),
            TimeoutError(),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with self.assertLogs("Recommendation.weather", "WARNING") as logs:
                    self.assertEqual(self.run_kakao("서울", FakeKakao(error=error)), (None, None))
                self.assertNotIn(FAKE_KEY, "\n".join(logs.output))

    def test_bad_response_falls_back(self):
        def broken(request, timeout):
            return io.BytesIO(b'{"unexpected": true}')

        with self.assertLogs("Recommendation.weather", "WARNING"):
            self.assertEqual(self.run_kakao("서울", broken), (None, None))

    def test_region_name_drops_numbers(self):
        self.assertEqual(_region_name("서울 송파구 잠실동 40-1"), "서울 송파구 잠실동")
        self.assertEqual(_region_name("강원 평창군 진부면 산 12-3"), "강원 평창군 진부면")


class GetWeatherWithKakaoTests(unittest.TestCase):
    def run_weather(self, location, kakao, country_code="KR", key=FAKE_KEY, geo=None):
        geo_calls = []

        def fake_fetch(url, params):
            if url == weather._GEOCODING_URL:
                geo_calls.append(params["name"])
                return geo or {"results": []}
            return CURRENT

        with (
            patch("Recommendation.weather._kakao_key", return_value=key),
            patch("Recommendation.weather.urlopen", side_effect=kakao),
            patch("Recommendation.weather._fetch_json", side_effect=fake_fetch),
        ):
            result = get_weather(location, country_code=country_code)
        return result, geo_calls

    def test_kakao_result_is_used(self):
        kakao = FakeKakao(address=[_doc(address_name="경기 용인시 수지구")])
        result, geo_calls = self.run_weather("수지구", kakao)
        self.assertEqual(result.location_name, "경기 용인시 수지구")
        self.assertEqual(result.temperature_c, 3.0)
        self.assertEqual(geo_calls, [])

    def test_falls_back_to_open_meteo_when_kakao_fails(self):
        kakao = FakeKakao(error=URLError("down"))
        geo = {
            "results": [
                {
                    "name": "서울",
                    "admin1": "서울특별시",
                    "latitude": 37.5,
                    "longitude": 127.0,
                    "feature_code": "PPLC",
                }
            ]
        }
        with self.assertLogs("Recommendation.weather", "WARNING"):
            result, geo_calls = self.run_weather("서울", kakao, geo=geo)
        self.assertEqual(result.location_name, "서울특별시")
        self.assertEqual(geo_calls, ["Seoul"])

    def test_falls_back_when_kakao_finds_nothing(self):
        result, geo_calls = self.run_weather(
            "서울",
            FakeKakao(),
            geo={"results": [{"name": "서울", "latitude": 37.5, "longitude": 127.0}]},
        )
        self.assertEqual(geo_calls, ["Seoul"])
        self.assertEqual(result.location_name, "서울")

    def test_area_names_use_capital_table_not_kakao(self):
        kakao = FakeKakao(address=[_doc(address_name="강원특별자치도")])
        geo = {
            "results": [
                {
                    "name": "춘천시",
                    "admin1": "강원도",
                    "latitude": 37.9,
                    "longitude": 127.7,
                    "feature_code": "PPLA",
                }
            ]
        }
        result, geo_calls = self.run_weather("강원도", kakao, geo=geo)
        self.assertEqual(kakao.requests, [])
        self.assertEqual(geo_calls, ["춘천시"])
        self.assertEqual(result.location_name, "강원도 춘천시")

    def test_other_country_skips_kakao(self):
        kakao = FakeKakao(keyword=[_doc(place_name="도쿄 식당")])
        geo = {"results": [{"name": "Tokyo", "latitude": 35.7, "longitude": 139.7}]}
        result, _ = self.run_weather("Tokyo", kakao, country_code="JP", geo=geo)
        self.assertEqual(kakao.requests, [])
        self.assertEqual(result.location_name, "Tokyo")

    def test_forecast_with_kakao(self):
        hourly = {
            "hourly": {
                "time": ["2026-12-13T10:00"],
                "temperature_2m": [5.0],
                "apparent_temperature": [2.0],
                "weather_code": [3],
            }
        }
        kakao = FakeKakao(address=[_doc(address_name="부산 수영구 광안동")])
        with (
            patch("Recommendation.weather._kakao_key", return_value=FAKE_KEY),
            patch("Recommendation.weather.urlopen", side_effect=kakao),
            patch("Recommendation.weather._fetch_json", return_value=hourly),
        ):
            result = get_weather(
                "광안동", at=datetime(2026, 12, 13, 19, tzinfo=KST), country_code="KR"
            )
        self.assertEqual(result.location_name, "부산 수영구 광안동")
        self.assertEqual(result.temperature_c, 5.0)


if __name__ == "__main__":
    unittest.main()
