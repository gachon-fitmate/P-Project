"""지역 이름 → 좌표 찾기 테스트. 실제 지역 검색 API는 부르지 않는다."""

import unittest
from unittest.mock import patch

from Recommendation.weather import _find_place


def _place(name, feature_code="PPL", population=0, admin1=None):
    return {
        "name": name,
        "admin1": admin1,
        "latitude": 1.0,
        "longitude": 2.0,
        "feature_code": feature_code,
        "population": population,
    }


class FindPlaceTests(unittest.TestCase):
    def run_find(self, location, answers, country_code="KR"):
        """answers: 검색어 → 검색 결과 목록. 없는 검색어는 결과 없음."""
        calls = []

        def fake(url, params):
            calls.append(params)
            return {"results": answers.get(params["name"], [])}

        with patch("Recommendation.weather._fetch_json", side_effect=fake):
            match, display = _find_place(location, country_code)
        return match, display, calls

    def test_alias_is_searched_before_raw_name(self):
        # '부산'을 그대로 찾으면 충청북도의 산이 나오므로, 처음부터 'Busan'으로 찾는다.
        busan = _place("부산광역시", "PPLA", 3_000_000)
        match, display, calls = self.run_find(
            "부산", {"Busan": [busan], "부산": [_place("부산", "MT")]}
        )
        self.assertIs(match, busan)
        self.assertIsNone(display)
        self.assertEqual(calls[0]["name"], "Busan")
        self.assertEqual(calls[0]["countryCode"], "KR")
        self.assertEqual(len(calls), 1)

    def test_province_uses_capital(self):
        chuncheon = _place("춘천시", "PPLA", 280_000, admin1="강원도")
        match, display, calls = self.run_find("강원도", {"춘천시": [chuncheon]})
        self.assertIs(match, chuncheon)
        self.assertEqual(calls[0]["name"], "춘천시")

    def test_region_group_uses_largest_city(self):
        # '전라도'를 그대로 찾으면 충청남도의 마을이 나오므로 그 이름은 찾지 않는다.
        cases = {"충청도": "대전광역시", "전라도": "광주광역시", "경상도": "Daegu"}
        for location, query in cases.items():
            with self.subTest(location=location):
                city = _place(query, "PPLA", 1_000_000)
                match, _, calls = self.run_find(
                    location, {query: [city], location: [_place("엉뚱한 마을")]}
                )
                self.assertIs(match, city)
                self.assertEqual([call["name"] for call in calls], [query])

    def test_display_override(self):
        match, display, _ = self.run_find("충남", {"Hongseong": [_place("Hongseong", "PPLA")]})
        self.assertIsNotNone(match)
        self.assertEqual(display, "충청남도 홍성군")

    def test_seoul_district_keeps_district_name(self):
        _, display, calls = self.run_find("마포구", {"Seoul": [_place("서울", "PPLC")]})
        self.assertEqual(calls[0]["name"], "Seoul")
        self.assertEqual(display, "서울특별시 마포구")

    def test_prefers_admin_place_over_first_result(self):
        city = _place("어떤시", "PPLA2", 500_000)
        match, _, calls = self.run_find(
            "어떤시", {"어떤시": [_place("어떤시", "MT"), city, _place("어떤시", "PPLA3", 10)]}
        )
        self.assertIs(match, city)
        self.assertEqual(calls[0]["count"], 10)

    def test_first_result_when_no_admin_place(self):
        first = _place("성수동")
        match, _, _ = self.run_find("성수동", {"성수동": [first, _place("성수동", "PRK")]})
        self.assertIs(match, first)

    def test_retry_with_si_suffix(self):
        city = _place("어떤시", "PPLA2")
        match, _, calls = self.run_find("어떤", {"어떤시": [city]})
        self.assertIs(match, city)
        self.assertEqual([call["name"] for call in calls], ["어떤", "어떤시"])

    def test_retry_without_si_suffix(self):
        town = _place("어떤", "PPLA2")
        match, _, calls = self.run_find("어떤시", {"어떤": [town]})
        self.assertIs(match, town)
        self.assertEqual([call["name"] for call in calls], ["어떤시", "어떤"])

    def test_spaced_address_uses_last_word_first(self):
        _, display, calls = self.run_find("서울 강남구", {"Seoul": [_place("서울", "PPLC")]})
        self.assertEqual(display, "서울특별시 강남구")
        self.assertEqual(calls[-1]["name"], "Seoul")

    def test_not_found(self):
        match, display, _ = self.run_find("없는곳", {})
        self.assertIsNone(match)
        self.assertIsNone(display)

    def test_other_country_skips_korean_aliases(self):
        tokyo = _place("Tokyo", "PPLC")
        _, _, calls = self.run_find("Tokyo", {"Tokyo": [tokyo]}, country_code="JP")
        self.assertEqual(
            calls, [{"name": "Tokyo", "count": 10, "language": "ko", "countryCode": "JP"}]
        )


if __name__ == "__main__":
    unittest.main()
