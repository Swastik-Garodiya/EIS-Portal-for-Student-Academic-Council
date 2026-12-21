import csv
import io
import json
import re
import unittest
from unittest.mock import patch

from council_portal.db import get_connection
from council_portal.security import verify_password
from council_portal.services.members import save_member
from council_portal.services.roster_reset import CATALOG_TABLES, RESET_TABLES, reset_roster
from tests.test_helpers import WSGIClient, make_test_env


class PortalWorkflow(unittest.TestCase):
    def setUp(self):
        self.cfg, self.app, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        self.conn = get_connection(self.cfg)
        self.addCleanup(self.conn.close)

    def member(self, role, grade=9, index=1):
        alias = role.replace("_", "") + str(index)
        email = alias + "@gmail.com"
        pid = save_member(
            self.conn,
            self.cfg,
            role=role,
            grade=grade,
            section="A",
            sr_no=alias,
            name=alias,
            user_id=email,
            password="Initial123",
        )
        client = WSGIClient(self.app)
        self.assertEqual(
            client.post("/login", data=dict(user_id=email, password="Initial123"))[1]["location"],
            "/change-password",
        )
        self.assertEqual(client.get("/review")[1]["location"], "/change-password")
        csrf = client.csrf_token("/change-password")
        self.assertEqual(
            client.post(
                "/change-password", data=dict(csrf_token=csrf, password="Updated123", confirm="Updated123")
            )[1]["location"],
            "/activity",
        )
        return pid, client, csrf

    def test_first_login_rejects_mismatch_and_only_stores_password_hashes(self):
        email = "secretary@gmail.com"
        person_id = save_member(
            self.conn, self.cfg, role="general_sec", grade=12, section="A",
            sr_no="secretary", name="Test Secretary", user_id=email, password="Initial123",
        )

        def credentials():
            return self.conn.execute(
                "SELECT password_hash,must_change_password FROM persons WHERE person_id=?", (person_id,)
            ).fetchone()

        initial = credentials()
        self.assertNotEqual(initial["password_hash"], "Initial123")
        self.assertTrue(verify_password("Initial123", initial["password_hash"]))
        client = WSGIClient(self.app)
        login = client.post("/login", data=dict(user_id=email, password="Initial123"))
        self.assertEqual(login[1]["location"], "/change-password")
        csrf = client.csrf_token("/change-password")

        status, _, page = client.post(
            "/change-password", data=dict(csrf_token=csrf, password="Updated123", confirm="Different123"),
        )
        self.assertEqual(status, 400)
        self.assertIn("Passwords must match.", page)
        self.assertNotIn("Updated123", page)
        self.assertNotIn("Different123", page)
        self.assertEqual(credentials(), initial)
        self.assertEqual(client.get("/members")[1]["location"], "/change-password")

        changed = client.post(
            "/change-password", data=dict(csrf_token=csrf, password="Updated123", confirm="Updated123"),
        )
        self.assertEqual(changed[1]["location"], "/activity")
        self.assertEqual(client.get("/members")[0], 200)
        updated = credentials()
        self.assertFalse(updated["must_change_password"])
        self.assertNotEqual(updated["password_hash"], "Updated123")
        self.assertTrue(verify_password("Updated123", updated["password_hash"]))
        self.assertFalse(verify_password("Initial123", updated["password_hash"]))

    def test_staff_email_login_and_recovery_without_student_fields(self):
        _, admin, token = self.member("general_sec")
        email = "staff.member@school.example"
        created = admin.post("/members", data=dict(
            csrf_token=token, role="academic_head", user_id=email, password="Initial123",
        ))
        self.assertEqual(created[0], 303)
        row = self.conn.execute(
            "SELECT r.grade,r.section FROM role_assignments r JOIN persons p ON p.person_id=r.person_id WHERE p.email=?",
            (email,),
        ).fetchone()
        self.assertIsNone(row["grade"])
        self.assertIsNone(row["section"])
        client = WSGIClient(self.app)
        self.assertEqual(client.post("/login", data=dict(user_id=email.upper(), password="Initial123"))[1]["location"],
                         "/change-password")
        with patch("council_portal.web.handlers_auth._send_via_smtp") as send:
            self.assertEqual(WSGIClient(self.app).post("/forgot-password", data=dict(user_id=email))[0], 303)
            self.assertEqual(send.call_args.args[1]["recipient_email"], email)
        student = admin.post("/members", data=dict(
            csrf_token=token, role="mentor", user_id="student@school.example", password="Initial123",
        ))
        self.assertEqual(student[0], 400)

    def test_council_reset_preserves_catalog_and_replaces_logins_atomically(self):
        _, previous, token = self.member("president")
        mentor, _, _ = self.member("mentor", 8)
        base = "/council/curriculum"
        csv_file = ("test.csv", b"Grade,Subject,Chapter Title,Subtopic\n7,Science,Life,Cells\n")
        previous.post(base + "/preview", data=dict(csrf_token=token), files={"file": csv_file})
        preview = self.conn.execute("SELECT token FROM curriculum_previews").fetchone()["token"]
        previous.post(base + "/import", data=dict(csrf_token=token, token=preview))
        self.assertEqual(previous.post("/council/mentoring/schedule", data=dict(
            csrf_token=token, grade=7, section="A", subject="Science", chapter="Life", topic="Cells",
            mentor=mentor, date="2030-04-01", slot="Assembly", venue="Innovation Lab",
        ))[0], 303)

        def catalog():
            return {table: [dict(row) for row in self.conn.execute(f"SELECT * FROM {table}").fetchall()]
                    for table in CATALOG_TABLES}

        before = catalog()
        self.assertTrue(all(before.values()))
        student = dict(user_id="student@school.example", name="Student Official", sr_no="1234",
                       grade=11, section="A", password="Initial123")
        staff = dict(user_id="staff@school.example", name="Staff Official", password="Initial123")
        with self.assertRaises(RuntimeError):
            reset_roster(self.conn, self.cfg, student, staff, backup=lambda: self.fail_backup())
        with self.assertRaises(ValueError):
            reset_roster(self.conn, self.cfg, student, {**staff, "user_id": student["user_id"]})
        self.assertEqual(previous.get("/activity")[0], 200)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM mentoring_meetings").fetchone()["n"], 1)
        reset_roster(self.conn, self.cfg, student, staff)
        self.assertEqual(catalog(), before)
        for table in set(RESET_TABLES) - {"persons", "role_assignments"}:
            self.assertEqual(self.conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"], 0, table)
        rows = self.conn.execute("SELECT email FROM persons ORDER BY email").fetchall()
        self.assertEqual([row["email"] for row in rows], [staff["user_id"], student["user_id"]])
        self.assertEqual(previous.get("/activity")[1]["location"], "/login")
        for account in (student, staff):
            login = WSGIClient(self.app).post("/login", data=dict(user_id=account["user_id"], password=account["password"]))
            self.assertEqual(login[1]["location"], "/change-password")

    @staticmethod
    def fail_backup():
        raise RuntimeError("backup failed")

    def test_member_admin_and_otp(self):
        anon = WSGIClient(self.app)
        self.assertEqual(anon.get("/")[1]["location"], "/login")
        self.assertNotIn("<nav>", anon.get("/login")[2])
        self.assertEqual(anon.get("/boards/grade-10")[0], 404)
        _, admin, token = self.member("president")
        self.assertIn('"admin": true', admin.get("/members")[2])
        self.assertEqual(
            admin.post(
                "/members",
                data=dict(
                    csrf_token=token,
                    role="mentor",
                    sr_no="invalid",
                    user_id="bad@gmail.com",
                    name="Test",
                    grade=5,
                    section="A",
                    password="Initial123",
                ),
            )[0],
            400,
        )
        _, mentor, _ = self.member("mentor")
        for path in (
            "/members",
            "/review",
            "/review/student_support.csv",
            "/council/curriculum",
            "/council/analyst",
        ):
            self.assertEqual(mentor.get(path)[0], 403)
        with patch("council_portal.web.handlers_auth._send_via_smtp") as send:
            anon.post("/forgot-password", data={"user_id": "mentor1@gmail.com"})
            otp = re.search(r"\d{6}", send.call_args.args[1]["body_text"])[0]
        self.assertEqual(anon.post("/verify-otp", data={"otp": "wrong"})[0], 400)
        self.assertEqual(anon.post("/verify-otp", data={"otp": otp})[1]["location"], "/reset-password")
        reset = dict(password="Recovered123", confirm="Recovered123")
        self.assertEqual(anon.post("/reset-password", data=reset)[0], 303)
        self.assertEqual(anon.post("/reset-password", data=reset)[0], 400)
        self.assertEqual(mentor.get("/activity")[1]["location"], "/login")

    def test_future_week_and_observation_scope(self):
        _, admin, token = self.member("general_sec")
        mentor, personal, _ = self.member("mentor", 8)
        other, _, _ = self.member("mentor", 9, 2)
        self.member("mentor", 12, 3)
        _, secretary, _ = self.member("student_support_sec")
        analyst, client, csrf = self.member("analyst", 12)
        values = dict(
            csrf_token=token,
            grade=8,
            section="A",
            subject="Chemistry",
            date="2030-04-01",
            slot="Period 1",
            venue="Library Basement",
            mentor=mentor,
            chapter="Atoms",
            topic="Mass",
        )
        self.assertEqual(admin.post("/council/mentoring/schedule", data=values)[0], 303)
        url = "/candidates/mentor?grade=8&date="
        self.assertEqual(
            [r["person_id"] for r in json.loads(admin.get(url + "2030-04-05")[2])], [other, mentor]
        )
        self.assertEqual(json.loads(admin.get(url + "2030-04-08")[2])[0]["person_id"], mentor)
        values.update(analyst=analyst, subject="Biology", venue="8th A")
        self.assertEqual(admin.post("/council/analyst/schedule", data=values)[0], 303)
        self.assertEqual(admin.post("/council/analyst/schedule", data={**values, "slot": "Assembly"})[0], 400)
        for who in (personal, secretary):
            weekly = who.get("/calendar?week=2030-04-01")[2]
            self.assertIn("Chemistry", weekly)
            self.assertNotIn("Biology", weekly)
        visit = self.conn.execute("SELECT visit_id FROM observation_visits").fetchone()["visit_id"]
        self.assertEqual(
            client.post(
                "/council/analyst/report/" + visit,
                data={**{f"answer{i}": "Answer " + str(i) for i in range(4)}, "csrf_token": csrf},
            )[0],
            303,
        )
        self.assertIn("Answer 3", admin.get("/council/analyst")[2])
        self.assertIn("Answer 3", admin.get("/review/research_and_insights.csv")[2])

    def test_representative_feedback_and_member_update(self):
        _, admin, token = self.member("president")
        mentor, mentor_client, _ = self.member("mentor", 9)
        rep_id, rep, rep_token = self.member("class_rep", 8)
        _, other, other_token = self.member("class_rep", 7, 2)
        base = "/council/mentoring"
        self.assertEqual(rep.post(base + "/schedule", data={"csrf_token": rep_token})[0], 403)
        request = dict(
            csrf_token=rep_token,
            grade=8,
            section="A",
            subject="Physics",
            topic="Force",
            details="Practice",
            attendees="Asha, Bala",
        )
        self.assertEqual(rep.post(base + "/request", data=request)[0], 303)
        req_id = self.conn.execute("SELECT request_id FROM mentoring_requests").fetchone()["request_id"]
        schedule = dict(
            request,
            csrf_token=token,
            request_id=req_id,
            date="2030-04-01",
            slot="Assembly",
            venue="Innovation Lab",
            chapter="Motion",
            mentor=mentor,
        )
        self.assertEqual(admin.post(base + "/schedule", data=schedule)[0], 303)
        meeting = self.conn.execute("SELECT meeting_id FROM mentoring_meetings").fetchone()["meeting_id"]
        self.assertEqual(admin.post(base + "/done/" + meeting, data={"csrf_token": token})[0], 303)
        task = self.conn.execute("SELECT task_id FROM mentoring_feedback_tasks").fetchone()["task_id"]
        feedback = {"rating": "4", **{f"answer{i}": "Observed " + str(i) for i in range(4)}}
        self.assertEqual(
            other.post(base + "/feedback/" + task, data=dict(feedback, csrf_token=other_token))[0], 403
        )
        self.assertEqual(
            rep.post(base + "/feedback/" + task, data=dict(feedback, csrf_token=rep_token))[0], 303
        )
        self.assertIn("Observed 3", admin.get("/review/student_support.csv")[2])
        # The rating shows on the mentor's dashboard and the first session earns a badge.
        import json, re
        model = json.loads(re.search(r'id="page-data">(.*?)</script>', mentor_client.get("/activity")[2], re.S).group(1))
        dash = model["body"][0]["props"]
        self.assertEqual(dash["rating"]["score"], 4.0)
        self.assertIn("First Session", [b["name"] for b in dash["badges"] if b["earned"]])
        rep_dash = json.loads(re.search(r'id="page-data">(.*?)</script>', rep.get("/activity")[2], re.S).group(1))["body"][0]["props"]
        self.assertIn("Voice of the Class", [b["name"] for b in rep_dash["badges"] if b["earned"]])
        self.assertGreaterEqual(rep_dash["rating"]["score"], 15)
        post = self.conn.execute(
            "SELECT assignment_id FROM role_assignments WHERE person_id=?", (rep_id,)
        ).fetchone()["assignment_id"]
        self.assertIn("classrep1@gmail.com", admin.get("/members?q=representative")[2])
        data = dict(
            csrf_token=token,
            role="class_rep",
            sr_no="updated",
            grade=9,
            section="B",
            name="Updated Name",
            user_id="updated@gmail.com",
            person_id=rep_id,
            assignment_id=post,
            password="Changed123",
        )
        self.assertEqual(admin.post("/members", data=data)[0], 303)
        self.assertEqual(rep.get("/activity")[1]["location"], "/login")
        self.assertEqual(
            rep.post("/login", data={"user_id": "updated@gmail.com", "password": "Changed123"})[1][
                "location"
            ],
            "/change-password",
        )

    def test_session_edit_cancel_and_reschedule_request(self):
        _, admin, token = self.member("general_sec")
        mentor_id, mentor, mentor_token = self.member("mentor", 9)
        _, rep, rep_token = self.member("class_rep", 8)
        base = "/council/mentoring"
        details = dict(grade=8, section="A", subject="Math", topic="Integers",
                       details="Practice", attendees="Asha")
        self.assertEqual(rep.post(base + "/request", data=dict(details, csrf_token=rep_token))[0], 303)
        request_id = self.conn.execute("SELECT request_id FROM mentoring_requests").fetchone()["request_id"]
        schedule = dict(details, csrf_token=token, date="2030-04-01", slot="Assembly",
                        venue="Innovation Lab", chapter="Numbers", mentor=mentor_id, request_id=request_id)
        self.assertEqual(admin.post(base + "/schedule", data=schedule)[0], 303)
        meeting = self.conn.execute("SELECT meeting_id,version FROM mentoring_meetings").fetchone()
        actions = base + "/sessions/" + meeting["meeting_id"]
        old = dict(version=meeting["version"], csrf_token=token)
        self.assertEqual(mentor.post(actions + "/cancel", data=dict(old, csrf_token=mentor_token))[0], 403)
        self.assertEqual(admin.post(actions + "/edit", data=dict(schedule, version=old["version"], topic="Revised integers"))[0], 303)
        self.assertEqual(admin.post(actions + "/cancel", data=old)[0], 400)
        self.assertEqual(admin.post(actions + "/cancel", data=dict(old, version=old["version"] + 1))[0], 303)
        week = admin.get("/calendar?week=2030-04-01")[2]
        self.assertIn('"status": "Cancelled"', week)
        self.assertIn('"category": "Support Cell"', week)
        self.assertEqual(admin.post(base + "/schedule", data=schedule)[0], 303)
        statuses = self.conn.execute("SELECT status FROM mentoring_meetings ORDER BY status").fetchall()
        self.assertEqual([row["status"] for row in statuses], ["cancelled", "scheduled"])

    def test_removing_member_revokes_portal_access(self):
        admin_id, admin, token = self.member("general_sec")
        member_id, member, member_token = self.member("mentor")
        path = "/members/" + member_id + "/delete"
        self.assertEqual(member.post(path, data=dict(csrf_token=member_token))[0], 403)
        self.assertEqual(admin.post(path, data={})[0], 403)
        self.assertEqual(admin.post("/members/" + admin_id + "/delete", data=dict(csrf_token=token))[0], 400)
        self.assertEqual(admin.post(path, data=dict(csrf_token=token))[0], 303)
        self.assertEqual(member.get("/activity")[1]["location"], "/login")
        self.assertEqual(member.post("/login", data=dict(user_id="mentor1@gmail.com", password="Updated123"))[0], 400)
        self.assertNotIn("mentor1@gmail.com", admin.get("/members")[2])
        person = self.conn.execute("SELECT is_active FROM persons WHERE person_id=?", (member_id,)).fetchone()
        self.assertEqual(person["is_active"], 0)

    def test_preview_assignment_resources_and_export(self):
        _, admin, csrf = self.member("resource_sec")
        _, senior, _ = self.member("academic_head")
        pid, curator, token = self.member("curator", 8)
        self.member("curator", 11, 2)
        path = "/council/curriculum"

        def preview(data):
            return admin.post(
                path + "/preview", data=dict(csrf_token=csrf), files={"file": ("sample.csv", data)}
            )

        status, _, error_page = preview(b"Book,Grade\n")
        self.assertEqual(status, 400)
        self.assertIn("Use the right columns.", error_page)
        for _ in range(2):
            html = preview(b"grade, Subject ,chapter_name,subtopic\n7,Science,Life,Cells\n")[2]
            page_data = json.loads(re.search(r'id="page-data">(.*?)</script>', html)[1])
            form_model = next(node["props"] for node in page_data["body"] if node["view"] == "form")
            key = form_model["fields"][0]["props"]["props"]["defaultValue"]
            self.assertEqual(admin.post(path + "/import", data=dict(csrf_token=csrf, token=key))[0], 303)
        self.assertEqual(
            self.conn.execute("SELECT count(*) AS n FROM curriculum_concepts").fetchone()["n"], 1
        )
        data = json.loads(admin.get(path + "/options?grade=7")[2])[0]
        self.assertEqual(
            [r["person_id"] for r in json.loads(admin.get("/candidates/curator?grade=7")[2])], [pid]
        )
        self.assertEqual(
            admin.post(
                path + "/assign",
                data=dict(
                    csrf_token=csrf,
                    subject="Science",
                    grade=7,
                    curator=pid,
                    chapter=data["chapter_id"],
                    concept_ids=data["concept_id"],
                    deadline="2030-04-02",
                ),
            )[0],
            303,
        )
        task = self.conn.execute("SELECT chapter_task_id FROM chapter_tasks").fetchone()["chapter_task_id"]
        target = path + "/tasks/" + task
        self.assertEqual(curator.get(target)[0], 200)
        self.cfg.supabase_url = "https://storage.test"
        self.cfg.supabase_bucket = "resources"
        with patch("council_portal.services.storage.upload") as upload:
            result = curator.post(
                target + "/draft",
                data=dict(csrf_token=token, title="Worksheet", concept_ids=data["concept_id"]),
                files={"resource_file": ("worksheet.pdf", b"%PDF-1.4 example")},
            )
            self.assertNotIn("err=", result[1]["location"])
            upload.assert_called_once()
        uploaded = self.conn.execute(
            "SELECT item_id,external_url,stored_file_path FROM resource_item_versions WHERE original_filename='worksheet.pdf'"
        ).fetchone()
        self.assertTrue(
            uploaded["external_url"].startswith("https://storage.test/storage/v1/object/public/resources/")
        )
        for vid in ("abcdefghijk", "abcdefghij1"):
            result = curator.post(
                target + "/draft",
                data=dict(
                    csrf_token=token,
                    title="Film",
                    concept_ids=data["concept_id"],
                    external_url="https://youtu.be/" + vid,
                ),
            )
            self.assertNotIn("err=", result[1]["location"])
        self.assertEqual(curator.post(target + "/submit", data=dict(csrf_token=token))[0], 303)
        code, headers, body = senior.get("/review/academic_resources.csv")
        parsed = list(csv.reader(io.StringIO(body.lstrip("\ufeff"))))
        self.assertEqual(parsed[0][-3:], ["Resource 1", "Resource 2", "Resource 3"])
        self.assertEqual(parsed[1][3], "Cells")
        self.assertIn("academic_resources_review.csv", headers["content-disposition"])
        self.assertIn(uploaded["external_url"], parsed[1])
        with patch("council_portal.services.storage.delete_supabase_storage_objects") as delete:
            result = admin.post(
                path + "/items/" + uploaded["item_id"] + "/review",
                data=dict(csrf_token=csrf, decision="declined", comment="Duplicate"),
            )
            self.assertNotIn("err=", result[1]["location"])
            delete.assert_called_once_with(self.cfg, [uploaded["stored_file_path"]])
        self.assertNotIn(uploaded["external_url"], senior.get("/review/academic_resources.csv")[2])
        with patch("council_portal.services.storage.upload"):
            curator.post(
                target + "/draft",
                data=dict(csrf_token=token, title="Second Worksheet", concept_ids=data["concept_id"]),
                files={"resource_file": ("second.pdf", b"%PDF-1.4 example")},
            )
        item = self.conn.execute(
            "SELECT item_id,stored_file_path FROM resource_item_versions WHERE original_filename='second.pdf'"
        ).fetchone()
        with patch("council_portal.services.storage.delete_supabase_storage_objects") as delete:
            status, headers, _ = admin.post(path + "/items/" + item["item_id"] + "/delete", data={"csrf_token": csrf})
            self.assertEqual(status, 303)
            self.assertTrue(headers["location"].startswith(target + "?"))
            delete.assert_not_called()
        queued = self.conn.execute("SELECT object_ref FROM pending_storage_deletions").fetchone()
        self.assertEqual(queued["object_ref"], item["stored_file_path"])
