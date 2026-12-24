"""Basic Tutor Test pages: pick a subject, take the timed test, see the result; the Student
Support Secretary holds the oral check, records the final result and manages the question bank."""

import json
from urllib.parse import quote
from uuid import uuid4

from council_portal.db import transaction, utc_now_iso
from council_portal.services.auth_service import record_activity, record_audit
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.tutor_test import (
    DECISIONS, GRACE_SECONDS, MINUTES, ORAL_CRITERIA, PASS_PERCENT, QUESTION_COUNT, SUBJECT_STYLE,
    band, build_paper, clean_answers, custom_questions, deadline_for, grade_window, iso, member_grade,
    parse_utc, percent, question_pool, score_paper, utc_now,
)
from council_portal.tutor_test_bank import SUBJECTS, starter_questions
from council_portal.web.handlers_initial_tasks import class_label, council_members
from council_portal.web.handlers_ops import page
from council_portal.web.router import Response
from council_portal.web.templates import component, element, field, form, panels, table

BASE = "/council/tutor-test"
MAX_TEXT = 300


def can_assess(ctx):
    return ctx.is_senior or ctx.has_role("student_support_sec")


def load_attempt(conn, attempt_id):
    row = conn.execute(
        "SELECT a.*,p.full_name FROM tutor_test_attempts a JOIN persons p ON p.person_id=a.person_id WHERE attempt_id=?",
        (attempt_id,),
    ).fetchone()
    if not row:
        raise ValueError("Test not found.")
    return row


def finish(conn, row, answers, *, auto=False, now=None):
    """Score and close an attempt. Returns False if it was already closed."""
    paper = json.loads(row["paper_json"])
    result = score_paper(paper, answers)
    stamp = iso(now or utc_now())
    if auto:
        stamp = row["deadline_at"]
    done = conn.execute(
        """UPDATE tutor_test_attempts SET status='submitted',answers_json=?,result_json=?,score=?,total=?,
        submitted_at=?,auto_submitted=?,updated_at=? WHERE attempt_id=? AND status='in_progress'""",
        (json.dumps(answers), json.dumps(result), result["score"], result["total"], stamp, int(auto),
         utc_now_iso(), row["attempt_id"]),
    ).rowcount
    if done:
        pct = percent(result["score"], result["total"])
        record_activity(conn, person_id=row["person_id"], action_label=f"Tutor Test: {row['subject']}",
                        entity_type="tutor_test", entity_id=row["attempt_id"], link_url=f"{BASE}/{row['attempt_id']}",
                        current_state=f"Scored {result['score']}/{result['total']} ({pct}%) · oral check next")
    return bool(done)


def close_expired(conn, year, person_id=None):
    """Close tests whose time ran out, scoring the answers saved so far."""
    sql = "SELECT * FROM tutor_test_attempts WHERE academic_year=? AND status='in_progress'"
    params = [year]
    if person_id:
        sql += " AND person_id=?"
        params.append(person_id)
    now = utc_now()
    for row in conn.execute(sql, params).fetchall():
        if (now - parse_utc(row["deadline_at"])).total_seconds() > GRACE_SECONDS:
            with transaction(conn):
                finish(conn, row, json.loads(row["answers_json"] or "{}"), auto=True)


def attempts_for(conn, year, person_id):
    def load():
        by_person = {}
        for r in conn.execute("SELECT * FROM tutor_test_attempts WHERE academic_year=? ORDER BY created_at",
                              (year,)).fetchall():
            by_person.setdefault(r["person_id"], []).append(r)
        return by_person
    rows = conn.memo(("tutor_attempts", year), load).get(person_id, [])
    latest = {}
    for row in rows:
        latest[row["subject"]] = row
    return latest


def status_of(row):
    """(label, chip kind) for one attempt."""
    if row is None:
        return "Not taken yet", "todo"
    if row["status"] == "in_progress":
        return "In progress", "progress"
    if row["decision"]:
        return DECISIONS[row["decision"]], "done" if row["decision"] == "passed" else "alert"
    return "Oral check pending", "review"


def subject_cards(req, grade):
    conn, year = req.conn, req.config.academic_year
    latest = attempts_for(conn, year, req.ctx.person_id)
    window = grade_window(grade)
    cards = []
    for subject in SUBJECTS:
        color, icon = SUBJECT_STYLE[subject]
        row = latest.get(subject)
        label, kind = status_of(row)
        card = dict(subject=subject, color=color, icon=icon, status=label, statusKind=kind,
                    available=len(question_pool(conn, subject, window)))
        if row is not None and row["status"] == "submitted":
            card.update(score=row["score"], total=row["total"], pct=percent(row["score"], row["total"]))
        if row is None or row["decision"] == "retest":
            card["action"] = "start" if row is None else "retake"
        elif row["status"] == "in_progress":
            card.update(action="resume", href=f"{BASE}/{row['attempt_id']}")
        else:
            card.update(action="view", href=f"{BASE}/{row['attempt_id']}")
        cards.append(card)
    return cards


def results_table(req):
    conn, year = req.conn, req.config.academic_year
    rows = conn.execute(
        """SELECT a.*,p.full_name FROM tutor_test_attempts a JOIN persons p ON p.person_id=a.person_id
        WHERE a.academic_year=? ORDER BY a.created_at DESC""",
        (year,),
    ).fetchall()
    if not rows:
        return element("p", "No one has taken the test yet.")
    out = []
    for r in rows:
        label, kind = status_of(r)
        score = f"{r['score']}/{r['total']} ({percent(r['score'], r['total'])}%)" if r["status"] == "submitted" else "—"
        action = "Record oral check" if r["status"] == "submitted" and not r["decision"] else "Open"
        out.append([r["full_name"], f"Grade {r['grade']}", r["subject"], score,
                    element("span", label, className="chip chip-" + kind), r["started_at"][:10],
                    element("a", action, href=f"{BASE}/{r['attempt_id']}")])
    return table(["Student", "Grade", "Subject", "Computer test", "Status", "Date", ""], out)


def mentors_table(req):
    """Every active mentor and how far they are with the test."""
    conn, year = req.conn, req.config.academic_year
    out = []
    for m in council_members(conn, year, ["mentor"]):
        latest = attempts_for(conn, year, m["person_id"])
        done = [f"{s}: {status_of(r)[0]}" for s, r in latest.items()]
        out.append([m["full_name"], class_label(m), "; ".join(done) or "Not taken yet"])
    if not out:
        return element("p", "No active Student Mentors.")
    return table(["Mentor", "Class", "Subjects"], out)


def bank_panel(req):
    conn = req.conn
    custom = custom_questions(conn)
    counts = {}
    for q in starter_questions() + custom:
        counts[(q["subject"], q["grade"])] = counts.get((q["subject"], q["grade"]), 0) + 1
    grades = sorted({g for _, g in counts})
    summary = table(["Subject", *(f"Gr {g}" for g in grades)],
                    ([s, *(counts.get((s, g), 0) for g in grades)] for s in SUBJECTS))
    add = form(
        req, BASE + "/questions",
        field("Subject", "subject", choices=list(SUBJECTS))
        + field("Grade the concept is taught in", "grade", choices=[(g, f"Grade {g}") for g in range(3, 12)])
        + field("Topic (for example: Fractions)", "topic")
        + field("Question", "prompt")
        + field("Correct answer", "option0")
        + field("Wrong answer 1", "option1")
        + field("Wrong answer 2", "option2")
        + field("Wrong answer 3", "option3"),
        "Add Question",
    )
    listing = table(
        ["Subject", "Grade", "Topic", "Question", "Answer", ""],
        ([q["subject"], q["grade"], q["topic"], q["prompt"], q["options"][q["answer"]],
          form(req, f"{BASE}/questions/{q['question_id']}/remove", [], "Remove", submitClass="secondary")]
         for q in custom),
    ) if custom else element("p", "No questions added yet.")
    return [
        element("p", f"The starter bank has basic NCERT questions for Grades 3 to 10. A student in Grade G gets "
                     f"{QUESTION_COUNT} questions from Grades G-4 to G-1, spread evenly, with options shuffled."),
        summary,
        element("h3", "Add a question"),
        add,
        element("h3", "Questions added by the council"),
        listing,
    ]


def result_body(req, row):
    result = json.loads(row["result_json"] or "{}")
    pct = percent(row["score"], row["total"])
    label, kind = band(pct)
    oral = json.loads(row["oral_json"] or "{}")
    props = dict(subject=row["subject"], name=row["full_name"], grade=row["grade"], score=row["score"],
                 total=row["total"], pct=pct, band=label, bandKind=kind, passPercent=PASS_PERCENT,
                 byGrade=result.get("by_grade", []), revise=result.get("revise", []),
                 auto=bool(row["auto_submitted"]), decision=DECISIONS.get(row["decision"]),
                 decisionKind="done" if row["decision"] == "passed" else "alert",
                 oral=[[text, oral.get(key)] for key, text in ORAL_CRITERIA if oral.get(key)],
                 note=oral.get("note", ""), own=row["person_id"] == req.ctx.person_id, back=BASE)
    body = component("tutorResult", props)
    if can_assess(req.ctx) and row["person_id"] != req.ctx.person_id:
        paper = json.loads(row["paper_json"])
        answers = json.loads(row["answers_json"] or "{}")
        review = []
        for i, q in enumerate(paper, start=1):
            chosen = answers.get(q["id"])
            ok = chosen == q["answer"]
            review.append([i, f"Gr {q['grade']} · {q['topic']}", q["prompt"],
                           q["options"][chosen] if chosen is not None else "(no answer)",
                           q["options"][q["answer"]],
                           element("span", "✓" if ok else "✗", className="chip chip-" + ("done" if ok else "alert"))])
        body += element("section", element("h2", "Answers"),
                        element("p", "Use the topics they missed for the oral check."),
                        table(["#", "Topic", "Question", "Their answer", "Correct", ""], review), className="card")
        if not row["decision"] or req.query_one("edit"):
            fields = []
            for key, text in ORAL_CRITERIA:
                fields += field(text, key, choices=[("", "Choose 1 to 5"), *((str(n), f"{n} / 5") for n in range(5, 0, -1))],
                                value=str(oral.get(key, "")))
            fields.append(element("label", "Note (what they explained well, what to revise)",
                                  element("textarea", name="note", rows=3, maxLength=MAX_TEXT, defaultValue=oral.get("note", ""))))
            fields += field("Final result", "decision", choices=[("", "Choose the result"), ("passed", "Passed: ready to tutor this subject"),
                                                                 ("retest", "Retest needed: may take the test again")],
                            value=row["decision"] or "")
            body += element(
                "section", element("h2", "Oral check"),
                element("p", "Ask 2 or 3 follow-up questions in person on the topics above. The student explains each "
                             "concept as if teaching a junior. Rate them, then record the final result."),
                form(req, f"{BASE}/{row['attempt_id']}/oral", fields, "Save Oral Check"), className="card")
        else:
            body += element("p", element("a", "Change the oral check", href=f"{BASE}/{row['attempt_id']}?edit=1"))
    return body


PREVIEW_GRADES = range(6, 13)


def preview_card(ctx):
    """Admins see the test exactly as a student of any grade would, without anything being recorded."""
    grade = member_grade(ctx)
    fields = (field("Subject", "subject", choices=list(SUBJECTS))
              + field("As a student in", "grade", choices=[(g, f"Grade {g}") for g in PREVIEW_GRADES],
                      value=grade if grade in PREVIEW_GRADES else 9))
    return element(
        "section",
        element("h2", "Preview the test"),
        element("p", "See the test exactly as a student would: a fresh set of questions for that grade, with the timer. "
                     "Nothing is saved, and the answers are shown when you finish."),
        component("form", dict(path=BASE + "/preview", method="get", fields=fields, submit="Preview Test",
                               token=None, className="preview-form")),
        className="card",
    )


def register_tutor_test_routes(router):
    @router.get(BASE)
    def home(req):
        ctx, conn, year = req.ctx, req.conn, req.config.academic_year
        close_expired(conn, year, None if can_assess(ctx) else ctx.person_id)
        grade = member_grade(ctx)
        body = []
        if grade is None and not can_assess(ctx):
            body.append(element("section", element("p", "The tutor test is for students. Your account has no grade."),
                                className="card"))
        elif grade is None:
            pass
        else:
            body += component("tutorHome", dict(
                grade=grade, grades=grade_window(grade), minutes=MINUTES, questions=QUESTION_COUNT,
                subjects=subject_cards(req, grade), startPath=BASE + "/start", token=ctx.csrf_token,
            ))
        if can_assess(ctx):
            body.append(preview_card(ctx))
            body.append(element("h2", "Student Support"))
            body.append(panels([
                ("Results and oral checks", [results_table(req)]),
                ("Mentors", [mentors_table(req)]),
                ("Question bank", bank_panel(req)),
            ], "Results and oral checks"))
        return page(req, "Tutor Test", body)

    @router.get(BASE + "/preview")
    def preview(req):
        if not can_assess(req.ctx):
            raise PermissionError("Only admins and the Student Support Secretary can preview the test.")
        subject, grade = req.query_one("subject"), req.query_one("grade")
        if subject not in SUBJECTS:
            raise ValueError("Choose a subject.")
        if not grade.isdigit() or int(grade) not in PREVIEW_GRADES:
            raise ValueError("Choose a grade from 6 to 12.")
        grade = int(grade)
        paper = build_paper(question_pool(req.conn, subject, grade_window(grade)))
        if not paper:
            raise ValueError(f"There are no {subject} questions for Grade {grade} yet.")
        return page(req, "Tutor Test", component("tutorTest", dict(
            subject=subject, grade=grade, attemptId="preview", preview=True,
            questions=[dict(id=q["id"], grade=q["grade"], topic=q["topic"], prompt=q["prompt"], options=q["options"],
                            answer=q["answer"]) for q in paper],
            answers={}, secondsLeft=MINUTES * 60, back=BASE,
            again=f"{BASE}/preview?subject={quote(subject)}&grade={grade}",
        )))

    @router.post(BASE + "/start")
    def start(req):
        ctx, conn, year = req.ctx, req.conn, req.config.academic_year
        grade = member_grade(ctx)
        subject = req.form_one("subject")
        if grade is None:
            raise PermissionError("The tutor test is for students with a grade.")
        if subject not in SUBJECTS:
            raise ValueError("Choose a subject.")
        close_expired(conn, year, ctx.person_id)
        with transaction(conn):
            row = attempts_for(conn, year, ctx.person_id).get(subject)
            if row is not None and row["status"] == "in_progress":
                return Response.redirect(f"{BASE}/{row['attempt_id']}")
            if row is not None and row["decision"] != "retest":
                raise ValueError(f"You have already taken the {subject} test. The Student Support Secretary "
                                 "can allow a retest after the oral check.")
            paper = build_paper(question_pool(conn, subject, grade_window(grade)))
            if not paper:
                raise ValueError(f"There are no {subject} questions for your grade yet.")
            started, attempt_id, now = utc_now(), uuid4().hex, utc_now_iso()
            conn.execute(
                """INSERT INTO tutor_test_attempts(attempt_id,academic_year,person_id,subject,grade,paper_json,
                started_at,deadline_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (attempt_id, year, ctx.person_id, subject, grade, json.dumps(paper, ensure_ascii=False),
                 iso(started), iso(deadline_for(started)), now, now),
            )
        return Response.redirect(f"{BASE}/{attempt_id}")

    @router.get(BASE + "/{attempt_id}")
    def view(req):
        ctx, conn = req.ctx, req.conn
        row = load_attempt(conn, req.path_params["attempt_id"])
        own = row["person_id"] == ctx.person_id
        if not own and not can_assess(ctx):
            raise PermissionError("Only the student and the Student Support Secretary can open this test.")
        close_expired(conn, req.config.academic_year, row["person_id"])
        row = load_attempt(conn, row["attempt_id"])
        if row["status"] == "in_progress":
            if not own:
                return page(req, "Tutor Test",
                            [element("section", element("p", f"{row['full_name']} is taking this test now."), className="card")])
            paper = json.loads(row["paper_json"])
            left = (parse_utc(row["deadline_at"]) - utc_now()).total_seconds()
            return page(req, "Tutor Test", component("tutorTest", dict(
                subject=row["subject"], grade=row["grade"], attemptId=row["attempt_id"],
                questions=[dict(id=q["id"], grade=q["grade"], topic=q["topic"], prompt=q["prompt"], options=q["options"])
                           for q in paper],
                answers=json.loads(row["answers_json"] or "{}"), secondsLeft=max(0, int(left)),
                savePath=f"{BASE}/{row['attempt_id']}/save", submitPath=f"{BASE}/{row['attempt_id']}/submit",
                token=ctx.csrf_token,
            )))
        return page(req, "Tutor Test", result_body(req, row))

    def own_open_attempt(req):
        row = load_attempt(req.conn, req.path_params["attempt_id"])
        if row["person_id"] != req.ctx.person_id:
            raise PermissionError("This is another student's test.")
        return row

    def in_time(row):
        return (utc_now() - parse_utc(row["deadline_at"])).total_seconds() <= GRACE_SECONDS

    @router.post(BASE + "/{attempt_id}/save")
    def save(req):
        row = own_open_attempt(req)
        if row["status"] != "in_progress":
            return Response.json({"ok": False, "closed": True})
        if not in_time(row):
            close_expired(req.conn, req.config.academic_year, row["person_id"])
            return Response.json({"ok": False, "closed": True})
        answers = clean_answers(json.loads(row["paper_json"]), req.json_body().get("answers"))
        req.conn.execute(
            "UPDATE tutor_test_attempts SET answers_json=?,updated_at=? WHERE attempt_id=? AND status='in_progress'",
            (json.dumps(answers), utc_now_iso(), row["attempt_id"]),
        )
        return Response.json({"ok": True, "saved": len(answers)})

    @router.post(BASE + "/{attempt_id}/submit")
    def submit(req):
        conn = req.conn
        row = own_open_attempt(req)
        if row["status"] == "in_progress":
            paper = json.loads(row["paper_json"])
            if in_time(row):
                raw = {q["id"]: req.form_one("q_" + q["id"]) for q in paper if req.form_one("q_" + q["id"]) != ""}
                answers = {**json.loads(row["answers_json"] or "{}"), **clean_answers(paper, raw)}
                with transaction(conn):
                    if finish(conn, row, answers):
                        sec_ids = [
                            pid
                            for pid in get_active_role_person_ids(
                                conn, req.config.academic_year, ["student_support_sec"]
                            )
                            if pid != row["person_id"]
                        ]
                        if sec_ids:
                            enqueue_mail_events(
                                conn, req.config,
                                event_type="tutor_test_oral_pending",
                                event_key=f"tutor_oral_pending:{row['attempt_id']}",
                                recipient_person_ids=sec_ids,
                                subject=f"Tutor Test ready for oral check: {row['full_name']} ({row['subject']})",
                                next_action="Open Tutor Test in the portal to record the oral check and final result.",
                                deep_link=f"{BASE}/{row['attempt_id']}",
                            )
            else:
                close_expired(conn, req.config.academic_year, row["person_id"])
        return Response.redirect(f"{BASE}/{row['attempt_id']}")

    @router.post(BASE + "/{attempt_id}/oral")
    def oral(req):
        ctx, conn, year = req.ctx, req.conn, req.config.academic_year
        if not can_assess(ctx):
            raise PermissionError("Only the Student Support Secretary records the oral check.")
        row = load_attempt(conn, req.path_params["attempt_id"])
        if row["person_id"] == ctx.person_id:
            raise PermissionError("Someone else must record the oral check for your own test.")
        if row["status"] != "submitted":
            raise ValueError("The student has not finished the computer test yet.")
        decision = req.form_one("decision")
        if decision not in DECISIONS:
            raise ValueError("Choose Passed or Retest needed.")
        oral_data = {}
        for key, text in ORAL_CRITERIA:
            value = req.form_one(key)
            if value not in {"1", "2", "3", "4", "5"}:
                raise ValueError(f"Rate '{text}' from 1 to 5.")
            oral_data[key] = int(value)
        oral_data["note"] = req.form_one("note").strip()[:MAX_TEXT]
        average = round(sum(oral_data[k] for k, _ in ORAL_CRITERIA) / len(ORAL_CRITERIA), 1)
        oral_data["average"] = average
        now = utc_now_iso()
        summary = (f"{row['subject']}: computer test {row['score']}/{row['total']}, oral {average}/5"
                   + (f". {oral_data['note']}" if oral_data["note"] else ""))
        with transaction(conn):
            conn.execute(
                """UPDATE tutor_test_attempts SET decision=?,oral_json=?,assessed_by_person_id=?,assessed_at=?,updated_at=?
                WHERE attempt_id=?""",
                (decision, json.dumps(oral_data, ensure_ascii=False), ctx.person_id, now, now, row["attempt_id"]),
            )
            record_activity(conn, person_id=row["person_id"], action_label=f"Tutor Test: {row['subject']}",
                            entity_type="tutor_test", entity_id=row["attempt_id"],
                            link_url=f"{BASE}/{row['attempt_id']}", current_state=DECISIONS[decision], outcome=summary)
            record_audit(conn, actor_person_id=ctx.person_id, action="tutor_test_assessed", entity_type="tutor_test",
                         entity_id=row["attempt_id"], changed_fields={"decision": decision},
                         effective_owner_person_id=row["person_id"])
            if any(m["person_id"] == row["person_id"] for m in council_members(conn, year, ["mentor"])):
                record_mentor_result(conn, year, row["person_id"], decision, summary, ctx.person_id, now)
            enqueue_mail_events(
                conn, req.config,
                event_type="tutor_test_assessed",
                event_key=f"tutor_assessed:{row['attempt_id']}:{decision}:{now}",
                recipient_person_ids=[row["person_id"]],
                subject=f"Tutor Test result ({row['subject']}): {DECISIONS[decision]}",
                next_action=(
                    "Open your dashboard to see your updated status."
                    if decision == "passed"
                    else "Open Tutor Test in the portal to review your feedback and retake the test."
                ),
                deep_link=f"{BASE}/{row['attempt_id']}",
                details_lines=[summary],
            )
        return Response.redirect(f"{BASE}/{row['attempt_id']}")

    @router.post(BASE + "/questions")
    def add_question(req):
        ctx, conn = req.ctx, req.conn
        if not can_assess(ctx):
            raise PermissionError("Only the Student Support Secretary manages the question bank.")
        subject, topic, prompt = req.form_one("subject"), req.form_one("topic").strip(), req.form_one("prompt").strip()
        options = [req.form_one(f"option{i}").strip()[:MAX_TEXT] for i in range(4)]
        grade = req.form_one("grade")
        if subject not in SUBJECTS:
            raise ValueError("Choose a subject.")
        if not grade.isdigit() or not 3 <= int(grade) <= 11:
            raise ValueError("Choose a grade from 3 to 11.")
        if not topic or not prompt or not all(options):
            raise ValueError("Fill in the topic, the question and all four answers.")
        if len({o.lower() for o in options}) < 4:
            raise ValueError("The four answers must all be different.")
        conn.execute(
            """INSERT INTO tutor_test_questions(question_id,subject,grade,topic,prompt,options_json,answer_index,
            created_by_person_id,created_at) VALUES (?,?,?,?,?,?,0,?,?)""",
            ("c-" + uuid4().hex, subject, int(grade), topic[:80], prompt[:MAX_TEXT * 2],
             json.dumps(options, ensure_ascii=False), ctx.person_id, utc_now_iso()),
        )
        return Response.redirect(BASE)

    @router.post(BASE + "/questions/{question_id}/remove")
    def remove_question(req):
        if not can_assess(req.ctx):
            raise PermissionError("Only the Student Support Secretary manages the question bank.")
        req.conn.execute("UPDATE tutor_test_questions SET is_active=0 WHERE question_id=?", (req.path_params["question_id"],))
        return Response.redirect(BASE)


def record_mentor_result(conn, year, person_id, decision, note, actor, now):
    """Passing (or not) the tutor test is the mentor's initial task from the induction."""
    review = json.dumps({"note": note}, ensure_ascii=False)
    row = conn.execute(
        "SELECT task_id,status FROM initial_tasks WHERE academic_year=? AND person_id=? AND role_code='mentor'",
        (year, person_id),
    ).fetchone()
    if row and row["status"] == "passed" and decision == "retest":
        return  # passing one subject is enough; a retest in another subject does not undo it
    if row:
        conn.execute(
            "UPDATE initial_tasks SET status=?,review_json=?,reviewed_by_person_id=?,reviewed_at=?,updated_at=? WHERE task_id=?",
            (decision, review, actor, now, now, row["task_id"]),
        )
    else:
        conn.execute(
            """INSERT INTO initial_tasks(task_id,academic_year,person_id,role_code,status,review_json,
            reviewed_by_person_id,reviewed_at,created_at,updated_at) VALUES (?,?,?,'mentor',?,?,?,?,?,?)""",
            (uuid4().hex, year, person_id, decision, review, actor, now, now, now),
        )

