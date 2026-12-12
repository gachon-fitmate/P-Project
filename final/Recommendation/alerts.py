"""최종 실패 알림을 Gmail SMTP로 담당자에게 보낸다 (7단계).

- 요청 스레드는 큐에 넣기만 하고, 백그라운드 스레드 하나가 메일을 보낸다.
- 같은 오류(FailureReport.fingerprint)는 처음 한 번 바로 보내고, 이후 간격(기본 15분)
  동안은 건수만 센다. 간격이 끝났을 때 그 사이 건수가 있으면 요약 메일을 한 번 보낸다.
- 설정 ALERT_SMTP_USERNAME, ALERT_SMTP_PASSWORD, ALERT_EMAIL_TO 중 하나라도 비어 있으면
  알림을 켜지 않는다(로컬·CI·테스트).
"""

import atexit
import logging
import os
import queue
import smtplib
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

from app_tracing import redact

from .failure import FailureReport, set_alert_handler

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_KST = timezone(timedelta(hours=9), "KST")
_SMTP_TIMEOUT = 15.0
_QUEUE_SIZE = 1000
_MAX_WAIT = 60.0  # 처리할 일이 없어도 이 간격으로 깨어나 요약 메일 시점을 확인한다
_STOP = object()

_NODE_LABELS = {
    "review_intent": "코디 요청 확인",
    "load_selected_clothing": "선택한 옷 조회",
    "fetch_weather": "날씨 조회",
    "analyze_intent": "요청 의도 분석",
    "generate_outfit_plan": "코디 조건 생성",
    "retrieve_candidates": "보유 의류 검색",
    "select_outfits": "코디 조합",
    "save_recommendation": "추천 결과 구성(사진 URL)",
}


@dataclass(frozen=True)
class AlertSettings:
    username: str
    password: str = field(repr=False)
    recipients: tuple[str, ...]
    host: str = "smtp.gmail.com"
    port: int = 587
    throttle_seconds: float = 15 * 60
    environment: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AlertSettings | None":
        """필수 값이 하나라도 비어 있으면 None. 선택 값이 잘못되면 ValueError."""
        username = env.get("ALERT_SMTP_USERNAME", "").strip()
        password = env.get("ALERT_SMTP_PASSWORD", "").strip()
        recipients = tuple(
            address.strip()
            for address in env.get("ALERT_EMAIL_TO", "").split(",")
            if address.strip()
        )
        if not (username and password and recipients):
            return None
        try:
            port = int(env.get("ALERT_SMTP_PORT", "").strip() or 587)
            minutes = float(env.get("ALERT_THROTTLE_MINUTES", "").strip() or 15)
        except ValueError:
            raise ValueError(
                "ALERT_SMTP_PORT는 정수, ALERT_THROTTLE_MINUTES는 숫자여야 합니다."
            ) from None
        if not 1 <= port <= 65535 or minutes <= 0:
            raise ValueError("ALERT_SMTP_PORT 또는 ALERT_THROTTLE_MINUTES 값을 확인해 주세요.")
        return cls(
            username=username,
            password=password,
            recipients=recipients,
            host=env.get("ALERT_SMTP_HOST", "").strip() or "smtp.gmail.com",
            port=port,
            throttle_seconds=minutes * 60,
            environment=env.get("LANGFUSE_TRACING_ENVIRONMENT", "").strip() or None,
        )


def send_via_smtp(settings: AlertSettings, message: EmailMessage) -> None:
    """465는 SSL, 그 밖의 포트(587 등)는 STARTTLS로 연결해 보낸다."""
    context = ssl.create_default_context()
    if settings.port == 465:
        smtp = smtplib.SMTP_SSL(
            settings.host, settings.port, timeout=_SMTP_TIMEOUT, context=context
        )
    else:
        smtp = smtplib.SMTP(settings.host, settings.port, timeout=_SMTP_TIMEOUT)
    with smtp:
        if settings.port != 465:
            smtp.starttls(context=context)
        _login_plain(smtp, settings.username, settings.password)
        smtp.send_message(message)


def _login_plain(smtp: smtplib.SMTP, username: str, password: str) -> None:
    """AUTH PLAIN 한 가지로만 로그인한다.

    smtplib.login()은 첫 방식이 거부되면 다른 방식으로 다시 시도하는데, Gmail은 첫 거부
    뒤 연결을 끊는다. 그러면 실제 원인(535 계정·앱 비밀번호 거부)이 가려지고
    SMTPServerDisconnected만 남으므로, 한 방식만 써서 535를 그대로 드러낸다.
    """
    smtp.ehlo_or_helo_if_needed()
    smtp.user, smtp.password = username, password
    try:
        smtp.auth("PLAIN", smtp.auth_plain)
    except smtplib.SMTPAuthenticationError as exc:
        raise smtplib.SMTPAuthenticationError(
            exc.smtp_code,
            "로그인 거부: ALERT_SMTP_USERNAME(Gmail 주소)과 ALERT_SMTP_PASSWORD"
            "(2단계 인증 후 만든 앱 비밀번호)를 확인하세요.",
        ) from exc


def _langfuse_trace_url(trace_id: str) -> str | None:
    """Langfuse trace 링크. 프로젝트 ID 조회에 네트워크를 쓰므로 백그라운드에서만 호출한다."""
    try:
        from app_tracing import langfuse

        return langfuse.get_trace_url(trace_id=trace_id)
    except Exception:
        logger.warning("Langfuse trace 링크 생성 실패", exc_info=True)
        return None


@dataclass
class _Window:
    opened_at: float
    suppressed: int = 0
    last: FailureReport | None = None


class EmailAlerter:
    def __init__(
        self,
        settings: AlertSettings,
        *,
        send: Callable[[EmailMessage], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        trace_url: Callable[[str], str | None] = _langfuse_trace_url,
    ):
        self.settings = settings
        self._send = send or (lambda message: send_via_smtp(settings, message))
        self._clock = clock
        self._trace_url = trace_url
        self._windows: dict[str, _Window] = {}
        self._queue: queue.Queue = queue.Queue(maxsize=_QUEUE_SIZE)
        self._thread: threading.Thread | None = None

    # ── 요청 스레드에서 호출 ──
    def submit(self, report: FailureReport) -> None:
        """failure.set_alert_handler()에 등록하는 처리기. 큐에 넣기만 한다."""
        try:
            self._queue.put_nowait(report)
        except queue.Full:
            logger.warning("알림 큐가 가득 차 알림을 버렸습니다: %s", report.fingerprint)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="alert-mail", daemon=True)
        self._thread.start()

    def close(self, timeout: float = 5.0) -> None:
        if self._thread is None:
            return
        self._queue.put(_STOP)
        self._thread.join(timeout)
        self._thread = None

    # ── 백그라운드 스레드에서만 호출 ──
    def _run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=self._next_wait())
            except queue.Empty:
                item = None
            if item is _STOP:
                return
            try:
                if item is not None:
                    self.handle(item)
                self.flush_due()
            except Exception:
                logger.exception("알림 처리 중 오류")

    def _next_wait(self) -> float:
        now = self._clock()
        waits = [
            window.opened_at + self.settings.throttle_seconds - now
            for window in self._windows.values()
        ]
        return max(0.1, min([_MAX_WAIT, *waits]))

    def handle(self, report: FailureReport) -> None:
        """처음 보는 오류는 바로 보내고, 간격 안에 다시 오면 건수만 센다."""
        self.flush_due()
        window = self._windows.get(report.fingerprint)
        if window is None:
            self._windows[report.fingerprint] = _Window(opened_at=self._clock())
            self._deliver(report, repeated=0)
        else:
            window.suppressed += 1
            window.last = report

    def flush_due(self) -> None:
        """간격이 끝난 오류 중 그 사이 건수가 있으면 요약 메일을 보낸다."""
        now = self._clock()
        for fingerprint, window in list(self._windows.items()):
            if now - window.opened_at < self.settings.throttle_seconds:
                continue
            if window.suppressed and window.last is not None:
                # 오류가 계속되면 간격마다 한 번씩 요약 메일을 보낸다.
                self._windows[fingerprint] = _Window(opened_at=now)
                self._deliver(window.last, repeated=window.suppressed)
            else:
                del self._windows[fingerprint]

    def _deliver(self, report: FailureReport, *, repeated: int) -> None:
        try:
            self._send(self.build_message(report, repeated=repeated))
            logger.info("알림 메일 발송: %s (추가 %d건)", report.fingerprint, repeated)
        except Exception as exc:
            logger.error("알림 메일 발송 실패: %s %s", type(exc).__name__, redact(str(exc)))

    def build_message(self, report: FailureReport, *, repeated: int) -> EmailMessage:
        minutes = round(self.settings.throttle_seconds / 60)
        where = report.node or report.endpoint
        prefix = (
            f"[FitMate·{self.settings.environment}]" if self.settings.environment else "[FitMate]"
        )
        subject = f"{prefix} 오류 알림 · {where} · {report.error_type}"
        if repeated:
            subject += f" · {minutes}분간 {repeated}건 추가"
        step = report.node or "-"
        if report.node in _NODE_LABELS:
            step = f"{report.node} ({_NODE_LABELS[report.node]})"
        trace = self._trace_url(report.trace_id) if report.trace_id else None
        count = (
            f"지난 {minutes}분 동안 같은 오류가 {repeated}건 더 발생했습니다 (아래는 마지막 건)."
            if repeated
            else "1건 (같은 오류가 이어지면 다음 메일에 건수를 모아 알려 드립니다)"
        )
        occurred = report.occurred_at.astimezone(_KST).strftime("%Y-%m-%d %H:%M:%S %Z")
        lines = [
            "코디 추천 서비스에서 재시도 후에도 해결되지 않은 오류가 발생했습니다.",
            "",
            f"발생 시각: {occurred}",
            f"요청 경로: {report.endpoint} (응답 {report.status})",
            f"실패 단계: {step}",
            f"오류 종류: {report.error_type}",
            f"서비스: {report.service or '-'}",
            f"내용: {report.message}",
            f"발생 건수: {count}",
            f"Langfuse: {trace or '추적이 꺼져 있거나 링크를 만들 수 없습니다.'}",
            "",
            f"같은 오류에 대한 메일은 {minutes}분에 한 번만 발송됩니다.",
        ]
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.settings.username
        message["To"] = ", ".join(self.settings.recipients)
        message.set_content("\n".join(lines))
        return message


def install_email_alerts(env: Mapping[str, str] | None = None) -> EmailAlerter | None:
    """서버 시작 시 호출한다. 설정이 있으면 메일 알림을 켜고 처리기를 등록한다."""
    if env is None:
        load_dotenv(_PROJECT_ROOT / ".env", override=False)
        env = os.environ
    try:
        settings = AlertSettings.from_env(env)
    except ValueError as exc:
        logger.error("알림 메일 설정 오류로 알림을 끕니다: %s", exc)
        settings = None
    if settings is None:
        set_alert_handler(None)
        logger.info(
            "알림 메일 꺼짐: ALERT_SMTP_USERNAME, ALERT_SMTP_PASSWORD, ALERT_EMAIL_TO를 확인하세요."
        )
        return None
    alerter = EmailAlerter(settings)
    alerter.start()
    set_alert_handler(alerter.submit)
    atexit.register(alerter.close)
    logger.info("알림 메일 켜짐: 받는 사람 %d명", len(settings.recipients))
    return alerter
