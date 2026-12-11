import os
import unittest
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

import Recommendation.failure as failure
from Recommendation.alerts import (
    AlertSettings,
    EmailAlerter,
    install_email_alerts,
    send_via_smtp,
)
from Recommendation.failure import FailureReport

# 실제 .env 값은 쓰지 않는다. 모든 테스트는 가짜 설정과 가짜 발송기를 쓴다.
_ENV = {
    "ALERT_SMTP_USERNAME": "sender@example.com",
    "ALERT_SMTP_PASSWORD": "abcdefghijklmnop",
    "ALERT_EMAIL_TO": "ops@example.com, dev@example.com",
}
_SETTINGS = AlertSettings(
    username="sender@example.com", password="pw", recipients=("ops@example.com",)
)


def _report(node="fetch_weather", error_type="TransientServiceError", trace_id="t" * 32):
    return FailureReport(
        occurred_at=datetime(2026, 12, 11, 5, 32, 5, tzinfo=UTC),
        endpoint="/api/outfit",
        status=503,
        node=node,
        error_type=error_type,
        service="weather",
        message="Open-Meteo 날씨 조회 연결 실패",
        trace_id=trace_id,
        alert=True,
    )


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class SettingsTests(unittest.TestCase):
    def test_reads_required_values_and_defaults(self):
        settings = AlertSettings.from_env(_ENV)
        self.assertEqual(settings.password, "abcdefghijklmnop")
        self.assertEqual(settings.recipients, ("ops@example.com", "dev@example.com"))
        self.assertEqual((settings.host, settings.port), ("smtp.gmail.com", 587))
        self.assertEqual(settings.throttle_seconds, 15 * 60)
        self.assertNotIn("abcdefghijklmnop", repr(settings))

    def test_missing_required_value_disables_alerts(self):
        for key in _ENV:
            with self.subTest(missing=key):
                self.assertIsNone(AlertSettings.from_env({**_ENV, key: " "}))

    def test_invalid_optional_values(self):
        for extra in ({"ALERT_SMTP_PORT": "abc"}, {"ALERT_THROTTLE_MINUTES": "0"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                AlertSettings.from_env({**_ENV, **extra})
        settings = AlertSettings.from_env({**_ENV, "ALERT_THROTTLE_MINUTES": "5"})
        self.assertEqual(settings.throttle_seconds, 300)


class EmailAlerterTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.clock = FakeClock()
        self.alerter = EmailAlerter(
            _SETTINGS,
            send=self.sent.append,
            clock=self.clock,
            trace_url=lambda trace_id: f"https://langfuse.test/traces/{trace_id}",
        )

    def test_first_failure_is_sent_immediately_with_details(self):
        self.alerter.handle(_report())
        self.assertEqual(len(self.sent), 1)
        message = self.sent[0]
        self.assertEqual(
            message["Subject"], "[FitMate] 오류 알림 · fetch_weather · TransientServiceError"
        )
        self.assertEqual(
            (message["From"], message["To"]), ("sender@example.com", "ops@example.com")
        )
        body = message.get_content()
        for text in (
            "2026-12-11 14:32:05 KST",
            "실패 단계: fetch_weather (날씨 조회)",
            "오류 종류: TransientServiceError",
            "서비스: weather",
            "내용: Open-Meteo 날씨 조회 연결 실패",
            "https://langfuse.test/traces/" + "t" * 32,
        ):
            self.assertIn(text, body)

    def test_same_error_is_throttled_then_summarized(self):
        self.alerter.handle(_report())
        self.clock.now += 60
        self.alerter.handle(_report())
        self.alerter.handle(_report())
        self.assertEqual(len(self.sent), 1)
        self.clock.now += 15 * 60
        self.alerter.flush_due()
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(self.sent[1]["Subject"].endswith("· 15분간 2건 추가"))
        self.assertIn("같은 오류가 2건 더 발생했습니다", self.sent[1].get_content())
        # 오류가 멈추면 다음 간격이 끝나도 메일을 보내지 않는다.
        self.clock.now += 15 * 60
        self.alerter.flush_due()
        self.assertEqual(len(self.sent), 2)
        self.alerter.handle(_report())
        self.assertEqual(len(self.sent), 3)

    def test_different_errors_are_sent_separately(self):
        self.alerter.handle(_report(node="fetch_weather"))
        self.alerter.handle(_report(node="retrieve_candidates"))
        self.alerter.handle(_report(node="fetch_weather", error_type="RecommendationConfigError"))
        self.assertEqual(len(self.sent), 3)

    def test_missing_trace_and_environment_label(self):
        alerter = EmailAlerter(
            AlertSettings(
                username="s@example.com",
                password="pw",
                recipients=("o@example.com",),
                environment="production",
            ),
            send=self.sent.append,
            trace_url=lambda trace_id: self.fail("추적이 없으면 링크를 만들지 않는다"),
        )
        alerter.handle(_report(trace_id=None))
        self.assertTrue(self.sent[0]["Subject"].startswith("[FitMate·production]"))
        self.assertIn("추적이 꺼져 있거나", self.sent[0].get_content())

    def test_send_failure_is_logged_not_raised(self):
        alerter = EmailAlerter(_SETTINGS, send=MagicMock(side_effect=OSError("down")))
        with self.assertLogs("Recommendation.alerts", level="ERROR") as logs:
            alerter.handle(_report())
        self.assertIn("OSError", logs.output[0])

    def test_background_thread_sends_submitted_reports(self):
        alerter = EmailAlerter(_SETTINGS, send=self.sent.append, trace_url=lambda _: None)
        alerter.start()
        alerter.submit(_report())
        alerter.close()
        self.assertEqual(len(self.sent), 1)


class SmtpTests(unittest.TestCase):
    def test_starttls_on_587_and_ssl_on_465(self):
        message = EmailAlerter(_SETTINGS, send=lambda m: None, trace_url=lambda _: None)
        built = message.build_message(_report(), repeated=0)
        with patch("Recommendation.alerts.smtplib") as smtplib:
            send_via_smtp(_SETTINGS, built)
            smtp = smtplib.SMTP.return_value
            smtplib.SMTP.assert_called_once_with("smtp.gmail.com", 587, timeout=15.0)
            smtp.starttls.assert_called_once()
            smtp.auth.assert_called_once_with("PLAIN", smtp.auth_plain)
            self.assertEqual((smtp.user, smtp.password), ("sender@example.com", "pw"))
            smtp.send_message.assert_called_once_with(built)
        ssl_settings = AlertSettings(
            username="sender@example.com", password="pw", recipients=("o@example.com",), port=465
        )
        with patch("Recommendation.alerts.smtplib") as smtplib:
            send_via_smtp(ssl_settings, built)
            smtplib.SMTP.assert_not_called()
            smtplib.SMTP_SSL.return_value.starttls.assert_not_called()
            smtplib.SMTP_SSL.return_value.send_message.assert_called_once_with(built)


class InstallTests(unittest.TestCase):
    def tearDown(self):
        failure.set_alert_handler(None)

    def test_without_settings_alerts_stay_off(self):
        failure.set_alert_handler(MagicMock())
        with self.assertLogs("Recommendation.alerts", level="INFO"):
            self.assertIsNone(install_email_alerts(env={}))
        self.assertIsNone(failure._alert_handler)

    def test_with_settings_registers_background_alerter(self):
        with (
            patch("Recommendation.alerts.atexit.register"),
            self.assertLogs("Recommendation.alerts", level="INFO"),
        ):
            alerter = install_email_alerts(env=_ENV)
        try:
            self.assertEqual(failure._alert_handler, alerter.submit)
        finally:
            alerter.close()


if __name__ == "__main__":
    unittest.main()
