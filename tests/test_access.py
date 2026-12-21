import json
import re
import unittest

from council_portal.db import get_connection, set_setting
from council_portal.services.members import save_member
from tests.test_helpers import WSGIClient, make_test_env


def page_model(html):
    return json.loads(re.search(r'id="page-data">(.*?)</script>', html, re.S).group(1))


class InitialTasksFirst(unittest.TestCase):
    def setUp(self):
        self.cfg, self.app, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        self.conn = get_connection(self.cfg)
        self.addCleanup(self.conn.close)
        set_setting(self.conn, "access.initial_tasks_first", "on")

    def member(self, role, grade=9, index=1, login=True):
        alias = role.replace("_", "") + str(index)
        email = alias + "@gmail.com"
        pid = save_member(self.conn, self.cfg, role=role, grade=grade, section="A", sr_no=alias,
                          name=alias.capitalize() + " Test", user_id=email, password="Initial123")
        if not login:
            return pid, None, None
        client = WSGIClient(self.app)
        client.post("/login", data=dict(user_id=email, password="Initial123"))
        csrf = client.csrf_token("/change-password")
        client.post("/change-password", data=dict(csrf_token=csrf, password="Updated123", confirm="Updated123"))
        client.post("/login", data=dict(user_id=email, password="Updated123"))
        return pid, client, client.csrf_token()

    def access(self, client):
        code, _, html = client.get("/access")
        self.assertEqual(code, 200)
        return page_model(html)["body"][1]["props"]

    def test_locked_member_sees_only_initial_task(self):
        _, mentor, csrf = self.member("mentor")
        model = page_model(mentor.get("/activity")[2])
        self.assertEqual(model["links"], [["/activity", "Dashboard"], ["/council/initial-tasks", "My Initial Task"],
                                          ["/council/tutor-test", "Tutor Test"]])
        dash = model["body"][0]["props"]
        self.assertEqual(dash["initial"]["title"], "Basic Tutor Test")
        self.assertEqual(dash["locked"]["step"], 0)
        self.assertNotIn("work", dash)
        self.assertEqual(mentor.get("/council/tutor-test")[0], 200)
        self.assertEqual(mentor.get("/council/initial-tasks")[0], 200)
        code, headers, _ = mentor.get("/calendar")
        self.assertEqual((code, headers["location"]), (303, "/activity?locked=1"))
        self.assertEqual(mentor.get("/council/mentoring")[0], 303)
        self.assertEqual(mentor.get("/access")[0], 303)
        self.assertEqual(mentor.post("/council/mentoring/request", data={"csrf_token": csrf})[0], 403)

    def test_secretary_sees_own_cell_logins_but_cannot_unlock(self):
        mentor_id, _, _ = self.member("mentor")
        self.member("curator", login=False)
        self.member("mentor", index=2, login=False)
        _, sec, sec_csrf = self.member("student_support_sec", grade=11)
        self.assertEqual(sec.get("/calendar")[0], 200)  # secretaries are never locked
        props = self.access(sec)
        self.assertIsNone(props["access"])
        names = {p["name"]: p for p in props["people"]}
        self.assertEqual(set(names), {"Mentor1 Test", "Mentor2 Test", "Studentsupportsec1 Test"})
        self.assertTrue(names["Mentor1 Test"]["online"])
        self.assertTrue(names["Mentor1 Test"]["firstLogin"])
        self.assertEqual(names["Mentor2 Test"]["firstLogin"], "")
        self.assertEqual(props["stats"], {"members": 3, "loggedIn": 2, "online": 2})
        code, _, _ = sec.post("/access/unlock", data={"csrf_token": sec_csrf, "action": "unlock", "person_id": mentor_id})
        self.assertEqual(code, 403)

    def test_general_secretary_unlocks_one_member_all_checked_or_everyone(self):
        mentor_id, mentor, _ = self.member("mentor")
        rep_id, rep, _ = self.member("class_rep")
        _, gs, csrf = self.member("general_sec", grade=12)
        self.assertEqual(gs.get("/calendar")[0], 200)
        access = self.access(gs)["access"]
        self.assertTrue(access["on"])
        self.assertEqual(access["ready"], 0)
        self.assertEqual({r["name"] for r in access["rows"]}, {"Mentor1 Test", "Classrep1 Test"})

        gs.post("/access/unlock", data={"csrf_token": csrf, "action": "unlock", "person_id": mentor_id})
        self.assertEqual(mentor.get("/calendar")[0], 200)
        self.assertIsNone(page_model(mentor.get("/activity")[2])["body"][0]["props"]["locked"])
        gs.post("/access/unlock", data={"csrf_token": csrf, "action": "lock", "person_id": mentor_id})
        self.assertEqual(mentor.get("/calendar")[0], 303)

        # A checked task makes the member ready; "unlock all checked" opens their dashboard.
        self.conn.execute(
            """INSERT INTO initial_tasks(task_id,academic_year,person_id,role_code,status,created_at,updated_at)
            VALUES ('t1',?,?,'class_rep','accepted','x','x')""", (self.cfg.academic_year, rep_id))
        self.assertEqual(self.access(gs)["access"]["ready"], 1)
        gs.post("/access/unlock", data={"csrf_token": csrf, "action": "verified"})
        self.assertEqual(rep.get("/calendar")[0], 200)
        self.assertEqual(mentor.get("/calendar")[0], 303)

        # Turning the switch off opens everything for everyone.
        gs.post("/access/mode", data={"csrf_token": csrf, "mode": "off"})
        self.assertEqual(mentor.get("/calendar")[0], 200)


if __name__ == "__main__":
    unittest.main()
