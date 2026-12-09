"""Security, RBAC, senior account reset, leadership inspection, fieldwork, and mail failure tests."""

from __future__ import annotations

import unittest
from urllib.parse import unquote

from council_portal.db import get_connection, transaction
from council_portal.seeds import seed_all
from council_portal.services.curriculum_service import apply_curriculum_rows, parse_curriculum_csv, preview_curriculum_rows
from council_portal.services.mail_service import (
    enqueue_mail_events,
    process_pending_mail,
    reconcile_ambiguous_mail,
    retry_failed_mail,
)
from council_portal.services.mentoring_service import create_mentoring_series
from tests.test_helpers import WSGIClient, make_test_env


class TestSecurityAndEdgeCases(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg, self.app, self.tmp = make_test_env()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_import_preview_and_apply_without_views(self) -> None:
        client = WSGIClient(self.app)
        form = {
            "csrf_token": client.login("res.sec1"),
            "csv_text": "grade,subject,chapter_title,subtopic\n8,Science,Light,Reflection",
        }
        path = "/council/curriculum/import"
        status, _, preview = client.post(path, data=form)
        self.assertEqual(status, 200)
        self.assertNotIn("<th>Book</th>", preview)
        self.assertNotIn("col_book", preview)
        self.assertIn("<th>Subtopic</th>", preview)
        self.assertIn("<td>Reflection</td>", preview)
        status, _, _ = client.post(path, data={**form, "mode": "apply"})
        self.assertEqual(status, 303)
        conn = get_connection(self.cfg)
        try:
            row = conn.execute(
                "SELECT b.academic_year, b.views_count, ch.chapter_order, c.concept_title "
                "FROM curriculum_books b JOIN curriculum_chapters ch ON ch.book_id = b.book_id "
                "JOIN curriculum_concepts c ON c.chapter_id = ch.chapter_id WHERE b.book_or_part = ?",
                ("Science Main Book",),
            ).fetchone()
            self.assertEqual(dict(row), {"academic_year": self.cfg.academic_year, "views_count": None,
                                         "chapter_order": 1, "concept_title": "Reflection"})
        finally:
            conn.close()

    def test_senior_reset_rule_and_deactivation_and_leadership_inspection(self) -> None:
        # 1. Another senior CAN reset sumit.kumar's password; same senior CANNOT reset themselves
        gs = WSGIClient(self.app)
        csrf_gs = gs.login("gs.ananya")

        # Self-reset by gs.ananya must be rejected
        _, hdr_self, _ = gs.post(
            "/council/leadership/accounts/reset",
            data={"csrf_token": csrf_gs, "person_id": "PER-GS-01", "new_password": "NewPass123"},
        )
        self.assertIn("err=", hdr_self["location"])
        self.assertIn("another authorised senior", unquote(hdr_self["location"]).lower())

        # Cross-senior reset of sumit.kumar by gs.ananya succeeds
        _, hdr_ok, _ = gs.post(
            "/council/leadership/accounts/reset",
            data={"csrf_token": csrf_gs, "person_id": "PER-AH-01", "new_password": "NewSeniorPass99"},
        )
        self.assertIn("msg=", hdr_ok["location"])

        # Sumit logs in with new password
        sumit = WSGIClient(self.app)
        sumit.login("sumit.kumar", "NewSeniorPass99")

        # 2. Deactivated member loses access immediately
        curator = WSGIClient(self.app)
        curator.login("curator.1")
        gs.post("/council/leadership/accounts/toggle", data={"csrf_token": csrf_gs, "person_id": "PER-CUR-01", "active": "0"})
        c_lost, hdr_lost, _ = curator.get("/council")
        self.assertEqual(c_lost, 303)
        self.assertIn("/council/login", hdr_lost["location"])

        # 3. Leadership inspection records changes under leader's identity
        c_insp, _, _ = gs.post("/council/leadership/inspect", data={"csrf_token": csrf_gs, "person_id": "PER-REP-7G"}, follow_redirects=True)
        self.assertEqual(c_insp, 200)
        csrf_insp = gs.csrf_token()
        gs.post(
            "/council/mentoring/requests/create",
            data={
                "csrf_token": csrf_insp,
                "grade": "7",
                "section": "A",
                "subject": "English",
                "chapter_topic": "Active and Passive Voice",
                "difficulty": "Past tense conversion",
                "attendee_names": "Rohan, Sia",
                "headcount": "2",
                "need_by_date": "2026-12-19",
                "preferred_time": "Assembly",
            },
        )
        conn = get_connection(self.cfg)
        audit = conn.execute("SELECT * FROM audit_logs WHERE action = 'mentoring_request_created' ORDER BY audit_id DESC LIMIT 1").fetchone()
        conn.close()
        self.assertEqual(audit["actor_person_id"], "PER-GS-01")
        self.assertEqual(audit["effective_owner_person_id"], "PER-REP-7G")

    def test_upload_rejects_executable_and_html(self) -> None:
        rsec = WSGIClient(self.app)
        csrf_r = rsec.login("res.sec1")
        conn = get_connection(self.cfg)
        ch = conn.execute("SELECT chapter_id, book_id FROM curriculum_chapters LIMIT 1").fetchone()
        conn.close()
        rsec.post(
            "/council/curriculum/assign",
            data={"csrf_token": csrf_r, "curator_person_id": "PER-CUR-01", "book_id": ch["book_id"], "scope_type": "chapter", "chapter_id": ch["chapter_id"], "brief": "Test"},
        )
        conn = get_connection(self.cfg)
        tid = conn.execute("SELECT chapter_task_id FROM chapter_tasks LIMIT 1").fetchone()["chapter_task_id"]
        conn.close()

        cur = WSGIClient(self.app)
        csrf_c = cur.login("curator.1")
        _, hdr_exe, _ = cur.post(
            f"/council/curriculum/tasks/{tid}/draft",
            data={"csrf_token": csrf_c, "title": "Bad exe"},
            files={"resource_file": ("payload.exe", b"MZ\x90\x00")},
        )
        self.assertIn("err=", hdr_exe["location"])
        _, hdr_html, _ = cur.post(
            f"/council/curriculum/tasks/{tid}/draft",
            data={"csrf_token": csrf_c, "title": "Bad html"},
            files={"resource_file": ("evil.html", b"<html><script>alert(1)</script></html>")},
        )
        self.assertIn("err=", hdr_html["location"])

    def test_fieldwork_report_escalation_and_mail_failure_recovery(self) -> None:
        ri = WSGIClient(self.app)
        csrf_ri = ri.login("ri.sec1")

        # Schedule observation & complete unfinished -> complete notes -> combined report -> escalate -> outcome
        _, hdr_obs, _ = ri.post(
            "/council/analyst/observations/schedule",
            data={
                "csrf_token": csrf_ri,
                "analyst_person_id": "PER-ANA-03",
                "visit_date": "2026-12-15",
                "slot": "Lecture 2",
                "grade": "5",
                "section": "A",
                "classroom": "Room 05",
                "subject": "English",
            },
        )
        visit_id = hdr_obs["location"].split("/")[-1].split("?")[0]

        ana = WSGIClient(self.app)
        csrf_a = ana.login("analyst.03")
        ana.post(
            f"/council/analyst/observations/{visit_id}/notes",
            data={"csrf_token": csrf_a, "prompt1_learning": "Reading story", "prompt2_helped": "", "prompt3_stuck_easy": "", "prompt4_repeated_changed": "", "prompt5_try_next": ""},
        )
        _, _, obs_html = ana.get("/council/analyst")
        self.assertIn("Finish observation notes", obs_html)

        ana.post(
            f"/council/analyst/observations/{visit_id}/notes",
            data={
                "csrf_token": csrf_a,
                "prompt1_learning": "Reading story",
                "prompt2_helped": "Pointed to text clue",
                "prompt3_stuck_easy": "Guessed weather without text",
                "prompt4_repeated_changed": "Check partner explanation next visit",
                "prompt5_try_next": "Underline clue words first",
            },
        )

        _, hdr_rep, _ = ana.post(
            "/council/analyst/reports/create",
            data=[
                ("csrf_token", csrf_a),
                ("grade", "5"),
                ("subject", "English"),
                ("change_category", "teaching"),
                ("cited_visit_ids", visit_id),
                ("pattern_or_exception", "Repeated guessing without quoting text"),
                ("observation_summary", "Four pupils answered from prior experience."),
                ("interpretation", "Prompt did not ask for a text quote."),
                ("proposed_change", "Ask pupils to underline one word first."),
                ("effect_check_method", "Count underlined clues in next visit."),
            ],
        )
        rep_id = hdr_rep["location"].split("/")[-1].split("?")[0]

        ri.post(f"/council/analyst/reports/{rep_id}/claim", data={"csrf_token": csrf_ri})
        ri.post(f"/council/analyst/reports/{rep_id}/escalate", data={"csrf_token": csrf_ri, "escalation_note": "Share with Grade 5 English lead"})

        gs = WSGIClient(self.app)
        csrf_gs = gs.login("gs.ananya")
        gs.post(
            f"/council/analyst/reports/{rep_id}/outcome",
            data={
                "csrf_token": csrf_gs,
                "suggestion_shared": "1",
                "suggestion_agreed": "1",
                "suggestion_tried": "1",
                "outcome_summary": "Teacher tried underline-first rule; more students cited words.",
                "closure_reason": "Completed monthly cycle",
            },
        )

        # Mail failure & ambiguous send reconciliation
        conn = get_connection(self.cfg)
        try:
            with transaction(conn):
                m_fail = enqueue_mail_events(
                    conn,
                    self.cfg,
                    event_type="test_fail",
                    event_key="fail_evt_1",
                    recipient_person_ids=["PER-ANA-03"],
                    subject="Test failure delivery",
                    next_action="Check dashboard",
                    deep_link="/council",
                )[0]
                m_amb = enqueue_mail_events(
                    conn,
                    self.cfg,
                    event_type="test_amb",
                    event_key="amb_evt_1",
                    recipient_person_ids=["PER-ANA-04"],
                    subject="Test ambiguous delivery",
                    next_action="Check dashboard",
                    deep_link="/council",
                )[0]

                def simulated_transport(row):
                    if row["mail_id"] == m_fail:
                        return ("failed", "SMTP 550 temporary failure")
                    if row["mail_id"] == m_amb:
                        return ("ambiguous", "Provider timeout after socket write")
                    return ("sent", "ok")

                process_pending_mail(conn, self.cfg, transport_override=simulated_transport)

            self.assertEqual(conn.execute("SELECT status FROM mail_events WHERE mail_id = ?", (m_fail,)).fetchone()["status"], "failed")
            self.assertEqual(conn.execute("SELECT status FROM mail_events WHERE mail_id = ?", (m_amb,)).fetchone()["status"], "ambiguous")

            # Retry failed -> succeeds; ambiguous stays ambiguous until reconciled
            with transaction(conn):
                retry_failed_mail(conn, m_fail)
                process_pending_mail(conn, self.cfg)
            self.assertEqual(conn.execute("SELECT status FROM mail_events WHERE mail_id = ?", (m_fail,)).fetchone()["status"], "sent")
            self.assertEqual(conn.execute("SELECT status FROM mail_events WHERE mail_id = ?", (m_amb,)).fetchone()["status"], "ambiguous")

            with transaction(conn):
                reconcile_ambiguous_mail(conn, m_amb, "mark_sent", "provider-confirmed-123")
            self.assertEqual(conn.execute("SELECT status FROM mail_events WHERE mail_id = ?", (m_amb,)).fetchone()["status"], "sent")
        finally:
            conn.close()

    def test_distinct_proposer_preserved_across_reassignment_and_mentor_roster_idempotency(self) -> None:
        mentor1 = WSGIClient(self.app)
        csrf_m1 = mentor1.login("mentor.1")
        _, hdr_p, _ = mentor1.post(
            "/council/mentoring/requests/proposal",
            data={
                "csrf_token": csrf_m1,
                "grade": "8",
                "sections": "A",
                "estimated_group_size": "5",
                "subject": "Science",
                "topic": "Force and Pressure",
                "requested_deadline": "2026-12-20",
                "rationale": "Hands-on demo",
            },
        )
        req_id = hdr_p["location"].split("/")[-1].split("?")[0]

        sec1 = WSGIClient(self.app)
        csrf_s1 = sec1.login("ss.sec1")
        _, hdr_ser, _ = sec1.post(
            "/council/mentoring/series/create",
            data=[
                ("csrf_token", csrf_s1),
                ("request_ids", req_id),
                ("assigned_mentor_id", "PER-MEN-01"),
                ("verbal_approval_confirmed", "1"),
                ("meeting_date", "2026-12-15"),
                ("slot", "Assembly"),
                ("venue", "Science Lab A"),
                ("meeting_date", "2026-12-17"),
                ("slot", "Assembly"),
                ("venue", "Science Lab A"),
            ],
        )
        ser_id = hdr_ser["location"].split("/")[-1].split("?")[0]

        conn = get_connection(self.cfg)
        m1 = conn.execute("SELECT meeting_id FROM mentoring_meetings WHERE series_id = ? LIMIT 1", (ser_id,)).fetchone()["meeting_id"]
        conn.close()

        # Reassign meeting 1 to mentor.2 -> proposer_person_id stays PER-MEN-01, both mentors notified!
        sec1.post(
            f"/council/mentoring/meetings/{m1}/edit",
            data={
                "csrf_token": csrf_s1,
                "new_date": "2026-12-15",
                "new_slot": "Assembly",
                "new_venue": "Science Lab A",
                "new_mentor_id": "PER-MEN-02",
            },
        )
        conn = get_connection(self.cfg)
        ser_row = conn.execute("SELECT proposer_person_id, assigned_mentor_id FROM mentoring_series WHERE series_id = ?", (ser_id,)).fetchone()
        self.assertEqual(ser_row["proposer_person_id"], "PER-MEN-01")
        re_mails = conn.execute("SELECT recipient_person_id FROM mail_events WHERE event_type = 'meeting_reassigned'").fetchall()
        self.assertEqual({r["recipient_person_id"] for r in re_mails} >= {"PER-MEN-01", "PER-MEN-02"}, True)
        conn.close()

    def test_section_privacy_idempotent_imports_and_monthly_drilldown(self) -> None:
        # 1. Section privacy: rep.7b cannot view rep.g7's 7-A mentoring request
        rep7a = WSGIClient(self.app)
        csrf7a = rep7a.login("rep.g7")
        _, hdr, _ = rep7a.post(
            "/council/mentoring/requests/create",
            data={
                "csrf_token": csrf7a,
                "grade": "7",
                "section": "A",
                "subject": "Mathematics",
                "chapter_topic": "Integers",
                "difficulty": "Signs",
                "attendee_names": "Secret Student 7A",
                "headcount": "1",
                "need_by_date": "2026-12-16",
                "preferred_time": "Assembly",
            },
        )
        req_id = hdr["location"].split("/")[-1].split("?")[0]

        rep7b = WSGIClient(self.app)
        rep7b.login("rep.7b")
        c_denied, _, _ = rep7b.get(f"/council/mentoring/requests/{req_id}")
        self.assertEqual(c_denied, 403)

        # 2. Re-importing the same titles preserves chapter IDs and their assigned order.
        conn = get_connection(self.cfg)
        try:
            ch_before = conn.execute("SELECT chapter_id FROM curriculum_chapters WHERE chapter_title = 'Fractions'").fetchone()
            assert ch_before is not None
            csv_update = (
                "grade,subject,chapter_title,subtopic,views\n"
                "7,Mathematics,Geometry,Triangles,15\n"
                "7,Mathematics,Fractions,Equivalent fractions,15\n"
                "7,Mathematics,Geometry,Circles,15\n"
                "7,Mathematics,Algebra,Variables,15"
            )
            _, rows = parse_curriculum_csv(csv_update)
            prev = preview_curriculum_rows(conn, rows, {}, self.cfg.academic_year)
            self.assertEqual(len(prev["additions"]), 4)
            with transaction(conn):
                for batch, added in [(rows, 2), (list(reversed(rows)), 0)]:
                    result = apply_curriculum_rows(
                        conn, rows=batch, actor_person_id="PER-ARS-01", source_name="update.csv",
                        mapping={}, default_year=self.cfg.academic_year,
                    )
                    self.assertEqual(result["chapters_added"], added)
                    self.assertEqual(result["concepts_added"], 4 if added else 0)
                chapters = conn.execute(
                    "SELECT chapter_title, chapter_order FROM curriculum_chapters "
                    "WHERE book_id = (SELECT book_id FROM curriculum_books WHERE book_or_part = ?) "
                    "ORDER BY chapter_order", ("Mathematics Main Book",),
                ).fetchall()
                self.assertEqual([(r["chapter_title"], r["chapter_order"]) for r in chapters],
                                 [("Geometry", 1), ("Algebra", 2)])
                res_reseed = seed_all(conn, self.cfg, include_fixtures=True)
            self.assertEqual(res_reseed["cases_added"], 0)
            self.assertEqual(res_reseed["roster_added"], 0)
            ch_after = conn.execute("SELECT chapter_id, chapter_title FROM curriculum_chapters WHERE chapter_id = ?", (ch_before["chapter_id"],)).fetchone()
            self.assertIsNotNone(ch_after)
        finally:
            conn.close()

        # 3. Leadership monthly review & drilldown
        gs = WSGIClient(self.app)
        gs.login("gs.ananya")
        c_mon, _, mon_html = gs.get("/council/leadership/monthly")
        self.assertEqual(c_mon, 200)
        self.assertIn("Mentoring Requests", mon_html)
        c_dd, _, dd_html = gs.get("/council/leadership/drilldown/mentoring_requests")
        self.assertEqual(c_dd, 200)
        self.assertIn(req_id, dd_html)
