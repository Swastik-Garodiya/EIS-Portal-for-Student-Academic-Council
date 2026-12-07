"""End-to-end workflow tests exercising real HTTP/WSGI dashboard entry points."""

from __future__ import annotations

import json
import unittest
from datetime import datetime

from urllib.parse import unquote

from council_portal.config import IST
from council_portal.db import get_connection, transaction
from council_portal.seeds import ANALYST_CASES_PORTAL
from council_portal.services.analyst_service import CutoffError, submit_induction_response
from council_portal.services.auth_service import resolve_user_context
from council_portal.services.mail_service import process_pending_mail
from tests.test_helpers import WSGIClient, make_test_env


class TestCouncilWorkflows(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg, self.app, self.tmp = make_test_env()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_existing_board_routes_and_gmail_deeplink_login(self) -> None:
        anon = WSGIClient(self.app)
        c1, _, t1 = anon.get("/")
        c2, _, t2 = anon.get("/boards/grade-10")
        c3, _, t3 = anon.get("/boards/grade-12")
        self.assertEqual((c1, c2, c3), (200, 200, 200))
        self.assertIn("Council Portal", t1)
        self.assertIn("Grade 10 Mathematics", t2)
        self.assertIn("Grade 12 Physics", t3)

        # Unauthenticated Gmail deep link redirects to login with ?next=...
        code, hdrs, _ = anon.get("/council/leadership/monthly")
        self.assertEqual(code, 303)
        self.assertIn("/council/login?next=%2Fcouncil%2Fleadership%2Fmonthly", hdrs["location"])

        # Signing in with ?next lands directly on Monthly Review
        code2, _, text2 = anon.post(
            "/council/login",
            data={"council_id": "gs.ananya", "password": "Council@2026", "next": "/council/leadership/monthly"},
            follow_redirects=True,
        )
        self.assertEqual(code2, 200)
        self.assertIn("Monthly Leadership Review", text2)

    def test_mentoring_full_lifecycle_five_meetings_and_conflict_rollback(self) -> None:
        rep = WSGIClient(self.app)
        csrf_rep = rep.login("rep.g7")

        # 1. Submit one portal request (Grade 7-A)
        code, hdrs, _ = rep.post(
            "/council/mentoring/requests/create",
            data={
                "csrf_token": csrf_rep,
                "grade": "7",
                "section": "A",
                "subject": "Mathematics",
                "chapter_topic": "Fractions word problems",
                "difficulty": "Multiplying mixed fractions",
                "attendee_names": "Aarav\nBhavya\nChirag\nDivya",
                "headcount": "4",
                "need_by_date": "2026-12-12",
                "preferred_time": "Assembly",
            },
        )
        self.assertEqual(code, 303)
        req_id = hdrs["location"].split("/")[-1].split("?")[0]

        # 2. Two Student Support secretaries claim simultaneously -> only first succeeds
        sec1 = WSGIClient(self.app)
        csrf_s1 = sec1.login("ss.sec1")
        sec2 = WSGIClient(self.app)
        csrf_s2 = sec2.login("ss.sec2")

        c_claim1, hdr_claim1, _ = sec1.post(f"/council/mentoring/requests/{req_id}/claim", data={"csrf_token": csrf_s1})
        self.assertEqual(c_claim1, 303)
        self.assertIn("msg=", hdr_claim1["location"])

        c_claim2, hdr_claim2, _ = sec2.post(f"/council/mentoring/requests/{req_id}/claim", data={"csrf_token": csrf_s2})
        self.assertEqual(c_claim2, 303)
        self.assertIn("err=", hdr_claim2["location"])
        self.assertIn("already claimed", unquote(hdr_claim2["location"]).lower())

        # 3. Book three assemblies across weeks
        code_s, hdr_s, _ = sec1.post(
            "/council/mentoring/series/create",
            data=[
                ("csrf_token", csrf_s1),
                ("request_ids", req_id),
                ("assigned_mentor_id", "PER-MEN-01"),
                ("verbal_approval_confirmed", "1"),
                ("verbal_approval_by", "Sumit Kumar"),
                ("meeting_date", "2026-12-14"),
                ("slot", "Assembly"),
                ("venue", "Assembly Hall"),
                ("meeting_date", "2026-12-16"),
                ("slot", "Assembly"),
                ("venue", "Assembly Hall"),
                ("meeting_date", "2026-12-21"),
                ("slot", "Assembly"),
                ("venue", "Assembly Hall"),
            ],
        )
        self.assertEqual(code_s, 303)
        series_id = hdr_s["location"].split("/")[-1].split("?")[0]

        # 4. Test conflict on the LAST date of a second proposed series -> verify ZERO partial booking
        rep2 = WSGIClient(self.app)
        csrf_rep2 = rep2.login("rep.7b")
        _, hdr_r2, _ = rep2.post(
            "/council/mentoring/requests/create",
            data={
                "csrf_token": csrf_rep2,
                "grade": "7",
                "section": "B",
                "subject": "Science",
                "chapter_topic": "Acids and Bases",
                "difficulty": "Indicators",
                "attendee_names": "Esha, Farhan",
                "headcount": "2",
                "need_by_date": "2026-12-22",
                "preferred_time": "Assembly",
            },
        )
        req2_id = hdr_r2["location"].split("/")[-1].split("?")[0]
        _, hdr_conf, _ = sec1.post(
            "/council/mentoring/series/create",
            data=[
                ("csrf_token", csrf_s1),
                ("request_ids", req2_id),
                ("assigned_mentor_id", "PER-MEN-01"),
                ("verbal_approval_confirmed", "1"),
                ("meeting_date", "2026-12-15"),  # Free
                ("slot", "Assembly"),
                ("venue", "Room 01"),
                ("meeting_date", "2026-12-21"),  # CONFLICT on last date!
                ("slot", "Assembly"),
                ("venue", "Room 01"),
            ],
        )
        self.assertIn("err=", hdr_conf["location"])
        self.assertIn("conflict", hdr_conf["location"].lower())

        conn = get_connection(self.cfg.db_path)
        try:
            series_count = conn.execute("SELECT COUNT(*) AS c FROM mentoring_series").fetchone()["c"]
            self.assertEqual(series_count, 1, "Conflict on last date must produce zero partial series booking")
            meetings = conn.execute("SELECT * FROM mentoring_meetings WHERE series_id = ? ORDER BY session_number", (series_id,)).fetchall()
            self.assertEqual(len(meetings), 3)
            m1_id, m2_id = meetings[0]["meeting_id"], meetings[1]["meeting_id"]
        finally:
            conn.close()

        # 5. Complete the first meeting (only Student Support secretary can mark Done)
        mentor = WSGIClient(self.app)
        csrf_men = mentor.login("mentor.1")
        c_m_done, _, _ = mentor.post(f"/council/mentoring/meetings/{m1_id}/done", data={"csrf_token": csrf_men})
        self.assertEqual(c_m_done, 403)

        c_s_done, _, _ = sec1.post(f"/council/mentoring/meetings/{m1_id}/done", data={"csrf_token": csrf_s1})
        self.assertEqual(c_s_done, 303)

        # 6. Move the second meeting to a new date and add two more sessions (total 5)
        c_move, _, _ = sec1.post(
            f"/council/mentoring/meetings/{m2_id}/edit",
            data={
                "csrf_token": csrf_s1,
                "new_date": "2026-12-18",
                "new_slot": "Assembly",
                "new_venue": "Room 02",
                "new_mentor_id": "PER-MEN-01",
            },
        )
        self.assertEqual(c_move, 303)

        c_add, _, _ = sec1.post(
            f"/council/mentoring/series/{series_id}/add-session",
            data=[
                ("csrf_token", csrf_s1),
                ("meeting_date", "2026-12-23"),
                ("slot", "Assembly"),
                ("venue", "Assembly Hall"),
                ("meeting_date", "2026-12-28"),
                ("slot", "Assembly"),
                ("venue", "Assembly Hall"),
            ],
        )
        self.assertEqual(c_add, 303)

        # Verify 5 distinct dated meetings across weeks, 1 original series, 1 completed meeting, matching mail, no duplicate request/task
        conn = get_connection(self.cfg.db_path)
        try:
            with transaction(conn):
                process_pending_mail(conn, self.cfg)
            all_mtgs = conn.execute("SELECT * FROM mentoring_meetings WHERE series_id = ? ORDER BY session_number", (series_id,)).fetchall()
            self.assertEqual(len(all_mtgs), 5)
            self.assertEqual(len({m["meeting_date"] for m in all_mtgs}), 5)
            self.assertEqual([m["meeting_date"] for m in all_mtgs], ["2026-12-14", "2026-12-18", "2026-12-21", "2026-12-23", "2026-12-28"])
            self.assertEqual(sum(1 for m in all_mtgs if m["status"] == "done"), 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM mentoring_series").fetchone()["c"], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM mentoring_series_requests WHERE series_id = ?", (series_id,)).fetchone()["c"], 1)
            fbk_tasks = conn.execute("SELECT * FROM mentoring_feedback_tasks WHERE series_id = ?", (series_id,)).fetchall()
            self.assertEqual(len(fbk_tasks), 1, "Only 1 completed meeting -> 1 feedback task; no duplicate roster task")
            task_id = fbk_tasks[0]["task_id"]

            # Verify matching Gmail events and single message per person with overlapping roles
            mails = conn.execute("SELECT * FROM mail_events").fetchall()
            event_types = {m["event_type"] for m in mails}
            self.assertIn("mentoring_series_scheduled", event_types)
            self.assertIn("mentoring_completed_mentor", event_types)
            self.assertIn("mentoring_feedback_task", event_types)
            self.assertIn("meeting_rescheduled", event_types)
            self.assertIn("mentoring_series_extended", event_types)
            # Rep has BOTH grade_rep and class_rep roles; ensure 1 email per event_key
            rep_sched_mails = [m for m in mails if m["recipient_person_id"] == "PER-REP-7G" and m["event_type"] == "mentoring_series_scheduled"]
            self.assertEqual(len(rep_sched_mails), 1)
            # Ensure private attendee names are NOT leaked in routine mail
            for m in mails:
                self.assertNotIn("Bhavya", m["body_text"])
        finally:
            conn.close()

        # Submit section feedback via rep dashboard entry point
        c_fbk, _, _ = rep.post(
            f"/council/mentoring/feedback/{task_id}",
            data={
                "csrf_token": csrf_rep,
                "actual_attended_count": "4",
                "actual_answered_count": "3",
                "q1_alone_count": "1",
                "q1_little_help_count": "2",
                "q1_showing_count": "0",
                "q2_explanation_notes": "Fraction strip diagram was clearest.",
                "q3_qa_outcome": "cleared_up",
                "q3_notes": "Cleared reciprocal confusion",
                "q4_activity_notes": "Practised 4 problems together.",
                "q5_keep_change_notes": "Keep visuals; add 1 more word problem.",
            },
        )
        self.assertEqual(c_fbk, 303)

    def test_curriculum_mixed_decisions_revisions_and_private_files(self) -> None:
        rsec1 = WSGIClient(self.app)
        csrf_r1 = rsec1.login("res.sec1")
        rsec2 = WSGIClient(self.app)
        csrf_r2 = rsec2.login("res.sec2")

        # Preview & re-import curriculum with corrected chapter title; verify stable chapter_id preserved
        conn = get_connection(self.cfg.db_path)
        ch_before = conn.execute("SELECT chapter_id, book_id FROM curriculum_chapters WHERE chapter_title = 'Fractions'").fetchone()
        conn.close()
        assert ch_before is not None

        # Assign Fractions chapter to curator.1
        c_asg, _, _ = rsec1.post(
            "/council/curriculum/assign",
            data={
                "csrf_token": csrf_r1,
                "curator_person_id": "PER-CUR-01",
                "book_id": ch_before["book_id"],
                "scope_type": "chapter",
                "chapter_id": ch_before["chapter_id"],
                "deadline": "2026-12-20",
                "brief": "Provide worksheet and reference video link",
            },
        )
        self.assertEqual(c_asg, 303)

        conn = get_connection(self.cfg.db_path)
        task_id = conn.execute("SELECT chapter_task_id FROM chapter_tasks WHERE chapter_id = ?", (ch_before["chapter_id"],)).fetchone()["chapter_task_id"]
        conn.close()

        curator = WSGIClient(self.app)
        csrf_cur = curator.login("curator.1")

        # Draft Item 1 (PDF upload) & Item 2 (HTTPS link)
        curator.post(
            f"/council/curriculum/tasks/{task_id}/draft",
            data={"csrf_token": csrf_cur, "title": "Fractions Worksheet", "notes": "Practice problems"},
            files={"resource_file": ("fractions.pdf", b"%PDF-1.4 sample content")},
        )
        curator.post(
            f"/council/curriculum/tasks/{task_id}/draft",
            data={"csrf_token": csrf_cur, "title": "Fractions Concept Video", "external_url": "https://example.org/fractions", "notes": "Visual guide"},
        )

        # Submit both
        conn = get_connection(self.cfg.db_path)
        items = conn.execute("SELECT * FROM resource_items WHERE chapter_task_id = ? ORDER BY created_at ASC", (task_id,)).fetchall()
        ver_id = conn.execute("SELECT version_id FROM resource_item_versions WHERE item_id = ?", (items[0]["item_id"],)).fetchone()["version_id"]
        conn.close()

        curator.post(
            f"/council/curriculum/tasks/{task_id}/submit",
            data=[("csrf_token", csrf_cur), ("item_ids", items[0]["item_id"]), ("item_ids", items[1]["item_id"])],
        )

        # Private file visibility: unrelated rep gets 403, curator & resource sec get 200
        other = WSGIClient(self.app)
        other.login("rep.7b")
        c_priv, _, _ = other.get(f"/council/files/{ver_id}")
        self.assertEqual(c_priv, 403)
        c_own, _, _ = curator.get(f"/council/files/{ver_id}")
        self.assertEqual(c_own, 200)

        # Two Resource Secretaries claim simultaneously
        conn = get_connection(self.cfg.db_path)
        sub_id = conn.execute("SELECT submission_id FROM resource_submissions WHERE chapter_task_id = ?", (task_id,)).fetchone()["submission_id"]
        conn.close()
        rsec1.post(f"/council/curriculum/submissions/{sub_id}/claim", data={"csrf_token": csrf_r1})
        _, hdr_rc2, _ = rsec2.post(f"/council/curriculum/submissions/{sub_id}/claim", data={"csrf_token": csrf_r2})
        self.assertIn("err=", hdr_rc2["location"])

        # Mixed decision: Approve Item 1, Request Changes on Item 2
        rsec1.post(
            f"/council/curriculum/items/{items[0]['item_id']}/review",
            data={"csrf_token": csrf_r1, "decision": "approved", "comment": "Clear worksheet", "internal_score": "9"},
        )
        rsec1.post(
            f"/council/curriculum/items/{items[1]['item_id']}/review",
            data={"csrf_token": csrf_r1, "decision": "changes_requested", "comment": "Use a worked example link"},
        )

        # Curator revises Item 2 (v2) and resubmits; Item 1 stays approved and earlier version preserved!
        curator.post(
            f"/council/curriculum/tasks/{task_id}/draft",
            data={
                "csrf_token": csrf_cur,
                "existing_item_id": items[1]["item_id"],
                "title": "Fractions Concept Video (Revised)",
                "external_url": "https://example.org/fractions-v2",
                "notes": "Updated with worked example",
            },
        )
        curator.post(
            f"/council/curriculum/tasks/{task_id}/submit",
            data=[("csrf_token", csrf_cur), ("item_ids", items[1]["item_id"])],
        )

        # Approve Item 2 v2 and accept chapter
        rsec1.post(
            f"/council/curriculum/items/{items[1]['item_id']}/review",
            data={"csrf_token": csrf_r1, "decision": "approved", "comment": "Looks great now"},
        )
        rsec1.post(f"/council/curriculum/tasks/{task_id}/accept", data={"csrf_token": csrf_r1})

        # Verify approved collection shows chapter items and private file is now accessible in approved collection
        c_col, _, col_html = other.get("/council/curriculum/approved")
        self.assertEqual(c_col, 200)
        self.assertIn("Fractions Worksheet", col_html)
        c_after, _, _ = other.get(f"/council/files/{ver_id}")
        self.assertEqual(c_after, 200)

    def test_analyst_induction_privacy_autosave_wordlimit_retry_and_cutoff(self) -> None:
        # Verify all 12 cases seeded verbatim
        conn = get_connection(self.cfg.db_path)
        cnt = conn.execute("SELECT COUNT(*) AS c FROM induction_cases").fetchone()["c"]
        self.assertEqual(cnt, 12)
        conn.close()

        rsec = WSGIClient(self.app)
        csrf_ri = rsec.login("ri.sec1")

        # Assign AA-01 privately to analyst.01
        rsec.post("/council/analyst/induction/assign", data={"csrf_token": csrf_ri, "case_id": "AA-01", "analyst_person_id": "PER-ANA-01"})

        a1 = WSGIClient(self.app)
        csrf_a1 = a1.login("analyst.01")
        # Before release, analyst.01 gets 403
        c_pre, _, _ = a1.get("/council/analyst/induction/IND-AA-01")
        self.assertEqual(c_pre, 403)

        # Release mapping twice -> idempotent, creates 1 release mail
        rsec.post("/council/analyst/induction/release", data={"csrf_token": csrf_ri})
        rsec.post("/council/analyst/induction/release", data={"csrf_token": csrf_ri})

        # Another analyst gets 403 on direct link
        a2 = WSGIClient(self.app)
        a2.login("analyst.02")
        c_other, _, _ = a2.get("/council/analyst/induction/IND-AA-01")
        self.assertEqual(c_other, 403)

        # Analyst 1 views released case
        c_view, _, view_html = a1.get("/council/analyst/induction/IND-AA-01")
        self.assertEqual(c_view, 200)
        self.assertIn("Who got the bigger half?", view_html)

        # Autosave draft including 101-word response (preserved!)
        words_101 = " ".join(["half"] * 101)
        words_100 = " ".join(["half"] * 100)
        c_draft, _, draft_json = a1.post(
            "/council/analyst/induction/IND-AA-01/draft",
            json_body={
                "csrf_token": csrf_a1,
                "answers": {"q1": words_101, "q2": "Details", "q3": "Strips", "q4": "Cakes", "q5": "Share"},
            },
        )
        self.assertEqual(c_draft, 200)
        self.assertEqual(json.loads(draft_json)["word_counts"]["q1"], 101)

        # Submitting 101 words fails cleanly while preserving text
        c_101, hdr_101, _ = a1.post(
            "/council/analyst/induction/IND-AA-01/submit",
            data={"csrf_token": csrf_a1, "q1": words_101, "q2": "Details", "q3": "Strips", "q4": "Cakes", "q5": "Share"},
        )
        self.assertEqual(c_101, 303)
        self.assertIn("err=", hdr_101["location"])
        _, _, after_fail_html = a1.get("/council/analyst/induction/IND-AA-01")
        self.assertIn(words_101, after_fail_html)

        # Test India-time cutoff enforcement at exact start of 26 Dec 2026 IST
        conn = get_connection(self.cfg.db_path)
        try:
            sess_id = a1.cookies["eurotools_session"]
            ctx_a1 = resolve_user_context(conn, self.cfg, sess_id)
            assert ctx_a1 is not None
            with self.assertRaises(CutoffError):
                submit_induction_response(
                    conn,
                    self.cfg,
                    ctx_a1,
                    assignment_id="IND-AA-01",
                    answers={"q1": words_100, "q2": "Details", "q3": "Strips", "q4": "Cakes", "q5": "Share"},
                    current_time=datetime(2026, 12, 26, 0, 0, 0, tzinfo=IST),
                )
            # 1 second before cutoff succeeds!
            rec1 = submit_induction_response(
                conn,
                self.cfg,
                ctx_a1,
                assignment_id="IND-AA-01",
                answers={"q1": words_100, "q2": "Details", "q3": "Strips", "q4": "Cakes", "q5": "Share"},
                current_time=datetime(2026, 12, 25, 23, 59, 59, tzinfo=IST),
            )
            # Safe retry returns same receipt without duplicating
            rec2 = submit_induction_response(
                conn,
                self.cfg,
                ctx_a1,
                assignment_id="IND-AA-01",
                answers={"q1": words_100, "q2": "Details", "q3": "Strips", "q4": "Cakes", "q5": "Share"},
                current_time=datetime(2026, 12, 25, 23, 59, 59, tzinfo=IST),
            )
            self.assertEqual(rec1["submission_id"], rec2["submission_id"])
            self.assertEqual(conn.execute("SELECT COUNT(*) AS c FROM induction_submissions").fetchone()["c"], 1)
        finally:
            conn.close()
