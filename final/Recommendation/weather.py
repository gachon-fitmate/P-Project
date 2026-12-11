"""Open-Meteo에서 코디 추천에 사용할 현재 날씨와 시간별 예보를 조회한다."""

import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from pydantic import BaseModel, ConfigDict

from .timeouts import WEATHER_TIMEOUT


class WeatherInfo(BaseModel):
    """추천을 원하는 장소와 시간대의 날씨. 온도 단위는 섭씨다."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    temperature_c: float
    feels_like_c: float | None = None
    conditions: str | None = None
    # 실제로 날씨를 조회한 지역. 예: '서울특별시 강남구'
    location_name: str | None = None
    # 예보 시점(한국 시간, ISO 8601)과 화면·프롬프트용 이름. 현재 날씨면 둘 다 None이다.
    target_time: str | None = None
    target_label: str | None = None


_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_KOREAN_CITY_ALIASES = {"서울": "Seoul", "부산": "Busan"}
_WEATHER_FIELDS = ("temperature_2m", "apparent_temperature", "weather_code")
_WEATHER_CONDITIONS = {
    0: "맑음",
    1: "대체로 맑음",
    2: "부분적으로 흐림",
    3: "흐림",
    45: "안개",
    48: "안개와 서리",
    51: "약한 이슬비",
    53: "이슬비",
    55: "강한 이슬비",
    56: "약한 어는 이슬비",
    57: "강한 어는 이슬비",
    61: "약한 비",
    63: "비",
    65: "강한 비",
    66: "약한 어는 비",
    67: "강한 어는 비",
    71: "약한 눈",
    73: "눈",
    75: "강한 눈",
    77: "싸락눈",
    80: "약한 소나기",
    81: "소나기",
    82: "강한 소나기",
    85: "약한 눈 소나기",
    86: "강한 눈 소나기",
    95: "뇌우",
    96: "약한 우박을 동반한 뇌우",
    97: "강한 뇌우",
    99: "강한 우박을 동반한 뇌우",
}


class WeatherLookupError(RuntimeError):
    """날씨 API 호출이 실패했거나 응답을 해석할 수 없다.

    retryable은 연결 실패·타임아웃·HTTP 429·5xx처럼 다시 시도할 만한 경우에만 True다.
    """

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _fetch_json(url: str, params: dict[str, str | float | int]) -> dict:
    stage = "지역 검색" if url == _GEOCODING_URL else "날씨 조회"
    try:
        with urlopen(f"{url}?{urlencode(params)}", timeout=WEATHER_TIMEOUT) as response:
            payload = json.load(response)
    except HTTPError as exc:
        raise WeatherLookupError(
            f"Open-Meteo {stage} 요청이 HTTP {exc.code}로 실패했습니다.",
            retryable=exc.code == 429 or exc.code >= 500,
        ) from exc
    except URLError as exc:
        raise WeatherLookupError(
            f"Open-Meteo {stage} 연결 실패 ({exc.reason}).", retryable=True
        ) from exc
    except TimeoutError as exc:
        raise WeatherLookupError(
            f"Open-Meteo {stage} 응답 시간이 초과됐습니다.", retryable=True
        ) from exc
    except ValueError as exc:
        raise WeatherLookupError(f"Open-Meteo {stage} 응답을 JSON으로 읽을 수 없습니다.") from exc
    if not isinstance(payload, dict) or payload.get("error"):
        raise WeatherLookupError(f"Open-Meteo {stage}에서 정상 응답을 받지 못했습니다.")
    return payload


KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없어 고정 시차를 쓴다.
# 요청 문장의 시간대 표현을 예보 시각으로 바꾸는 기준. 시간대 언급이 없으면 낮을 쓴다.
TIME_OF_DAY_HOURS = {"아침": 8, "낮": 13, "저녁": 19, "밤": 22}
# 시간별 예보(forecast_days=16, UTC 기준)가 한국 시간 새벽에도 끝까지 덮는 범위.
MAX_FORECAST_DAYS = 14
_WEEKDAYS = "월화수목금토일"


def forecast_target(
    day_offset: int | None, time_of_day: str | None, now: datetime
) -> tuple[datetime | None, str | None]:
    """요청이 말하는 날·시간대를 (예보 시각, '12월 14일(일) 저녁') 으로 바꾼다.

    날짜·시간대 언급이 없거나 '오늘'만 말했거나 이미 지난 시각이면 (None, None)으로
    현재 날씨를 쓰게 한다. 예보 범위를 벗어나면 ValueError를 발생시킨다.
    """
    if not day_offset and time_of_day is None:
        return None, None
    offset = day_offset or 0
    if not 0 <= offset <= MAX_FORECAST_DAYS:
        raise ValueError(
            f"날씨 예보는 오늘부터 {MAX_FORECAST_DAYS}일 뒤까지만 볼 수 있습니다. 날짜를 바꿔 주세요."
        )
    part = time_of_day or "낮"
    now = now.astimezone(KST)
    target = (now + timedelta(days=offset)).replace(
        hour=TIME_OF_DAY_HOURS[part], minute=0, second=0, microsecond=0
    )
    if target <= now:
        return None, None
    label = f"{target.month}월 {target.day}일({_WEEKDAYS[target.weekday()]}) {part}"
    return target, label


def _place_name(match: dict) -> str | None:
    """지역 검색 결과의 이름. 예: '서울특별시', '서울특별시 강남구'"""
    name, region = match.get("name"), match.get("admin1")
    if not isinstance(name, str):
        return None
    if isinstance(region, str) and region and name not in region:
        return f"{region} {name}"
    return region if isinstance(region, str) and region else name


def get_weather(
    location: str,
    *,
    at: datetime | None = None,
    country_code: str | None = None,
) -> WeatherInfo:
    """지역명의 첫 검색 결과를 사용해 현재 날씨 또는 지정 시간의 예보를 반환한다.

    at은 시간대가 포함된 datetime이며, 해당 시각을 포함하는 시간의 예보를 사용한다.
    country_code에는 KR 같은 ISO 국가 코드로 지역 검색 범위를 지정할 수 있다.
    지역을 찾지 못하거나 지정 시각이 예보 범위를 벗어나면 ValueError를 발생시킨다.
    """
    location = location.strip()
    if len(location) < 2:
        raise ValueError("조회할 지역명을 두 글자 이상 입력해 주세요.")
    if at is not None and at.utcoffset() is None:
        raise ValueError("예보 시각에는 시간대를 포함해 주세요.")

    search_params: dict[str, str | float | int] = {"name": location, "count": 1, "language": "ko"}
    if country_code is not None:
        code = country_code.strip().upper()
        if len(code) != 2 or not code.isascii() or not code.isalpha():
            raise ValueError("국가 코드는 KR처럼 영문 두 글자로 입력해 주세요.")
        search_params["countryCode"] = code
    matches = _fetch_json(_GEOCODING_URL, search_params).get("results", [])
    alias = _KOREAN_CITY_ALIASES.get(location)
    if matches == [] and alias is not None and search_params.get("countryCode") in (None, "KR"):
        search_params.update(name=alias, countryCode="KR")
        matches = _fetch_json(_GEOCODING_URL, search_params).get("results", [])
    if not isinstance(matches, list):
        raise WeatherLookupError("지역 검색 응답의 형식이 올바르지 않습니다.")
    if not matches:
        raise ValueError(f"지역을 찾을 수 없습니다. ({location})")

    try:
        params: dict[str, str | float | int] = {
            "latitude": matches[0]["latitude"],
            "longitude": matches[0]["longitude"],
            "temperature_unit": "celsius",
            "timezone": "GMT",
        }
    except (KeyError, TypeError) as exc:
        raise WeatherLookupError("지역 검색 응답에 좌표가 없습니다.") from exc

    fields = ",".join(_WEATHER_FIELDS)
    if at is None:
        params["current"] = fields
    else:
        params.update(hourly=fields, forecast_days=16)
    forecast = _fetch_json(_FORECAST_URL, params)

    try:
        if at is None:
            values = forecast["current"]
        else:
            hour_utc = at.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
            hour_key = hour_utc.strftime("%Y-%m-%dT%H:%M")
            hourly = forecast["hourly"]
            try:
                index = hourly["time"].index(hour_key)
            except ValueError:
                raise ValueError("요청한 시각이 시간별 예보 범위를 벗어났습니다.") from None
            values = {field: hourly[field][index] for field in _WEATHER_FIELDS}
        temperature, feels_like, weather_code = (values[field] for field in _WEATHER_FIELDS)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise WeatherLookupError("날씨 조회 응답에 필요한 정보가 없습니다.") from exc

    try:
        return WeatherInfo(
            temperature_c=temperature,
            feels_like_c=feels_like,
            conditions=_WEATHER_CONDITIONS.get(weather_code),
            location_name=_place_name(matches[0]),
            target_time=at.isoformat() if at is not None else None,
        )
    except (TypeError, ValueError) as exc:
        raise WeatherLookupError("날씨 조회 응답에 유효한 기온 또는 날씨 상태가 없습니다.") from exc
