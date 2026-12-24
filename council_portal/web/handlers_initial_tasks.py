"""Initial Tasks: each council post's starter task from the induction, with progress for secretaries."""

import json
from uuid import uuid4

from council_portal.config import SENIOR_ROLES
from council_portal.db import get_setting, set_setting, transaction, utc_now_iso
from council_portal.domain import validate_date_iso
from council_portal.initial_tasks import (
    CASE_INSTRUCTIONS, CASES, CASES_BY_NUMBER, FORM_QUESTIONS, MONITORS, RESPONSE_FRAMEWORK, RUBRIC,
    SAFEGUARD_NOTE, SUBMITTING_ROLES, TASKS, TRACKED_ROLES, score_band, suggested_case,
)
from council_portal.services.auth_service import record_activity, record_audit
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.web.handlers_ops import page
from council_portal.web.router import Response
from council_portal.web.templates import element, field, form, hidden, panels, role_label, table

BASE = "/council/initial-tasks"
DUE_KEY = "initial_tasks.due_date"
TEST_KEY = "initial_tasks.tutor_test"
MAX_ANSWER_CHARS = 4000

STATUS_LABELS = {
    None: "Not started",
    "assigned": "Assigned",
    "draft": "Draft saved",
    "submitted": "Submitted for review",
    "returned": "Returned for changes",
    "accepted": "Accepted",
    "passed": "Passed",
    "retest": "Retest needed",
}
CHAPTER_LABELS = {
    "assigned": "Assigned",
    "in_progress": "In progress",
    "awaiting_review": "Awaiting review",
    "returned": "Returned",
    "complete": "Complete",
}


def due_for(conn, role):
    """The due date admins set for a post, else the council-wide one."""
    return get_setting(conn, f"{DUE_KEY}.{role}") or get_setting(conn, DUE_KEY)


def questions_for(role):
    if role == "analyst":
        return [heading for heading, _ in RESPONSE_FRAMEWORK]
    return FORM_QUESTIONS[role]


def task_row(conn, year, person_id, role):
    return conn.execute(
        "SELECT * FROM initial_tasks WHERE academic_year=? AND person_id=? AND role_code=?",
        (year, person_id, role),
    ).fetchone()


def council_members(conn, year, roles):
    if not roles:
        return []
    marks = ",".join("?" for _ in roles)
    return conn.execute(
        f"""SELECT p.person_id,p.full_name,ra.role_code,ra.grade,ra.section FROM role_assignments ra
        JOIN persons p ON p.person_id=ra.person_id
        WHERE ra.academic_year=? AND ra.is_active=1 AND p.is_active=1 AND ra.role_code IN ({marks})
        ORDER BY ra.role_code,ra.grade,ra.section,p.full_name""",
        (year, *roles),
    ).fetchall()


def require_member_role(conn, year, person_id, role):
    if not any(m["person_id"] == person_id for m in council_members(conn, year, [role])):
        raise ValueError(f"Choose an active {role_label(role)}.")


def monitored_roles(ctx):
    if ctx.is_senior:
        return list(TRACKED_ROLES)
    roles = []
    for code, tracked in MONITORS.items():
        if ctx.has_role(code):
            roles += [r for r in tracked if r not in roles]
    return roles


def can_review(ctx, role):
    if ctx.is_senior:
        return True
    return role == "analyst" and ctx.has_role("research_sec")


def class_label(member):
    if member["grade"] is None:
        return ""
    return f"{member['grade']}-{member['section']}" if member["section"] else str(member["grade"])


def chapter_tasks(conn, year, person_id):
    """A curator's chapters in the order they were allotted. Read for every curator at once and shared."""
    def load():
        by_curator = {}
        for r in conn.execute(
                """SELECT ct.curator_person_id,ct.chapter_task_id,ct.status,cc.chapter_title,ca.grade,ca.subject,ca.deadline
                FROM chapter_tasks ct JOIN curriculum_assignments ca ON ca.assignment_id=ct.assignment_id
                JOIN curriculum_chapters cc ON cc.chapter_id=ct.chapter_id
                WHERE ca.academic_year=? ORDER BY ct.created_at""", (year,)).fetchall():
            by_curator.setdefault(r["curator_person_id"], []).append(r)
        return by_curator
    return conn.memo(("chapter_tasks_by_allotment", year), load).get(person_id, [])


def case_view(number):
    case = CASES_BY_NUMBER[number]
    return element(
        "section",
        element("h3", f"Case {number:02d} · {case['title']}"),
        element("p", f"{case['level']} · {case['grade_label']} {case['subject']} · Focus: {case['focus']}"),
        element("h4", "Case background"),
        element("p", case["background"]),
        element("h4", "Situation and evidence"),
        table(["Evidence", "Details"], case["evidence"]),
        element("h4", "Analytical questions"),
        element("ol", *[element("li", q) for q in case["questions"]]),
        element(
            "details",
            element("summary", "Instructions for Academic Analysts"),
            element("ul", *[element("li", line) for line in CASE_INSTRUCTIONS]),
            element("p", "All cases are fictional training cases in an NCERT/CBSE context."),
        ),
        className="case",
    )


def answer_form(req, role, saved):
    boxes = []
    guidance = dict(RESPONSE_FRAMEWORK) if role == "analyst" else {}
    for i, question in enumerate(questions_for(role)):
        parts = [element("strong", question)]
        if question in guidance:
            parts.append(element("small", guidance[question]))
        parts.append(element("textarea", name=f"answer{i}", rows=5, maxLength=MAX_ANSWER_CHARS,
                             defaultValue=saved.get(question, "")))
        boxes.append(element("label", *parts))
    boxes.append(element("button", "Save Draft", type="submit", name="action", value="draft",
                         formNoValidate=True, className="secondary"))
    return form(req, f"{BASE}/{role}/save", boxes, "Submit for Review")


def answers_view(row, role):
    saved = json.loads(row["answers_json"] or "{}")
    return table(["Question", "Answer"], ([q, saved.get(q, "")] for q in questions_for(role)))


def review_view(row, role):
    review = json.loads(row["review_json"] or "{}")
    if not review:
        return []
    parts = []
    if role == "analyst" and review.get("scores"):
        labels = {key: (label, top) for key, label, top in RUBRIC}
        parts.append(table(
            ["Criterion", "Marks"],
            [*([labels[k][0], f"{v} / {labels[k][1]}"] for k, v in review["scores"].items()),
             ["Total", f"{review['total']} / 100 · {review['band']}"]],
        ))
    if review.get("comment"):
        parts.append(element("p", element("strong", "Reviewer comment: "), review["comment"]))
    if review.get("note"):
        parts.append(element("p", element("strong", "Note: "), review["note"]))
    return parts


def my_task(req, role):
    """The body of the member's own task card for one post."""
    conn, year = req.conn, req.config.academic_year
    row = task_row(conn, year, req.ctx.person_id, role)
    status = row["status"] if row else None
    body = [element("p", TASKS[role]["summary"])]
    if role == "mentor":
        details = get_setting(conn, TEST_KEY)
        body.append(element("p", element("strong", "Test details: "), details or "To be announced."))
        body.append(element("p", element("strong", "Result: "), STATUS_LABELS[status] if row else "Test pending"))
        body += review_view(row, role) if row else []
        body.append(element("a", "Open the Tutor Test", href="/council/tutor-test", className="btn btn-big"))
    elif role == "curator":
        rows = chapter_tasks(conn, year, req.ctx.person_id)
        body.append(table(
            ["Grade", "Subject", "Chapter", "Deadline", "Status"],
            ([r["grade"], r["subject"],
              element("a", r["chapter_title"], href=f"/council/curriculum/tasks/{r['chapter_task_id']}"),
              r["deadline"], CHAPTER_LABELS.get(r["status"], r["status"])] for r in rows),
        ) if rows else element("p", "Your Academic Resources Secretary has not allotted your chapter yet."))
    elif role in SUBMITTING_ROLES:
        body.append(element("p", element("strong", "Status: "), STATUS_LABELS[status]))
        if role == "analyst" and not (row and row["case_number"]):
            body.append(element("p", "Your Research and Insights Secretary has not assigned your case yet."))
            return body
        if role == "analyst":
            body.append(case_view(row["case_number"]))
        else:
            body.append(element("p", SAFEGUARD_NOTE, className="note"))
        body += review_view(row, role) if row else []
        if status in (None, "assigned", "draft", "returned"):
            body.append(element("h4", "Your response" if role != "analyst" else "Your analysis"))
            body.append(answer_form(req, role, json.loads(row["answers_json"]) if row else {}))
        else:
            body.append(answers_view(row, role))
    return body


def progress(req, roles):
    conn, year = req.conn, req.config.academic_year
    rows = {
        (r["person_id"], r["role_code"]): r
        for r in conn.execute("SELECT * FROM initial_tasks WHERE academic_year=?", (year,)).fetchall()
    }
    out = []
    for m in council_members(conn, year, roles):
        role = m["role_code"]
        row = rows.get((m["person_id"], role))
        status, detail, action = STATUS_LABELS[row["status"] if row else None], "", ""
        if role == "curator":
            chapters = chapter_tasks(conn, year, m["person_id"])
            status = ", ".join(CHAPTER_LABELS.get(c["status"], c["status"]) for c in chapters) or "Chapter not allotted"
            detail = "; ".join(f"Grade {c['grade']} {c['subject']}: {c['chapter_title']}" for c in chapters)
        elif role == "mentor":
            status = STATUS_LABELS[row["status"]] if row else "Test pending"
            detail = json.loads(row["review_json"]).get("note", "") if row else ""
        elif role == "analyst" and not (row and row["case_number"]):
            status = "Case not assigned"
        elif role == "analyst":
            review = json.loads(row["review_json"] or "{}")
            detail = f"Case {row['case_number']:02d}: {CASES_BY_NUMBER[row['case_number']]['title']}"
            if review.get("total") is not None:
                detail += f" · {review['total']}/100"
        if row and role in SUBMITTING_ROLES and row["status"] in ("submitted", "returned", "accepted"):
            label = "Review" if row["status"] == "submitted" and can_review(req.ctx, role) else "Open"
            action = element("a", label, href=f"{BASE}/view/{row['task_id']}")
        out.append([m["full_name"], role_label(role), class_label(m), TASKS[role]["title"], status, detail, action])
    return table(["Member", "Post", "Class", "Task", "Status", "Details", ""], out)


def register_initial_task_routes(router):
    @router.get(BASE)
    def home(req):
        ctx, conn = req.ctx, req.conn
        own = [role for role in TASKS if ctx.has_role(role)]
        due = next((due_for(conn, role) for role in own if role in TRACKED_ROLES), "")
        body = [element("p", element("a", "← Back to your dashboard", href="/activity")),
                element("p", f"Due by {due}." if due else "Your initial task from the induction, with what each post submits.")]
        for role in own:
            body.append(element("section", element("h2", f"{TASKS[role]['title']} · {role_label(role)}"),
                                *my_task(req, role), className="card"))
        if not own:
            body.append(element("section", element("p", "No initial task is set for your post."), className="card"))
        roles = monitored_roles(ctx)
        items = []
        if roles:
            items.append(("Progress", progress(req, roles)))
        if ctx.is_senior or ctx.has_role("research_sec"):
            analysts = council_members(conn, req.config.academic_year, ["analyst"])
            choices = [(m["person_id"], f"{m['full_name']} (Grade {class_label(m)})") for m in analysts]
            cases = [(c["number"], f"{c['number']:02d} · {c['level']} · {c['grade_label']} {c['subject']} · {c['title']}")
                     for c in CASES]
            hint = "Suggested by analyst grade: Foundation (cases 1-4) for Grades 6-8, Intermediate (5-8) for 9-10, Advanced (9-12) for 11-12."
            items.append(("Assign Case Studies", [element("p", hint)] + (
                form(req, BASE + "/cases", field("Analyst", "analyst", choices=choices) + field("Case", "case", choices=cases), "Assign Case")
                if choices else element("p", "No active Academic Analysts."))))
        if ctx.is_senior or ctx.has_role("student_support_sec"):
            mentors = council_members(conn, req.config.academic_year, ["mentor"])
            choices = [(m["person_id"], f"{m['full_name']} (Grade {class_label(m)})") for m in mentors]
            items.append(("Tutor Test", [
                form(req, BASE + "/settings", hidden("key", "tutor_test")
                     + field("Test date, time and venue", "value", value=get_setting(conn, TEST_KEY)), "Save Test Details"),
                element("h3", "Record a result"),
                form(req, BASE + "/tutor-test",
                     field("Mentor", "mentor", choices=choices)
                     + field("Result", "result", choices=[("passed", "Passed"), ("retest", "Retest needed")])
                     + field("Note (optional)", "note", required=False), "Save Result")
                if choices else element("p", "No active Student Mentors."),
            ]))
        if ctx.is_senior:
            dates = []
            for role in TRACKED_ROLES:
                dates += field(f"{role_label(role)}: due on", f"due_{role}", kind="date",
                               value=get_setting(conn, f"{DUE_KEY}.{role}") or get_setting(conn, DUE_KEY), required=False)
            items.append(("Due Dates", form(req, BASE + "/settings", hidden("key", "due") + dates, "Save Due Dates")))
        if items:
            body.append(element("h2", "Cell Progress"))
            body.append(panels(items, "Progress" if roles else ""))
        return page(req, "Initial Tasks", body)

    @router.post(BASE + "/{role}/save")
    def save(req):
        role = req.path_params["role"]
        if role not in SUBMITTING_ROLES or not req.ctx.has_role(role):
            raise PermissionError("This task belongs to another post.")
        conn, year, now = req.conn, req.config.academic_year, utc_now_iso()
        submit = req.form_one("action") != "draft"
        answers = {q: req.form_one(f"answer{i}").strip()[:MAX_ANSWER_CHARS] for i, q in enumerate(questions_for(role))}
        if submit and not all(answers.values()):
            raise ValueError("Answer every question before submitting. Use Save Draft to keep your work.")
        status = "submitted" if submit else "draft"
        with transaction(conn):
            row = task_row(conn, year, req.ctx.person_id, role)
            if row is None and role != "analyst":
                task_id = uuid4().hex
                conn.execute(
                    """INSERT INTO initial_tasks(task_id,academic_year,person_id,role_code,status,answers_json,
                    submitted_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (task_id, year, req.ctx.person_id, role, status, json.dumps(answers, ensure_ascii=False),
                     now if submit else "", now, now),
                )
            elif row is None or not row["case_number"] and role == "analyst":
                raise ValueError("Your case study has not been assigned yet.")
            elif row["status"] not in ("assigned", "draft", "returned"):
                raise ValueError("This task is already submitted.")
            else:
                task_id = row["task_id"]
                conn.execute(
                    "UPDATE initial_tasks SET status=?,answers_json=?,submitted_at=?,updated_at=? WHERE task_id=?",
                    (status, json.dumps(answers, ensure_ascii=False), now if submit else row["submitted_at"], now, task_id),
                )
            if submit:
                record_activity(conn, person_id=req.ctx.person_id, action_label=f"Initial task: {TASKS[role]['title']}",
                                entity_type="initial_task", entity_id=task_id, link_url=BASE,
                                current_state="Submitted for review")
                reviewer_roles = ["research_sec"] if role == "analyst" else list(SENIOR_ROLES)
                reviewer_ids = [
                    pid for pid in get_active_role_person_ids(conn, year, reviewer_roles) if pid != req.ctx.person_id
                ]
                if reviewer_ids:
                    enqueue_mail_events(
                        conn, req.config,
                        event_type="initial_task_submitted",
                        event_key=f"initial_submit:{task_id}:{now}",
                        recipient_person_ids=reviewer_ids,
                        subject=f"Initial task submitted for review: {req.ctx.full_name} ({TASKS[role]['title']})",
                        next_action="Open Initial Tasks in the portal to review this submission.",
                        deep_link=f"{BASE}/view/{task_id}",
                        due_date=due_for(conn, role),
                    )
        return Response.redirect(BASE)

    @router.get(BASE + "/view/{task_id}")
    def view(req):
        row = req.conn.execute("SELECT t.*,p.full_name FROM initial_tasks t JOIN persons p ON p.person_id=t.person_id WHERE task_id=?",
                               (req.path_params["task_id"],)).fetchone()
        if not row or row["role_code"] not in SUBMITTING_ROLES:
            raise ValueError("Task not found.")
        role = row["role_code"]
        if row["person_id"] != req.ctx.person_id and role not in monitored_roles(req.ctx):
            raise PermissionError("Only the member and their reviewers can open this task.")
        body = [element("p", f"{row['full_name']} · {role_label(role)} · {STATUS_LABELS[row['status']]}")]
        if role == "analyst" and row["case_number"]:
            body.append(element("details", element("summary", f"Case {row['case_number']:02d}: {CASES_BY_NUMBER[row['case_number']]['title']}"),
                                case_view(row["case_number"])))
        body.append(answers_view(row, role))
        body += review_view(row, role)
        if row["status"] == "submitted" and can_review(req.ctx, role):
            fields = []
            if role == "analyst":
                fields += [field(f"{label} (out of {top})", key, kind="number", required=False) for key, label, top in RUBRIC]
            fields += field("Comment for the member", "comment", required=False)
            fields += field("Decision", "decision", choices=[("accepted", "Accept"), ("returned", "Return for changes")])
            body += [element("h2", "Review"), form(req, f"{BASE}/view/{row['task_id']}/review", fields, "Save Review")]
        return page(req, f"{TASKS[role]['title']}", body)

    @router.post(BASE + "/view/{task_id}/review")
    def review(req):
        conn, now = req.conn, utc_now_iso()
        row = conn.execute("SELECT * FROM initial_tasks WHERE task_id=?", (req.path_params["task_id"],)).fetchone()
        if not row or not can_review(req.ctx, row["role_code"]) or row["role_code"] not in SUBMITTING_ROLES:
            raise PermissionError("Only the reviewing secretary can review this task.")
        decision = req.form_one("decision")
        comment = req.form_one("comment").strip()
        if decision not in ("accepted", "returned"):
            raise ValueError("Choose Accept or Return for changes.")
        if decision == "returned" and not comment:
            raise ValueError("Add a comment saying what to change.")
        result = {"comment": comment}
        if row["role_code"] == "analyst":
            scores = {}
            for key, label, top in RUBRIC:
                raw = req.form_one(key).strip()
                if not raw and decision == "returned":
                    continue
                if not raw.isdigit() or int(raw) > top:
                    raise ValueError(f"{label}: enter whole marks from 0 to {top}.")
                scores[key] = int(raw)
            if scores and len(scores) == len(RUBRIC):
                total = sum(scores.values())
                result.update(scores=scores, total=total, band=score_band(total))
        with transaction(conn):
            if not conn.execute(
                """UPDATE initial_tasks SET status=?,review_json=?,reviewed_by_person_id=?,reviewed_at=?,updated_at=?
                WHERE task_id=? AND status='submitted'""",
                (decision, json.dumps(result, ensure_ascii=False), req.ctx.person_id, now, now, row["task_id"]),
            ).rowcount:
                raise ValueError("This task has already been reviewed.")
            record_activity(conn, person_id=row["person_id"], action_label=f"Initial task: {TASKS[row['role_code']]['title']}",
                            entity_type="initial_task", entity_id=row["task_id"], link_url=BASE,
                            current_state=STATUS_LABELS[decision], outcome=comment)
            record_audit(conn, actor_person_id=req.ctx.person_id, action="initial_task_reviewed", entity_type="initial_task",
                         entity_id=row["task_id"], changed_fields={"status": decision},
                         effective_owner_person_id=row["person_id"])
            details = []
            if result.get("total") is not None:
                details.append(f"Score: {result['total']} / 100 ({result.get('band', '')})".rstrip(" ()"))
            if comment:
                details.append(f"Reviewer's comment: {comment}")
            enqueue_mail_events(
                conn, req.config,
                event_type=f"initial_task_{decision}",
                event_key=f"initial_review:{row['task_id']}:{decision}:{now}",
                recipient_person_ids=[row["person_id"]],
                subject=f"Initial task {STATUS_LABELS[decision].lower()}: {TASKS[row['role_code']]['title']}",
                next_action=(
                    "Open your dashboard to view your feedback and next steps."
                    if decision == "accepted"
                    else "Open Initial Tasks in the portal, make the requested changes, and resubmit."
                ),
                deep_link=BASE,
                details_lines=details or None,
            )
        return Response.redirect(BASE)

    @router.post(BASE + "/cases")
    def assign_case(req):
        if not (req.ctx.is_senior or req.ctx.has_role("research_sec")):
            raise PermissionError("Only the Research and Insights Secretary assigns case studies.")
        conn, year, now = req.conn, req.config.academic_year, utc_now_iso()
        analyst = req.form_one("analyst")
        case = int(req.form_one("case") or 0)
        if case not in CASES_BY_NUMBER:
            raise ValueError("Choose a case from the workbook.")
        require_member_role(conn, year, analyst, "analyst")
        with transaction(conn):
            row = task_row(conn, year, analyst, "analyst")
            if row and row["status"] not in ("assigned", "draft", "returned"):
                raise ValueError("This analyst has already submitted a case study.")
            if row:
                task_id = row["task_id"]
                conn.execute("UPDATE initial_tasks SET case_number=?,assigned_by_person_id=?,updated_at=? WHERE task_id=?",
                             (case, req.ctx.person_id, now, task_id))
            else:
                task_id = uuid4().hex
                conn.execute(
                    """INSERT INTO initial_tasks(task_id,academic_year,person_id,role_code,case_number,status,
                    assigned_by_person_id,created_at,updated_at) VALUES (?,?,?,?,?,'assigned',?,?,?)""",
                    (task_id, year, analyst, "analyst", case, req.ctx.person_id, now, now),
                )
            title = CASES_BY_NUMBER[case]["title"]
            record_activity(conn, person_id=analyst, action_label=f"Case study assigned: {title}",
                            entity_type="initial_task", entity_id=task_id, link_url=BASE, current_state="Assigned")
            enqueue_mail_events(
                conn, req.config, event_type="initial_case_assigned", event_key=f"initial_case:{task_id}:{case}",
                recipient_person_ids=[analyst], subject=f"Case study assigned: {title}",
                next_action="Open Initial Tasks in the portal, read the case and submit your analysis.",
                deep_link=BASE, due_date=due_for(conn, "analyst"), details_lines=[f"Case {case:02d}: {title}"],
            )
        return Response.redirect(BASE)

    @router.post(BASE + "/tutor-test")
    def tutor_test(req):
        if not (req.ctx.is_senior or req.ctx.has_role("student_support_sec")):
            raise PermissionError("Only the Student Support Secretary records tutor test results.")
        conn, year, now = req.conn, req.config.academic_year, utc_now_iso()
        mentor, result = req.form_one("mentor"), req.form_one("result")
        if result not in ("passed", "retest"):
            raise ValueError("Choose Passed or Retest needed.")
        require_member_role(conn, year, mentor, "mentor")
        note = json.dumps({"note": req.form_one("note").strip()}, ensure_ascii=False)
        with transaction(conn):
            row = task_row(conn, year, mentor, "mentor")
            if row:
                task_id = row["task_id"]
                conn.execute(
                    "UPDATE initial_tasks SET status=?,review_json=?,reviewed_by_person_id=?,reviewed_at=?,updated_at=? WHERE task_id=?",
                    (result, note, req.ctx.person_id, now, now, task_id),
                )
            else:
                task_id = uuid4().hex
                conn.execute(
                    """INSERT INTO initial_tasks(task_id,academic_year,person_id,role_code,status,review_json,
                    reviewed_by_person_id,reviewed_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (task_id, year, mentor, "mentor", result, note, req.ctx.person_id, now, now, now),
                )
            record_activity(conn, person_id=mentor, action_label="Basic Tutor Test", entity_type="initial_task",
                            entity_id=task_id, link_url=BASE, current_state=STATUS_LABELS[result])
            note_text = req.form_one("note").strip()
            enqueue_mail_events(
                conn, req.config,
                event_type="tutor_test_result",
                event_key=f"tutor_test_manual:{task_id}:{result}:{now}",
                recipient_person_ids=[mentor],
                subject=f"Basic Tutor Test result: {STATUS_LABELS[result]}",
                next_action=(
                    "Open your dashboard to see your updated status."
                    if result == "passed"
                    else "Open Tutor Test in the portal to take the test again."
                ),
                deep_link="/council/tutor-test",
                details_lines=[f"Feedback: {note_text}"] if note_text else None,
            )
        return Response.redirect(BASE)

    @router.post(BASE + "/settings")
    def settings(req):
        key, value = req.form_one("key"), req.form_one("value").strip()
        if key == "due":
            if not req.ctx.is_senior:
                raise PermissionError("Only council admins set the due date.")
            for role in TRACKED_ROLES:
                raw = req.form_one(f"due_{role}").strip()
                stored = validate_date_iso(raw, "due date").isoformat() if raw else ""
                set_setting(req.conn, f"{DUE_KEY}.{role}", stored, req.ctx.person_id)
            if value:
                set_setting(req.conn, DUE_KEY, validate_date_iso(value, "due date").isoformat(), req.ctx.person_id)
            return Response.redirect(req.form_one("next") if req.form_one("next") == "/activity" else BASE)
        elif key == "tutor_test":
            if not (req.ctx.is_senior or req.ctx.has_role("student_support_sec")):
                raise PermissionError("Only the Student Support Secretary sets the tutor test details.")
            set_setting(req.conn, TEST_KEY, value[:300], req.ctx.person_id)
        else:
            raise ValueError("Unknown setting.")
        return Response.redirect(BASE)
