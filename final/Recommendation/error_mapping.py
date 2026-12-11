"""외부 라이브러리 예외를 추천 오류(errors.py)로 바꾼다.

재요청·알림 판단은 바뀐 오류의 retry, alert, service 속성으로 한다.
분류할 수 없는 예외는 그대로 반환하며, 호출자는 이를 예상하지 못한 오류로 처리한다.
메시지에는 응답 본문을 넣지 않고 예외 이름과 상태 코드만 남긴다.
"""

import httpx
import openai
from chromadb.errors import ChromaError
from chromadb.errors import NotFoundError as ChromaNotFoundError
from postgrest.exceptions import APIError as PostgrestAPIError
from storage3.exceptions import StorageApiError

from DataBase.Scripts.clients import ConfigurationError

from .errors import (
    IntentAnalysisFailed,
    RecommendationConfigError,
    RecommendationError,
    RecommendationUnavailable,
    TransientServiceError,
)
from .weather import WeatherLookupError

_TRANSIENT_STATUS = frozenset({408, 409, 429})
_OPENAI_CONFIG_ERRORS = (
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.BadRequestError,
    openai.NotFoundError,
    openai.UnprocessableEntityError,
)
_HTTPX_TRANSIENT_ERRORS = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)
_POSTGREST_CONFIG_CODES = frozenset({"401", "403", "42501"})


def _status(value) -> int | None:
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def _is_transient_status(status: int | None) -> bool:
    return status is not None and (status >= 500 or status in _TRANSIENT_STATUS)


def _label(exc: BaseException, status: int | str | None = None) -> str:
    name = type(exc).__name__
    return f"{name} ({status})" if status is not None else name


def _classify_openai(exc: openai.OpenAIError) -> RecommendationError | None:
    service = "openai"
    if isinstance(exc, openai.APIConnectionError):  # APITimeoutError 포함
        return TransientServiceError(f"OpenAI 연결 실패: {_label(exc)}", service=service)
    if isinstance(exc, openai.APIStatusError):
        if _is_transient_status(exc.status_code):
            return TransientServiceError(
                f"OpenAI 일시적 오류: {_label(exc, exc.status_code)}", service=service
            )
        if isinstance(exc, _OPENAI_CONFIG_ERRORS):
            return RecommendationConfigError(
                f"OpenAI 키·권한·모델 설정 오류: {_label(exc, exc.status_code)}", service=service
            )
        return RecommendationUnavailable(
            f"OpenAI 요청 실패: {_label(exc, exc.status_code)}", service=service
        )
    if isinstance(exc, openai.LengthFinishReasonError):
        return IntentAnalysisFailed(f"OpenAI 응답 미완료: {_label(exc)}", service=service)
    if isinstance(exc, openai.APIError):
        return RecommendationUnavailable(f"OpenAI 응답 오류: {_label(exc)}", service=service)
    return None


def _classify_supabase(exc: BaseException) -> RecommendationError | None:
    service = "supabase"
    if isinstance(exc, PostgrestAPIError):
        code = str(exc.code or "")
        if code in _POSTGREST_CONFIG_CODES or code.startswith("PGRST3"):
            return RecommendationConfigError(
                f"Supabase 권한·인증 오류: {_label(exc, code)}", service=service
            )
        # 프록시·게이트웨이 오류는 HTTP 상태(3자리)가, DB 오류는 SQLSTATE(5자리)가 code에 들어온다.
        http_status = _status(code) if len(code) == 3 else None
        if _is_transient_status(http_status):
            return TransientServiceError(
                f"Supabase 일시적 오류: {_label(exc, code)}", service=service
            )
        return RecommendationUnavailable(
            f"Supabase 요청 실패: {_label(exc, code)}", service=service
        )
    if isinstance(exc, StorageApiError):
        status = _status(exc.status)
        if _is_transient_status(status):
            return TransientServiceError(
                f"Supabase Storage 일시적 오류: {_label(exc, exc.status)}", service=service
            )
        return RecommendationUnavailable(
            f"Supabase Storage 요청 실패: {_label(exc, exc.status)}", service=service
        )
    if isinstance(exc, _HTTPX_TRANSIENT_ERRORS):
        return TransientServiceError(f"Supabase 연결 실패: {_label(exc)}", service=service)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if _is_transient_status(status):
            return TransientServiceError(
                f"Supabase 일시적 오류: {_label(exc, status)}", service=service
            )
        return RecommendationUnavailable(
            f"Supabase 요청 실패: {_label(exc, status)}", service=service
        )
    return None


def classify(exc: BaseException) -> BaseException:
    """exc를 추천 오류로 바꿔 반환한다. 분류할 수 없으면 exc를 그대로 반환한다.

    반환값이 새 오류이면 호출자는 `raise classify(exc) from exc`로 원래 예외를 연결한다.
    """
    if isinstance(exc, RecommendationError):
        return exc
    if isinstance(exc, ConfigurationError):
        return RecommendationConfigError(f"서버 설정 오류: {_label(exc)}", service="config")
    if isinstance(exc, WeatherLookupError):
        cls = TransientServiceError if exc.retryable else RecommendationUnavailable
        return cls(f"날씨 조회 실패: {_label(exc)}", service="weather")
    if isinstance(exc, openai.OpenAIError):
        return _classify_openai(exc) or exc
    if isinstance(exc, ChromaNotFoundError):
        return RecommendationConfigError(f"Chroma 컬렉션 없음: {_label(exc)}", service="chroma")
    if isinstance(exc, ChromaError):
        return RecommendationUnavailable(f"Chroma 오류: {_label(exc)}", service="chroma")
    return _classify_supabase(exc) or exc
