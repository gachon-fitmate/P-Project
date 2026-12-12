"""Open-Meteo에서 코디 추천에 사용할 현재 날씨와 시간별 예보를 조회한다.

지역 이름 → 좌표는 카카오 로컬 API(KAKAO_REST_API_KEY가 있을 때)를 먼저, 없거나 실패하면
Open-Meteo 지역 검색을 쓴다.
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from dotenv import load_dotenv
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
# 지역 검색(Open-Meteo, GeoNames 기반)은 짧은 한국어 이름을 엉뚱한 곳으로 찾는 경우가 많다.
# 예: '부산' → 충청북도의 산, '대구'·'인천' → 전라남도의 마을, '강남구' → 충청남도의 고개.
# 도(道) 같은 넓은 행정구역은 아예 검색되지 않는다. 그래서 자주 쓰는 이름은 아래 표에서
# 실제로 검색되는 이름으로 바꿔 찾는다(2026-12 실제 검색으로 확인한 값).
# 값: (검색할 이름, 화면에 보일 지역 이름 | None=검색 결과 이름 그대로)
_SEOUL = ("Seoul", None)
_KOREAN_PLACE_ALIASES: dict[str, tuple[str, str | None]] = {
    # 특별시·광역시·특별자치시
    **dict.fromkeys(("서울", "서울시", "서울특별시"), _SEOUL),
    **dict.fromkeys(("부산", "부산시", "부산광역시"), ("Busan", None)),
    **dict.fromkeys(("대구", "대구시", "대구광역시"), ("Daegu", None)),
    **dict.fromkeys(("인천", "인천시", "인천광역시"), ("Incheon", None)),
    **dict.fromkeys(("광주", "광주시", "광주광역시"), ("광주광역시", None)),
    **dict.fromkeys(("대전", "대전시", "대전광역시"), ("대전광역시", None)),
    **dict.fromkeys(("울산", "울산시", "울산광역시"), ("울산광역시", None)),
    **dict.fromkeys(("세종", "세종시", "세종특별자치시"), ("Sejong", None)),
    # 주요 도시
    **dict.fromkeys(("제주", "제주시"), ("제주시", None)),
    **dict.fromkeys(("서귀포", "서귀포시"), ("Seogwipo", "제주특별자치도 서귀포시")),
    **dict.fromkeys(("포항", "포항시"), ("Pohang", None)),
    **dict.fromkeys(("수원", "수원시"), ("수원시", None)),
    **dict.fromkeys(("청주", "청주시"), ("청주시", None)),
    **dict.fromkeys(("춘천", "춘천시"), ("춘천시", None)),
    **dict.fromkeys(("강릉", "강릉시"), ("강릉시", None)),
    **dict.fromkeys(("전주", "전주시"), ("전주시", None)),
    **dict.fromkeys(("창원", "창원시"), ("창원시", None)),
    **dict.fromkeys(("안동", "안동시"), ("안동시", None)),
    **dict.fromkeys(("성남", "성남시"), ("성남시", None)),
    **dict.fromkeys(("홍성", "홍성군"), ("Hongseong", "충청남도 홍성군")),
    **dict.fromkeys(("무안", "무안군"), ("Muan", "전라남도 무안군")),
    **dict.fromkeys(("해운대", "해운대구"), ("Busan", None)),
    **dict.fromkeys(("강남", "홍대"), _SEOUL),
    # 서울의 구(다른 시에 같은 이름이 없는 구만): 서울 날씨를 쓰고 이름은 구까지 보여 준다.
    **{
        gu: ("Seoul", f"서울특별시 {gu}")
        for gu in (
            "강남구", "강동구", "강북구", "관악구", "광진구", "구로구", "금천구",
            "노원구", "도봉구", "동대문구", "동작구", "마포구", "서대문구", "서초구",
            "성동구", "성북구", "송파구", "양천구", "영등포구", "용산구", "은평구",
            "종로구", "중랑구",
        )
    },
}  # fmt: skip
# 도(道)·권역처럼 넓은 지역: 날씨는 한 지점의 값이므로 대표 도시의 날씨를 쓴다.
# 카카오 검색을 쓸 수 있을 때도 이 이름들은 아래 대표 도시로 찾는다.
_KOREAN_AREA_ALIASES: dict[str, tuple[str, str | None]] = {
    # 도: 도청 소재지
    **dict.fromkeys(("강원", "강원도", "강원특별자치도"), ("춘천시", None)),
    **dict.fromkeys(("경기", "경기도"), ("수원시", None)),
    **dict.fromkeys(("충북", "충청북도"), ("청주시", None)),
    **dict.fromkeys(("충남", "충청남도"), ("Hongseong", "충청남도 홍성군")),
    **dict.fromkeys(("전북", "전라북도", "전북특별자치도"), ("전주시", None)),
    **dict.fromkeys(("전남", "전라남도"), ("Muan", "전라남도 무안군")),
    **dict.fromkeys(("경북", "경상북도"), ("안동시", None)),
    **dict.fromkeys(("경남", "경상남도"), ("창원시", None)),
    **dict.fromkeys(("제주도", "제주특별자치도"), ("제주시", None)),
    # 남도·북도를 묶어 부르는 이름: 그 권역의 가장 큰 도시 날씨를 쓴다.
    # ('전라도'를 그대로 찾으면 충청남도의 작은 마을이 나온다.)
    "충청도": ("대전광역시", None),
    "전라도": ("광주광역시", None),
    "경상도": ("Daegu", None),
}
_KOREAN_PLACE_ALIASES.update(_KOREAN_AREA_ALIASES)

# 카카오 로컬 API: 한국 주소·장소 이름을 정확히 찾는다. 키(KAKAO_REST_API_KEY)가 있을 때만
# 먼저 쓰고, 키가 없거나 실패하면 위의 Open-Meteo 검색으로 대신 찾는다.
_KAKAO_ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"
_KAKAO_KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)
# 도시·행정 중심지를 나타내는 GeoNames 코드. 이름만 같은 산·고개·작은 마을보다 먼저 고른다.
_ADMIN_FEATURES = ("PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4")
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


def _search(name: str, country_code: str | None) -> list:
    params: dict[str, str | int] = {"name": name, "count": 10, "language": "ko"}
    if country_code is not None:
        params["countryCode"] = country_code
    matches = _fetch_json(_GEOCODING_URL, params).get("results", [])
    if not isinstance(matches, list):
        raise WeatherLookupError("지역 검색 응답의 형식이 올바르지 않습니다.")
    return matches


def _best(matches: list) -> dict | None:
    """도시·행정 중심지가 있으면 그것을(인구가 많은 순), 없으면 첫 결과를 고른다."""
    admin = [
        match
        for match in matches
        if isinstance(match, dict) and match.get("feature_code") in _ADMIN_FEATURES
    ]
    if admin:
        return max(admin, key=lambda match: match.get("population") or 0)
    return matches[0] if matches else None


def _candidates(location: str, korean: bool) -> list[tuple[str, str | None]]:
    """검색해 볼 (이름, 화면 이름) 목록. 앞에서부터 찾아지는 첫 이름을 쓴다.

    1. 변환표에 있는 이름  2. 입력 그대로  3. '시'를 붙이거나 뗀 이름
    4. '서울 강남구'처럼 띄어 쓴 주소면 뒤의 낱말부터 같은 순서로
    """
    names: list[tuple[str, str | None]] = []

    def add(name: str) -> None:
        if korean and name in _KOREAN_PLACE_ALIASES:
            names.append(_KOREAN_PLACE_ALIASES[name])
        names.append((name, None))
        if korean and len(name) >= 2:
            names.append((name[:-1], None) if name.endswith("시") else (f"{name}시", None))

    add(location)
    words = location.split()
    for word in reversed(words if len(words) > 1 else []):
        add(word)
    unique: list[tuple[str, str | None]] = []
    for entry in names:
        if len(entry[0]) >= 2 and entry[0] not in [name for name, _ in unique]:
            unique.append(entry)
    return unique


def _find_place(location: str, country_code: str | None) -> tuple[dict | None, str | None]:
    """지역 이름으로 좌표가 있는 검색 결과와 화면에 보일 이름을 찾는다. 없으면 (None, None)."""
    korean = country_code in (None, "KR")
    for name, display in _candidates(location, korean):
        # 입력 그대로가 아닌 이름(변환표, '시' 붙이기/떼기, 띄어 쓴 낱말)은 한국 안에서만 찾는다.
        original = name == location and display is None
        code = "KR" if korean and not original else country_code
        match = _best(_search(name, code))
        if match is not None:
            return match, display
    return None, None


def _kakao_key() -> str | None:
    load_dotenv(_PROJECT_ROOT / ".env", override=False)
    return os.getenv("KAKAO_REST_API_KEY", "").strip() or None


def _kakao_documents(url: str, query: str, key: str) -> list:
    request = Request(
        f"{url}?{urlencode({'query': query, 'size': 5})}",
        headers={"Authorization": f"KakaoAK {key}"},
    )
    with urlopen(request, timeout=WEATHER_TIMEOUT) as response:
        payload = json.load(response)
    documents = payload.get("documents") if isinstance(payload, dict) else None
    if not isinstance(documents, list):
        raise ValueError("카카오 지역 검색 응답의 형식이 올바르지 않습니다.")
    return documents


def _region_name(address: str) -> str:
    """'서울 송파구 잠실동 40-1' → '서울 송파구 잠실동'. 지번·건물 번호는 뺀다."""
    words = address.split()
    return " ".join(w for w in words if w != "산" and not any(c.isdigit() for c in w))


def _kakao_place(location: str) -> tuple[dict | None, str | None]:
    """카카오 로컬 API로 좌표와 화면에 보일 이름을 찾는다.

    주소 검색('경기도 수원시', '분당구', '역삼동')을 먼저, 없으면 장소 검색('가천대', '광안리')을
    한다. 키가 없거나 검색이 실패하면 (None, None)을 돌려줘 Open-Meteo 검색으로 넘긴다.
    """
    key = _kakao_key()
    if key is None:
        return None, None
    try:
        for url in (_KAKAO_ADDRESS_URL, _KAKAO_KEYWORD_URL):
            for document in _kakao_documents(url, location, key):
                if not isinstance(document, dict):
                    continue
                try:
                    match = {"latitude": float(document["y"]), "longitude": float(document["x"])}
                except KeyError, TypeError, ValueError:
                    continue
                region = _region_name(str(document.get("address_name") or ""))
                place = document.get("place_name")
                if isinstance(place, str) and place and region:
                    return match, f"{place}({region})"
                return match, (place if isinstance(place, str) and place else region) or None
    except HTTPError as exc:
        # 401·403: 키가 틀렸거나 카카오맵 사용 설정이 꺼져 있음, 429: 사용량 초과
        logger.warning("카카오 지역 검색이 HTTP %s로 실패해 Open-Meteo로 찾습니다.", exc.code)
    except (OSError, ValueError) as exc:
        logger.warning("카카오 지역 검색이 실패해 Open-Meteo로 찾습니다. (%s)", type(exc).__name__)
    return None, None


def get_weather(
    location: str,
    *,
    at: datetime | None = None,
    country_code: str | None = None,
) -> WeatherInfo:
    """지역명의 좌표에서 현재 날씨 또는 지정 시간의 예보를 반환한다.

    좌표는 country_code가 KR이면 카카오 로컬 API(키가 있을 때)로 먼저 찾고, 없으면
    Open-Meteo 지역 검색으로 찾는다.
    at은 시간대가 포함된 datetime이며, 해당 시각을 포함하는 시간의 예보를 사용한다.
    country_code에는 KR 같은 ISO 국가 코드로 지역 검색 범위를 지정할 수 있다.
    지역을 찾지 못하거나 지정 시각이 예보 범위를 벗어나면 ValueError를 발생시킨다.
    """
    location = location.strip()
    if len(location) < 2:
        raise ValueError("조회할 지역명을 두 글자 이상 입력해 주세요.")
    if at is not None and at.utcoffset() is None:
        raise ValueError("예보 시각에는 시간대를 포함해 주세요.")

    code = None
    if country_code is not None:
        code = country_code.strip().upper()
        if len(code) != 2 or not code.isascii() or not code.isalpha():
            raise ValueError("국가 코드는 KR처럼 영문 두 글자로 입력해 주세요.")
    match = display = None
    # 한국 안에서 찾을 때는 카카오를 먼저 쓴다. 도·권역 이름은 대표 도시 표로 찾는다.
    if code == "KR" and location not in _KOREAN_AREA_ALIASES:
        match, display = _kakao_place(location)
    if match is None:
        match, display = _find_place(location, code)
    if match is None:
        raise ValueError(f"지역을 찾을 수 없습니다. ({location})")

    try:
        params: dict[str, str | float | int] = {
            "latitude": match["latitude"],
            "longitude": match["longitude"],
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
            location_name=display or _place_name(match),
            target_time=at.isoformat() if at is not None else None,
        )
    except (TypeError, ValueError) as exc:
        raise WeatherLookupError("날씨 조회 응답에 유효한 기온 또는 날씨 상태가 없습니다.") from exc
