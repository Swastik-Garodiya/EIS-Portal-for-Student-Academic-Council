import json
import random
import re
import unittest

from council_portal.db import get_connection
from council_portal.services.members import save_member
from council_portal.tutor_test import QUESTION_COUNT, build_paper, grade_window, iso, score_paper, utc_now
from council_portal.tutor_test_bank import SUBJECTS, starter_questions
from tests.test_helpers import WSGIClient, make_test_env

BASE = "/council/tutor-test"


def page_model(html):
    return json.loads(re.search(r'id="page-data">(.*?)</script>', html, re.S).group(1))


def find_view(model, name):
    if isinstance(model, list):
        for item in model:
            found = find_view(item, name)
            if found:
                return found
    elif isinstance(model, dict):
        if model.get("view") == name:
            return model["props"]
        for value in model.values():
            found = find_view(value, name)
            if found:
                return found
    return None


class QuestionBank(unittest.TestCase):
    def test_starter_bank_is_well_formed(self):
        questions = starter_questions()
        self.assertEqual(len({q["question_id"] for q in questions}), len(questions))
        for q in questions:
            self.assertIn(q["subject"], SUBJECTS)
            self.assertEqual(len(q["options"]), 4, q["prompt"])
            self.assertEqual(len(set(q["options"])), 4, q["prompt"])

    def test_paper_comes_from_the_grades_below_and_is_balanced(self):
        self.assertEqual(grade_window(9), [5, 6, 7, 8])
        self.assertEqual(grade_window(6), [3, 4, 5])
        pool = [q for q in starter_questions() if q["subject"] == "Science" and q["grade"] in grade_window(9)]
        paper = build_paper(pool, random.Random(1))
        self.assertEqual(len(paper), QUESTION_COUNT)
        self.assertEqual(sorted({q["grade"] for q in paper}), [5, 6, 7, 8])
        self.assertEqual([q["grade"] for q in paper].count(5), 5)
        right = {q["id"]: q["answer"] for q in paper}
        self.assertEqual(score_paper(paper, right)["score"], QUESTION_COUNT)
        self.assertEqual(score_paper(paper, {})["score"], 0)


class TutorTestFlow(unittest.TestCase):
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

    def attempt(self, pid):
        return self.conn.execute("SELECT * FROM tutor_test_attempts WHERE person_id=?", (pid,)).fetchone()

    def start(self, client, csrf, subject="Mathematics"):
        code, headers, _ = client.post(f"{BASE}/start", data={"csrf_token": csrf, "subject": subject})
        self.assertEqual(code, 303)
        return headers["location"]

    def test_mentor_takes_test_then_secretary_records_oral_check(self):
        mentor, client, csrf = self.member("mentor", grade=9)
        _, support, support_csrf = self.member("student_support_sec", grade=11)

        code, _, html = client.get(BASE)
        self.assertEqual(code, 200)
        self.assertIn([BASE, "Tutor Test"], page_model(html)["links"])
        home = find_view(page_model(html)["body"], "tutorHome")
        self.assertEqual(home["grade"], 9)
        self.assertEqual([c["subject"] for c in home["subjects"]], list(SUBJECTS))

        location = self.start(client, csrf)
        self.assertEqual(self.start(client, csrf), location)  # starting again resumes the same test
        code, _, html = client.get(location)
        test = find_view(page_model(html)["body"], "tutorTest")
        self.assertEqual(len(test["questions"]), QUESTION_COUNT)
        self.assertNotIn("answer", test["questions"][0])
        self.assertGreater(test["secondsLeft"], 24 * 60)

        paper = json.loads(self.attempt(mentor)["paper_json"])
        self.assertTrue(all(5 <= q["grade"] <= 8 for q in paper))
        first = paper[0]
        code, _, body = client.post(f"{location}/save", json_body={"csrf_token": csrf, "answers": {first["id"]: first["answer"], "bogus": 1}})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(self.attempt(mentor)["answers_json"]), {first["id"]: first["answer"]})

        # The secretary cannot see the questions while the test is running.
        code, _, html = support.get(location)
        self.assertIn("taking this test now", html)

        answers = {f"q_{q['id']}": str(q["answer"]) for q in paper[1:16]}
        self.assertEqual(client.post(f"{location}/submit", data={"csrf_token": csrf, **answers})[0], 303)
        row = self.attempt(mentor)
        self.assertEqual((row["status"], row["score"], row["total"]), ("submitted", 16, QUESTION_COUNT))
        code, _, html = client.get(location)
        result = find_view(page_model(html)["body"], "tutorResult")
        self.assertEqual(result["pct"], 80)
        self.assertNotIn("Their answer", html)  # the student does not see the answer key

        code, _, _ = client.post(f"{BASE}/start", data={"csrf_token": csrf, "subject": "Mathematics"})
        self.assertEqual(code, 400)  # one attempt per subject until a retest is allowed

        oral = {"csrf_token": csrf, "explains": "4", "terms": "4", "follow_up": "5", "decision": "passed"}
        self.assertEqual(client.post(f"{location}/oral", data=oral)[0], 403)
        code, _, html = support.get(location)
        self.assertIn("Their answer", html)
        self.assertIn("Oral check", html)
        oral["csrf_token"] = support_csrf
        self.assertEqual(support.post(f"{location}/oral", data={**oral, "explains": "9"})[0], 400)
        self.assertEqual(support.post(f"{location}/oral", data=oral)[0], 303)
        self.assertEqual(self.attempt(mentor)["decision"], "passed")
        task = self.conn.execute("SELECT * FROM initial_tasks WHERE person_id=? AND role_code='mentor'", (mentor,)).fetchone()
        self.assertEqual(task["status"], "passed")
        self.assertIn("16/20", json.loads(task["review_json"])["note"])

        code, _, html = support.get(BASE)
        self.assertIn("Results and oral checks", html)
        self.assertIn("mentor1", html)

    def test_retest_allows_a_new_attempt_and_others_cannot_open_a_test(self):
        mentor, client, csrf = self.member("mentor", grade=7)
        _, other, _ = self.member("mentor", grade=7, index=2)
        _, support, support_csrf = self.member("student_support_sec", grade=11)
        location = self.start(client, csrf, "English")
        self.assertEqual(other.get(location)[0], 403)
        client.post(f"{location}/submit", data={"csrf_token": csrf})
        self.assertEqual(self.attempt(mentor)["score"], 0)
        support.post(f"{location}/oral", data={"csrf_token": support_csrf, "explains": "1", "terms": "2",
                                                "follow_up": "1", "decision": "retest"})
        second = self.start(client, csrf, "English")
        self.assertNotEqual(second, location)

    def test_time_up_closes_the_test_with_saved_answers(self):
        mentor, client, csrf = self.member("mentor", grade=10)
        location = self.start(client, csrf, "Science")
        paper = json.loads(self.attempt(mentor)["paper_json"])
        client.post(f"{location}/save", json_body={"csrf_token": csrf, "answers": {paper[0]["id"]: paper[0]["answer"]}})
        past = iso(utc_now().replace(year=2020))
        self.conn.execute("UPDATE tutor_test_attempts SET deadline_at=? WHERE person_id=?", (past, mentor))
        code, _, body = client.post(f"{location}/save", json_body={"csrf_token": csrf, "answers": {}})
        self.assertTrue(json.loads(body)["closed"])
        row = self.attempt(mentor)
        self.assertEqual((row["status"], row["score"], row["auto_submitted"]), ("submitted", 1, 1))

    def test_secretary_adds_and_removes_questions(self):
        _, support, csrf = self.member("student_support_sec", grade=11)
        mentor, client, mentor_csrf = self.member("mentor", grade=6)
        question = {"csrf_token": csrf, "subject": "Mathematics", "grade": "5", "topic": "Fractions",
                    "prompt": "Which is bigger, 2/3 or 3/5?", "option0": "2/3", "option1": "3/5",
                    "option2": "They are equal", "option3": "Cannot say"}
        self.assertEqual(client.post(f"{BASE}/questions", data={**question, "csrf_token": mentor_csrf})[0], 403)
        self.assertEqual(support.post(f"{BASE}/questions", data={**question, "option3": "2/3"})[0], 400)
        self.assertEqual(support.post(f"{BASE}/questions", data=question)[0], 303)
        qid = self.conn.execute("SELECT question_id FROM tutor_test_questions").fetchone()["question_id"]
        self.assertIn("Which is bigger", support.get(BASE)[2])
        location = self.start(client, mentor_csrf)
        paper = json.loads(self.attempt(mentor)["paper_json"])
        self.assertEqual(len(paper), 16)  # 15 starter questions for Grades 3-5, plus the new one
        self.assertIn(qid, [q["id"] for q in paper])
        self.assertTrue(location)
        self.assertEqual(support.post(f"{BASE}/questions/{qid}/remove", data={"csrf_token": csrf})[0], 303)
        self.assertNotIn("Which is bigger", support.get(BASE)[2])

    def test_admins_preview_the_test_without_recording_it(self):
        _, client, _ = self.member("mentor", grade=9)
        _, admin, _ = self.member("president", grade=12)
        self.assertEqual(client.get(f"{BASE}/preview?subject=Science&grade=9")[0], 403)
        code, _, html = admin.get(BASE)
        self.assertIn("Preview the test", html)
        code, _, html = admin.get(f"{BASE}/preview?subject=Social%20Science&grade=7")
        self.assertEqual(code, 200)
        test = find_view(page_model(html)["body"], "tutorTest")
        self.assertTrue(test["preview"])
        self.assertEqual(len(test["questions"]), QUESTION_COUNT)
        self.assertTrue(all(3 <= q["grade"] <= 6 and "answer" in q for q in test["questions"]))
        self.assertEqual(admin.get(f"{BASE}/preview?subject=Art&grade=7")[0], 400)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM tutor_test_attempts").fetchone()["n"], 0)


if __name__ == "__main__":
    unittest.main()
