"""Tests for Gmail SMTP configuration, retry backoff, and council-wide notification triggers."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from council_portal.config import PortalConfig
from council_portal.db import get_connection, set_setting, transaction
from council_portal.initial_tasks import FORM_QUESTIONS
from council_portal.services.mail_service import (
    MAX_MAIL_ATTEMPTS,
    enqueue_mail_events,
    process_pending_mail,
)
from council_portal.services.members import save_member
from tests.test_helpers import WSGIClient, make_test_env


class MailNotificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg, self.app, self.guard = make_test_env()
        self.conn = get_connection(self.cfg)
        self.admin_id = save_member(
            self.conn, self.cfg,
            role="president", email="pres@gmail.com",
            sr_no="SR-PRES-1", name="President One", grade="12", section="A",
        )
        self.sup_sec_id = save_member(
            self.conn, self.cfg,
            role="student_support_sec", email="supsec@gmail.com",
            sr_no="SR-SUP-1", name="Support Sec", grade="12", section="B",
        )
        self.res_sec_id = save_member(
            self.conn, self.cfg,
            role="research_sec", email="ressec@gmail.com",
            sr_no="SR-RES-1", name="Research Sec", grade="12", section="C",
        )
        self.mentor_id = save_member(
            self.conn, self.cfg,
            role="mentor", email="mentor1@gmail.com",
            sr_no="SR-MEN-1", name="Mentor One", grade="11", section="A",
        )
        self.analyst_id = save_member(
            self.conn, self.cfg,
            role="analyst", email="analyst1@gmail.com",
            sr_no="SR-ANA-1", name="Analyst One", grade="11", section="B",
        )
        self.rep_id = save_member(
            self.conn, self.cfg,
            role="class_rep", email="rep1@gmail.com",
            sr_no="SR-REP-1", name="Rep One", grade="8", section="A",
        )

    def tearDown(self) -> None:
        self.conn.close()
        self.guard.cleanup()

    def _events(self, event_type: str):
        return self.conn.execute(
            "SELECT * FROM mail_events WHERE event_type=? ORDER BY created_at", (event_type,)
        ).fetchall()

    def test_welcome_email_enqueued_for_new_member(self) -> None:
        welcomes = self._events("member_welcome")
        recipients = {r["recipient_person_id"] for r in welcomes}
        self.assertEqual(
            recipients,
            {self.admin_id, self.sup_sec_id, self.res_sec_id, self.mentor_id, self.analyst_id, self.rep_id},
        )

    def test_smtp_starttls_and_ssl_delivery(self) -> None:
        smtp_cfg = PortalConfig(
            database_url=self.cfg.database_url,
            db_path=self.cfg.db_path,
            mail_transport="smtp",
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user="council@gmail.com",
            smtp_password="abcd efgh ijkl mnop",
            smtp_from_name="EIS Council",
        )
        self.assertTrue(smtp_cfg.smtp_configured)
        self.assertIn("council@gmail.com", smtp_cfg.effective_sender)

        with transaction(self.conn):
            self.conn.execute("UPDATE mail_events SET status='sent'")
            enqueue_mail_events(
                self.conn, smtp_cfg,
                event_type="test_smtp",
                event_key="smtp-587",
                recipient_person_ids=[self.mentor_id],
                subject="Test 587",
                next_action="Check portal",
                deep_link="/activity",
            )

        mock_server = MagicMock()
        with patch("council_portal.services.mail_service.smtplib.SMTP") as smtp_cls:
            smtp_cls.return_value.__enter__.return_value = mock_server
            with transaction(self.conn):
                stats = process_pending_mail(self.conn, smtp_cfg)
        self.assertEqual(stats["sent"], 1)
        smtp_cls.assert_called_once_with("smtp.gmail.com", 587, timeout=15)
        mock_server.starttls.assert_called_once()
        mock_server.login.assert_called_once_with("council@gmail.com", "abcd efgh ijkl mnop")
        mock_server.send_message.assert_called_once()

        # Also verify port 465 uses SMTP_SSL without starttls
        smtp_cfg.smtp_port = 465
        with transaction(self.conn):
            self.conn.execute("UPDATE mail_events SET status='sent'")
            enqueue_mail_events(
                self.conn, smtp_cfg,
                event_type="test_smtp_ssl",
                event_key="smtp-465",
                recipient_person_ids=[self.mentor_id],
                subject="Test 465",
                next_action="Check portal",
                deep_link="/activity",
            )
        mock_ssl = MagicMock()
        with patch("council_portal.services.mail_service.smtplib.SMTP_SSL") as ssl_cls:
            ssl_cls.return_value.__enter__.return_value = mock_ssl
            with transaction(self.conn):
                stats = process_pending_mail(self.conn, smtp_cfg)
        self.assertEqual(stats["sent"], 1)
        ssl_cls.assert_called_once_with("smtp.gmail.com", 465, timeout=15)
        mock_ssl.starttls.assert_not_called()
        mock_ssl.login.assert_called_once()
        mock_ssl.send_message.assert_called_once()

    def test_failed_mail_retries_with_backoff_until_max_attempts(self) -> None:
        with transaction(self.conn):
            ids = enqueue_mail_events(
                self.conn, self.cfg,
                event_type="test_retry",
                event_key="retry-1",
                recipient_person_ids=[self.mentor_id],
                subject="Retry test",
                next_action="Check",
                deep_link="/activity",
            )
        mail_id = ids[0]
        # Clear other pending welcome mails first
        with transaction(self.conn):
            self.conn.execute("UPDATE mail_events SET status='sent' WHERE mail_id<>?", (mail_id,))

        with transaction(self.conn):
            stats = process_pending_mail(
                self.conn, self.cfg,
                transport_override=lambda _row: ("failed", "temporary smtp error"),
            )
        self.assertEqual(stats["failed"], 1)
        row = self.conn.execute("SELECT status, attempts, next_retry_at FROM mail_events WHERE mail_id=?", (mail_id,)).fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["attempts"], 1)
        self.assertTrue(row["next_retry_at"])

        # Simulate due retry time reached
        with transaction(self.conn):
            self.conn.execute("UPDATE mail_events SET next_retry_at='2000-01-01T00:00:00+00:00' WHERE mail_id=?", (mail_id,))
        with transaction(self.conn):
            stats = process_pending_mail(self.conn, self.cfg)
        self.assertEqual(stats["sent"], 1)
        row = self.conn.execute("SELECT status, attempts, next_retry_at FROM mail_events WHERE mail_id=?", (mail_id,)).fetchone()
        self.assertEqual(row["status"], "sent")
        self.assertEqual(row["attempts"], 2)
        self.assertEqual(row["next_retry_at"], "")

        # Verify max attempts stops scheduling retries
        with transaction(self.conn):
            self.conn.execute(
                "UPDATE mail_events SET status='failed', attempts=?, next_retry_at='2000-01-01T00:00:00+00:00' WHERE mail_id=?",
                (MAX_MAIL_ATTEMPTS - 1, mail_id),
            )
        with transaction(self.conn):
            process_pending_mail(
                self.conn, self.cfg,
                transport_override=lambda _row: ("failed", "permanent error"),
            )
        row = self.conn.execute("SELECT attempts, next_retry_at FROM mail_events WHERE mail_id=?", (mail_id,)).fetchone()
        self.assertEqual(row["attempts"], MAX_MAIL_ATTEMPTS)
        self.assertEqual(row["next_retry_at"], "")

    def test_initial_task_submit_review_and_unlock_notifications(self) -> None:
        rep_client = WSGIClient(self.app)
        csrf_rep = rep_client.login("rep1@gmail.com")
        data = {
            "csrf_token": csrf_rep,
            "action": "submit",
            **{f"answer{i}": f"Answer {i}" for i in range(len(FORM_QUESTIONS["class_rep"]))},
        }
        status, _, _ = rep_client.post("/council/initial-tasks/class_rep/save", data=data)
        self.assertEqual(status, 303)
        submitted_mails = self._events("initial_task_submitted")
        self.assertTrue(any(r["recipient_person_id"] == self.admin_id for r in submitted_mails))

        task_row = self.conn.execute(
            "SELECT task_id FROM initial_tasks WHERE person_id=?", (self.rep_id,)
        ).fetchone()
        admin_client = WSGIClient(self.app)
        csrf_admin = admin_client.login("pres@gmail.com")
        status, _, _ = admin_client.post(
            f"/council/initial-tasks/view/{task_row['task_id']}/review",
            data={"csrf_token": csrf_admin, "decision": "accepted", "comment": "Well done"},
        )
        self.assertEqual(status, 303)
        accepted_mails = self._events("initial_task_accepted")
        self.assertEqual(len(accepted_mails), 1)
        self.assertEqual(accepted_mails[0]["recipient_person_id"], self.rep_id)
        self.assertIn("Well done", accepted_mails[0]["body_text"])

        # Unlock dashboard notification
        with transaction(self.conn):
            set_setting(self.conn, "access.initial_tasks_first", "on")
        status, _, _ = admin_client.post(
            "/access/unlock",
            data={"csrf_token": csrf_admin, "action": "unlock", "person_id": self.rep_id},
        )
        self.assertEqual(status, 303)
        unlock_mails = self._events("dashboard_unlocked")
        self.assertEqual(len(unlock_mails), 1)
        self.assertEqual(unlock_mails[0]["recipient_person_id"], self.rep_id)

    def test_mentoring_request_and_reschedule_cancel_notifications(self) -> None:
        rep_client = WSGIClient(self.app)
        csrf_rep = rep_client.login("rep1@gmail.com")
        status, _, _ = rep_client.post(
            "/council/mentoring/request",
            data={
                "csrf_token": csrf_rep,
                "grade": "8",
                "section": "A",
                "subject": "Mathematics",
                "topic": "Linear Equations",
                "details": "Word problems",
                "attendees": "Aarav, Diya",
            },
        )
        self.assertEqual(status, 303)
        req_mails = self._events("mentoring_request_submitted")
        self.assertEqual(len(req_mails), 1)
        self.assertEqual(req_mails[0]["recipient_person_id"], self.sup_sec_id)
