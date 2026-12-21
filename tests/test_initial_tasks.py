import json
import re
import unittest

from council_portal.db import get_connection
from council_portal.initial_tasks import CASES, FORM_QUESTIONS, RESPONSE_FRAMEWORK
from council_portal.services.members import save_member
from tests.test_helpers import WSGIClient, make_test_env

BASE = "/council/initial-tasks"


def page_model(html):
    return json.loads(re.search(r'id="page-data">(.*?)</script>', html, re.S).group(1))


class InitialTasks(unittest.TestCase):
    def setUp(self):
        self.cfg, self.app, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        self.conn = get_connection(self.cfg)
        self.addCleanup(self.conn.close)

    def member(self, role, grade=9, index=1):
        alias = role.replace("_", "") + str(index)
        email = alias + "@gmail.com"
        pid = save_member(self.conn, self.cfg, role=role, grade=grade, section="A", sr_no=alias,
                          name=alias, user_id=email, password="Initial123")
        client = WSGIClient(self.app)
        client.post("/login", data=dict(user_id=email, password="Initial123"))
        csrf = client.csrf_token("/change-password")
        client.post("/change-password", data=dict(csrf_token=csrf, password="Updated123", confirm="Updated123"))
        return pid, client, csrf

    def task(self, pid, role):
        return self.conn.execute(
            "SELECT * FROM initial_tasks WHERE person_id=? AND role_code=?", (pid, role)
        ).fetchone()

    def test_every_member_sees_initial_task_on_dashboard(self):
        _, client, _ = self.member("mentor")
        code, _, html = client.get("/activity")
        self.assertEqual(code, 200)
        model = page_model(html)
        self.assertEqual(model["links"][0], ["/activity", "Dashboard"])
        self.assertNotIn([BASE, "Initial Tasks"], model["links"])
        dash = model["body"][0]["props"]
        self.assertEqual(dash["initial"]["title"], "Basic Tutor Test")
        self.assertEqual(dash["initial"]["status"], "Test pending")
        self.assertEqual([b["name"] for b in dash["badges"]][0], "Tutor Ready")
        self.assertFalse(any(b["earned"] for b in dash["badges"]))
        self.assertEqual(client.get(BASE)[0], 200)

    def test_class_rep_drafts_then_submits_and_general_secretary_returns_then_accepts(self):
        rep, client, csrf = self.member("class_rep")
        _, gs, gs_csrf = self.member("general_sec", grade=12)
        questions = FORM_QUESTIONS["class_rep"]
        draft = {"csrf_token": csrf, "action": "draft", "answer0": "Most chapters are on track."}
        self.assertEqual(client.post(f"{BASE}/class_rep/save", data=draft)[0], 303)
        self.assertEqual(self.task(rep, "class_rep")["status"], "draft")

        incomplete = {"csrf_token": csrf, "answer0": "Only one answer"}
        self.assertEqual(client.post(f"{BASE}/class_rep/save", data=incomplete)[0], 400)

        full = {"csrf_token": csrf, **{f"answer{i}": f"Answer {i}" for i in range(len(questions))}}
        self.assertEqual(client.post(f"{BASE}/class_rep/save", data=full)[0], 303)
        row = self.task(rep, "class_rep")
        self.assertEqual(row["status"], "submitted")
        self.assertEqual(json.loads(row["answers_json"])[questions[2]], "Answer 2")
        self.assertEqual(client.post(f"{BASE}/class_rep/save", data=full)[0], 400)

        # Another member's post cannot submit this task, nor open it.
        _, mentor, mentor_csrf = self.member("mentor", index=2)
        self.assertEqual(mentor.post(f"{BASE}/class_rep/save", data={**full, "csrf_token": mentor_csrf})[0], 403)
        self.assertEqual(mentor.get(f"{BASE}/view/{row['task_id']}")[0], 403)

        self.assertIn("Review", gs.get(BASE)[2])
        self.assertEqual(gs.get(f"{BASE}/view/{row['task_id']}")[0], 200)
        review = f"{BASE}/view/{row['task_id']}/review"
        self.assertEqual(gs.post(review, data={"csrf_token": gs_csrf, "decision": "returned"})[0], 400)
        self.assertEqual(gs.post(review, data={"csrf_token": gs_csrf, "decision": "returned",
                                               "comment": "Add survey counts."})[0], 303)
        self.assertEqual(self.task(rep, "class_rep")["status"], "returned")
        self.assertIn("Add survey counts.", client.get(BASE)[2])

        self.assertEqual(client.post(f"{BASE}/class_rep/save", data=full)[0], 303)
        self.assertEqual(gs.post(review, data={"csrf_token": gs_csrf, "decision": "accepted"})[0], 303)
        self.assertEqual(self.task(rep, "class_rep")["status"], "accepted")

    def test_research_secretary_assigns_case_and_scores_analysis(self):
        analyst, client, csrf = self.member("analyst", grade=9)
        _, sec, sec_csrf = self.member("research_sec", grade=11)
        self.assertIn("has not assigned your case yet", client.get(BASE)[2])
        heading_count = len(RESPONSE_FRAMEWORK)
        answers = {f"answer{i}": f"Point {i}" for i in range(heading_count)}
        self.assertEqual(client.post(f"{BASE}/analyst/save", data={"csrf_token": csrf, **answers})[0], 400)

        self.assertEqual(sec.post(f"{BASE}/cases", data={"csrf_token": sec_csrf, "analyst": analyst, "case": "99"})[0], 400)
        self.assertEqual(sec.post(f"{BASE}/cases", data={"csrf_token": sec_csrf, "analyst": analyst, "case": "5"})[0], 303)
        html = client.get(BASE)[2]
        self.assertIn(CASES[4]["title"], html)
        self.assertIn("Error coding in Unit 3", html)

        self.assertEqual(client.post(f"{BASE}/analyst/save", data={"csrf_token": csrf, **answers})[0], 303)
        row = self.task(analyst, "analyst")
        self.assertEqual((row["status"], row["case_number"]), ("submitted", 5))
        mail = self.conn.execute("SELECT count(*) AS n FROM mail_events WHERE event_type='initial_case_assigned'").fetchone()
        self.assertEqual(mail["n"], 1)

        review = f"{BASE}/view/{row['task_id']}/review"
        scores = dict(evidence="20", reasoning="21", limitations="12", recommendation="20", clarity="8")
        self.assertEqual(sec.post(review, data={"csrf_token": sec_csrf, "decision": "accepted",
                                                **scores, "clarity": "11"})[0], 400)
        self.assertEqual(sec.post(review, data={"csrf_token": sec_csrf, "decision": "accepted", **scores})[0], 303)
        result = json.loads(self.task(analyst, "analyst")["review_json"])
        self.assertEqual((result["total"], result["band"]), (81, "Strong analysis"))
        self.assertIn("81 / 100", client.get(BASE)[2])

    def test_only_cell_secretaries_assign_cases_and_record_tutor_tests(self):
        analyst, client, csrf = self.member("analyst")
        mentor, mentor_client, _ = self.member("mentor", index=2)
        _, support, support_csrf = self.member("student_support_sec", index=3)
        self.assertEqual(client.post(f"{BASE}/cases", data={"csrf_token": csrf, "analyst": analyst, "case": "1"})[0], 403)
        self.assertEqual(support.post(f"{BASE}/cases", data={"csrf_token": support_csrf, "analyst": analyst, "case": "1"})[0], 403)
        self.assertEqual(client.post(f"{BASE}/tutor-test", data={"csrf_token": csrf, "mentor": mentor, "result": "passed"})[0], 403)

        self.assertEqual(support.post(f"{BASE}/settings", data={"csrf_token": support_csrf, "key": "tutor_test",
                                                                "value": "Monday, Assembly, Digital Library"})[0], 303)
        self.assertEqual(support.post(f"{BASE}/settings", data={"csrf_token": support_csrf, "key": "due",
                                                                "value": "2026-12-24"})[0], 403)
        self.assertEqual(support.post(f"{BASE}/tutor-test", data={"csrf_token": support_csrf, "mentor": analyst,
                                                                  "result": "passed"})[0], 400)
        self.assertEqual(support.post(f"{BASE}/tutor-test", data={"csrf_token": support_csrf, "mentor": mentor,
                                                                  "result": "passed", "note": "Clear explanation"})[0], 303)
        html = mentor_client.get(BASE)[2]
        self.assertIn("Monday, Assembly, Digital Library", html)
        self.assertIn("Passed", html)

        # The support secretary tracks mentors only, not analysts.
        progress = support.get(BASE)[2]
        self.assertIn("mentor2", progress)
        self.assertNotIn("analyst1", progress)

    def test_curator_sees_allotted_chapter_and_admin_sets_due_date(self):
        _, curator, _ = self.member("curator")
        _, admin, admin_csrf = self.member("president", grade=12)
        self.assertIn("has not allotted your chapter yet", curator.get(BASE)[2])
        self.assertEqual(admin.post(f"{BASE}/settings", data={"csrf_token": admin_csrf, "key": "due",
                                                              "value": "2026-12-24"})[0], 303)
        self.assertIn("Due by 2026-12-24.", curator.get(BASE)[2])
        self.assertIn("Chapter not allotted", admin.get(BASE)[2])

        # Admins can give each post its own due date; the dashboard counts down to it.
        self.assertEqual(admin.post(f"{BASE}/settings", data={"csrf_token": admin_csrf, "key": "due", "next": "/activity",
                                                              "due_curator": "2030-01-10"})[:2][0], 303)
        dash = page_model(curator.get("/activity")[2])["body"][0]["props"]
        self.assertEqual(dash["initial"]["due"], "10 Jan 2030")
        self.assertGreater(dash["initial"]["daysLeft"], 0)
        council = page_model(admin.get("/activity")[2])["body"][0]["props"]["council"]
        groups = {g["key"]: g for g in council["groups"]}
        self.assertEqual(groups["curator"]["dueIso"], "2030-01-10")
        self.assertEqual(groups["mentor"]["dueIso"], "2026-12-24")
        self.assertEqual((groups["curator"]["done"], groups["curator"]["total"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
