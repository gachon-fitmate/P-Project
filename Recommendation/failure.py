"""최종 실패를 한곳에서 기록하고 알림 대상이면 알림 처리기로 넘긴다.

DataBase/ui.py의 최상위 예외 처리에서 report_failure()를 호출한다.
메일 발송(7단계)은 set_alert_handler()로 처리기를 등록해 연결한다.
"""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from app_tracing import redact
from DataBase.Scripts.clients import ConfigurationError

from .errors import RecommendationError

logger = logging.getLogger(__name__)

_CONTEXT_ATTR = "_recommendation_failure_context"
_EMPTY_TRACE_ID = "0" * 32  # 추적이 꺼져 있거나 샘플링되지 않은 요청
_MAX_MESSAGE_LENGTH = 300


@dataclass(frozen=True)
class FailureReport:
    """담당자 알림과 로그에 쓰는 최종 실패 정보. 사용자 요청 문장은 담지 않는다."""

    occurred_at: datetime
    endpoint: str
    status: int
    node: str | None
    error_type: str
    service: str | None
    message: str
    trace_id: str | None
    alert: bool

    @property
    def fingerprint(self) -> str:
        """같은 오류를 묶는 기준: 요청 경로 + 실패 단계 + 오류 종류 + 서비스."""
        return f"{self.endpoint}|{self.node}|{self.error_type}|{self.service}"

    def as_dict(self) -> dict:
        data = asdict(self)
        data["occurred_at"] = self.occurred_at.isoformat()
        return data


AlertHandler = Callable[[FailureReport], None]
_alert_handler: AlertHandler | None = None


def set_alert_handler(handler: AlertHandler | None) -> None:
    """알림 처리기를 등록한다. None이면 알림을 보내지 않는다(기본값)."""
    global _alert_handler
    _alert_handler = handler


def attach_context(exc: BaseException, *, node: str | None, trace_id: str | None) -> None:
    """추천 그래프가 실패 노드와 Langfuse trace ID를 예외에 남긴다."""
    if trace_id == _EMPTY_TRACE_ID:
        trace_id = None
    try:
        setattr(exc, _CONTEXT_ATTR, {"node": node, "trace_id": trace_id})
    except AttributeError, TypeError:
        pass  # 속성을 붙일 수 없는 예외는 문맥 없이 보고한다.


def _should_alert(exc: BaseException) -> bool:
    if isinstance(exc, RecommendationError):
        return exc.alert
    # 설정 오류와 분류되지 않은 예외는 운영 문제이므로 알린다.
    return True


def _message(exc: BaseException) -> str:
    text = redact(str(exc)) or type(exc).__name__
    return text if len(text) <= _MAX_MESSAGE_LENGTH else text[:_MAX_MESSAGE_LENGTH] + "…"


def build_report(exc: BaseException, *, status: int, endpoint: str) -> FailureReport:
    context = getattr(exc, _CONTEXT_ATTR, None) or {}
    if isinstance(exc, ConfigurationError):
        service = "config"
    else:
        service = getattr(exc, "service", None) if isinstance(exc, RecommendationError) else None
    return FailureReport(
        occurred_at=datetime.now(UTC),
        endpoint=endpoint,
        status=status,
        node=context.get("node"),
        error_type=type(exc).__name__,
        service=service,
        message=_message(exc),
        trace_id=context.get("trace_id"),
        alert=_should_alert(exc),
    )


def report_failure(exc: BaseException, *, status: int, endpoint: str) -> FailureReport | None:
    """최종 실패를 로그로 남기고 알림 대상이면 등록된 처리기로 넘긴다.

    보고나 알림 처리에서 난 오류는 사용자 응답에 영향을 주지 않도록 로그만 남긴다.
    """
    try:
        return _report(exc, status=status, endpoint=endpoint)
    except Exception:
        logger.exception("실패 보고 중 오류 (원래 오류: %s)", type(exc).__name__)
        return None


def _report(exc: BaseException, *, status: int, endpoint: str) -> FailureReport:
    report = build_report(exc, status=status, endpoint=endpoint)
    summary = (
        "요청 실패 endpoint=%s status=%s node=%s error=%s service=%s trace=%s alert=%s message=%s"
    )
    args = (
        report.endpoint,
        report.status,
        report.node,
        report.error_type,
        report.service,
        report.trace_id,
        report.alert,
        report.message,
    )
    if not report.alert:
        logger.info(summary, *args)
        return report
    # 분류되지 않은 예외는 원인 파악을 위해 traceback을 함께 남긴다.
    expected = isinstance(exc, (RecommendationError, ConfigurationError))
    logger.error(summary, *args, exc_info=None if expected else exc)
    if _alert_handler is not None:
        try:
            _alert_handler(report)
        except Exception:
            logger.exception("알림 처리 실패: %s", report.fingerprint)
    return report
