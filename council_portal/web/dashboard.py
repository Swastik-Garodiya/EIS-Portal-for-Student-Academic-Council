"""The member dashboard at /activity: initial task, rating, progress, badges and each post's regular work."""

import json
from datetime import date, timedelta

from council_portal.badges import badge_list
from council_portal.config import ROLE_DEFINITIONS
from council_portal.db import get_setting
from council_portal.domain import now_ist, week_monday
from council_portal.initial_tasks import TASKS, TRACKED_ROLES
from council_portal.services.access_service import can_manage_access, initial_first_on
from council_portal.services.auth_service import get_my_activity
from council_portal.web.handlers_initial_tasks import DUE_KEY, due_for
from council_portal.web.templates import component, role_label

IT = "/council/initial-tasks"
CELL_COLOURS = {"Student Support": "coral", "Academic Resources": "teal", "Research and Insights": "grape",
                "Representatives": "sun", "Core Team": "sky"}
POST_GROUPS = [("mentor", "Mentors", "coral"), ("curator", "Curators", "teal"), ("analyst", "Analysts", "grape"),
               ("class_rep", "Class Reps", "sun"), ("grade_rep", "Grade Reps", "orange")]
SECRETARY_POST = {"student_support_sec": "mentor", "resource_sec": "curator", "research_sec": "analyst"}
STEPS = {
    "mentor": ["Computer test", "Oral check", "Result"],
    "analyst": ["Case assigned", "Draft saved", "Submitted", "Scored"],
    "curator": ["Chapter allotted", "Resources drafted", "Submitted", "Approved"],
    "class_rep": ["Start", "Draft saved", "Submitted", "Reviewed"],
    "grade_rep": ["Start", "Draft saved", "Submitted", "Reviewed"],
}
DONE_STATES = {"submitted", "accepted", "passed"}


def due_view(value, today):
    if not value:
        return None, None
    day = date.fromisoformat(value)
    return f"{day:%d %b %Y}", (day - today).days


def count(conn, sql, params):
    return conn.execute("SELECT COUNT(*) AS n FROM (" + sql + ") counted", params).fetchone()["n"] or 0


def initial_row(conn, year, pid, role):
    """One member's initial task. The whole year is read in one query and shared across the request."""
    def load():
        rows = conn.execute("SELECT * FROM initial_tasks WHERE academic_year=?", (year,)).fetchall()
        return {(r["person_id"], r["role_code"]): r for r in rows}
    return conn.memo(("initial_tasks", year), load).get((pid, role))


def chapters(conn, year, pid):
    """A curator's chapters, earliest deadline first. Read for every curator at once and shared."""
    def load():
        by_curator = {}
        for r in conn.execute(
                """SELECT ct.curator_person_id,ct.chapter_task_id,ct.status,cc.chapter_title,ca.grade,ca.subject,ca.deadline
                FROM chapter_tasks ct JOIN curriculum_assignments ca ON ca.assignment_id=ct.assignment_id
                JOIN curriculum_chapters cc ON cc.chapter_id=ct.chapter_id
                WHERE ca.academic_year=? ORDER BY ca.deadline,ct.created_at""", (year,)).fetchall():
            by_curator.setdefault(r["curator_person_id"], []).append(r)
        return by_curator
    return conn.memo(("chapters", year), load).get(pid, [])


def initial_card(conn, year, ctx, role, today):
    row = initial_row(conn, year, ctx.person_id, role)
    status = row["status"] if row else None
    review = json.loads(row["review_json"] or "{}") if row else {}
    due, left = due_view(due_for(conn, role), today)
    card = dict(title=TASKS[role]["title"], summary=TASKS[role]["summary"], steps=STEPS[role], due=due,
                daysLeft=left, href=IT, color=CELL_COLOURS[ROLE_DEFINITIONS[role]["cell"]], note="")
    if role == "mentor":
        attempts = conn.execute(
            "SELECT status,decision FROM tutor_test_attempts WHERE academic_year=? AND person_id=?",
            (year, ctx.person_id)).fetchall()
        if status == "passed":
            at, label, kind, action = 3, "Passed", "done", "See my result"
        elif any(a["status"] == "submitted" and not a["decision"] for a in attempts):
            at, label, kind, action = 1, "Oral check next", "review", "See my result"
        elif any(a["status"] == "in_progress" for a in attempts):
            at, label, kind, action = 0, "Test in progress", "progress", "Continue the test"
        elif status == "retest":
            at, label, kind, action = 0, "Retest needed", "alert", "Take the test again"
        else:
            at, label, kind, action = 0, "Test pending", "todo", "Take the test"
        card["href"] = "/council/tutor-test"
        test = get_setting(conn, "initial_tasks.tutor_test")
        card["note"] = ("Feedback: " + review["note"]) if review.get("note") else ("Lab session: " + test if test else "")
    elif role == "curator":
        rows = chapters(conn, year, ctx.person_id)
        first = rows[0] if rows else None
        state = first["status"] if first else None
        at, label, kind = {None: (0, "Chapter not allotted yet", "todo"), "assigned": (1, "Chapter allotted", "progress"),
                           "in_progress": (2, "Drafting resources", "progress"),
                           "awaiting_review": (3, "Waiting for review", "review"),
                           "returned": (1, "Changes requested", "alert"), "complete": (4, "Approved", "done")}[state]
        action = "Open my chapter" if first else ""
        card["href"] = "/council/curriculum/tasks/" + first["chapter_task_id"] if first else None
        if first:
            card["note"] = f"Grade {first['grade']} {first['subject']} · {first['chapter_title']}"
    else:
        if role == "analyst" and not (row and row["case_number"]):
            at, label, kind, action = 0, "Waiting for your case", "todo", ""
            card["href"] = None
        else:
            at, label, kind = {None: (0, "Not started", "todo"), "assigned": (1, "Case assigned", "todo"),
                               "draft": (1 if role == "analyst" else 2, "Draft saved", "progress"),
                               "submitted": (3 if role == "analyst" else 3, "Submitted for review", "review"),
                               "returned": (1, "Returned for changes", "alert"),
                               "accepted": (4, "Accepted", "done")}[status]
            if role == "analyst" and status == "draft":
                at = 2
            action = {None: "Start my task", "assigned": "Start my case study", "draft": "Continue my task",
                      "returned": "Make the changes"}.get(status, "View my task")
        if role == "analyst" and review.get("total") is not None:
            card["note"] = f"Your score: {review['total']} / 100 · {review.get('band', '')}".rstrip(" ·")
        elif review.get("comment"):
            card["note"] = "Reviewer's comment: " + review["comment"]
    card.update(stepIndex=at, status=label, statusKind=kind, action=action)
    return card


def members(conn, year, roles):
    everyone = conn.memo(("active_members", year), lambda: conn.execute(
        """SELECT p.person_id,p.full_name,ra.role_code,ra.grade,ra.section FROM role_assignments ra
        JOIN persons p ON p.person_id=ra.person_id WHERE ra.academic_year=? AND ra.is_active=1 AND p.is_active=1""",
        (year,)).fetchall())
    return [m for m in everyone if m["role_code"] in roles]


def post_done(conn, year, pid, role):
    if role == "curator":
        return any(c["status"] in ("awaiting_review", "complete") for c in chapters(conn, year, pid))
    row = initial_row(conn, year, pid, role)
    return bool(row and row["status"] in DONE_STATES)


def council_card(conn, year, ctx, today):
    posts = [p for p in POST_GROUPS if ctx.is_senior or ctx.has_role("general_sec")
             or any(ctx.has_role(sec) and post == p[0] for sec, post in SECRETARY_POST.items())]
    if not posts:
        return None
    groups = []
    for role, name, colour in posts:
        people = members(conn, year, [role])
        done = sum(post_done(conn, year, m["person_id"], role) for m in people)
        groups.append(dict(post=name, key=role, done=done, total=len(people), color=colour,
                           dueIso=due_for(conn, role)))
    dues = sorted(g["dueIso"] for g in groups if g["dueIso"])
    due, left = due_view(dues[0] if dues else "", today)
    links = []
    if ctx.is_senior:
        waiting = conn.execute(
            """SELECT t.task_id,p.full_name FROM initial_tasks t JOIN persons p ON p.person_id=t.person_id
            WHERE t.academic_year=? AND t.status='submitted' AND t.role_code IN ('class_rep','grade_rep')
            ORDER BY t.submitted_at""", (year,)).fetchall()
        links += [[f"Review {w['full_name'].split()[0]}'s review", f"{IT}/view/{w['task_id']}"] for w in waiting[:3]]
    if ctx.is_senior or ctx.has_role("research_sec"):
        links.append(["Assign and score case studies", IT])
    if ctx.is_senior or ctx.has_role("student_support_sec"):
        links.append(["Tutor test results and oral checks", "/council/tutor-test"])
    links.append(["See every member's task", IT])
    if can_manage_access(ctx) and initial_first_on(conn):
        ready = count(conn, """SELECT DISTINCT t.person_id FROM initial_tasks t WHERE t.academic_year=? AND t.status IN ('passed','accepted')
            AND NOT EXISTS (SELECT 1 FROM member_unlocks u WHERE u.academic_year=t.academic_year AND u.person_id=t.person_id)""", (year,))
        links.insert(0, [f"Unlock dashboards ({ready} ready)" if ready else "Unlock dashboards", "/access?tab=access"])
    title = "Council progress" if len(posts) > 1 else f"Your {posts[0][1].lower()}' initial tasks"
    return dict(title=title, due=due, daysLeft=left, groups=groups, links=links,
                duePath=IT + "/settings" if ctx.is_senior else None)


def week_bounds(today):
    monday = week_monday(today)
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def mentor_stats(conn, year, mentor_id=None):
    where, params = ("AND m.assigned_mentor_id=?", (year, mentor_id)) if mentor_id else ("", (year,))
    row = conn.execute(
        f"""SELECT COUNT(f.rating) AS n, AVG(f.rating) AS avg FROM mentoring_feedback_tasks f
        JOIN mentoring_meetings m ON m.meeting_id=f.meeting_id JOIN mentoring_series s ON s.series_id=f.series_id
        WHERE s.academic_year=? AND f.status='submitted' AND f.rating IS NOT NULL {where}""", params).fetchone()
    return row["n"] or 0, row["avg"]


def stars_rating(label, n, avg, who):
    if not n:
        return dict(label=label, score=None, outOf=5, basis=f"No ratings yet. They come from {who}.")
    return dict(label=label, score=round(float(avg), 1), outOf=5,
                basis=f"From {n} class rep feedback{'s' if n != 1 else ''}")


def sessions(conn, year, mentor_id, start, end):
    return conn.execute(
        """SELECT m.meeting_id,m.meeting_date,m.slot,m.venue,m.status,s.subject,s.topic,s.grade,s.sections_json
        FROM mentoring_meetings m JOIN mentoring_series s ON s.series_id=m.series_id
        WHERE s.academic_year=? AND m.assigned_mentor_id=? AND m.meeting_date BETWEEN ? AND ?
        AND m.status<>'cancelled' ORDER BY m.meeting_date,m.slot""", (year, mentor_id, start, end)).fetchall()


def nice_day(value):
    return f"{date.fromisoformat(value):%a %d %b}"


def rep_points(conn, year, pid):
    requests = count(conn, "SELECT 1 FROM mentoring_requests WHERE academic_year=? AND originating_person_id=?", (year, pid))
    feedback = count(conn, "SELECT 1 FROM mentoring_feedback_tasks WHERE rep_person_id=? AND status='submitted'", (pid,))
    review = conn.execute("SELECT status FROM initial_tasks WHERE academic_year=? AND person_id=? AND role_code IN ('class_rep','grade_rep')",
                          (year, pid)).fetchone()
    bonus = {"submitted": 20, "accepted": 30}.get(review["status"] if review else "", 0)
    return requests * 5 + feedback * 10 + bonus


def early(conn, year, pid, role):
    """Initial task finished on or before its due date."""
    due = due_for(conn, role)
    if not due:
        return False
    if role == "curator":
        return any(c["status"] in ("awaiting_review", "complete") for c in chapters(conn, year, pid)) and \
            now_ist().date().isoformat() <= due
    row = initial_row(conn, year, pid, role)
    return bool(row and row["status"] in DONE_STATES and (row["submitted_at"] or row["reviewed_at"])[:10] <= due)


def member_view(conn, year, ctx, role, today):
    pid = ctx.person_id
    start, end = week_bounds(today)
    month = today.replace(day=1).isoformat()
    earned, rating, progress, work = set(), None, [], None
    if role == "mentor":
        done = count(conn, "SELECT 1 FROM mentoring_meetings WHERE assigned_mentor_id=? AND status='done'", (pid,))
        n, avg = mentor_stats(conn, year, pid)
        row = initial_row(conn, year, pid, "mentor")
        earned |= {k for k, ok in [("tutor_test", row and row["status"] == "passed"), ("first_session", done >= 1),
                                    ("five_sessions", done >= 5), ("five_star", n >= 3 and avg and avg >= 4.5),
                                    ("ten_feedback", n >= 10), ("fifteen_sessions", done >= 15)] if ok}
        rating = stars_rating("My session rating", n, avg, "class reps after each session")
        planned = sessions(conn, year, pid, month, (today.replace(day=28) + timedelta(days=4)).isoformat())
        progress = [dict(label="Sessions done this month", done=sum(s["status"] == "done" for s in planned),
                         total=len(planned), color="coral"),
                    dict(label="Total sessions done", done=done, total=max(15, done), color="sun")]
        week = sessions(conn, year, pid, start, end)
        work = dict(title="Your regular work", listTitle="Your sessions this week", actions=[
            dict(label="My timetable", hint="All your sessions this week", href="/calendar", color="coral", icon="calendar")],
            items=[dict(title=f"Grade {s['grade']}-{', '.join(json.loads(s['sections_json']))} · {s['subject']} · {s['topic']}",
                        meta=f"{nice_day(s['meeting_date'])} · {s['slot']} · {s['venue']}",
                        status="Done" if s["status"] == "done" else "Waiting to be marked done" if s["meeting_date"] < today.isoformat() else "Upcoming",
                        statusKind="done" if s["status"] == "done" else "progress" if s["meeting_date"] < today.isoformat() else "info",
                        icon="calendar", color="coral", href="/calendar") for s in week])
    elif role == "curator":
        rows = chapters(conn, year, pid)
        items = conn.execute(
            """SELECT ri.status, ri.internal_score FROM resource_items ri WHERE ri.curator_person_id=?""", (pid,)).fetchall()
        submitted = [i for i in items if i["status"] not in ("draft",)]
        approved = [i for i in items if i["status"] == "approved"]
        scores = [i["internal_score"] for i in items if i["internal_score"]]
        avg = sum(scores) / len(scores) if scores else None
        earned |= {k for k, ok in [("first_item", submitted), ("first_approved", approved), ("quality", avg and avg >= 8),
                                    ("chapter_done", any(c["status"] == "complete" for c in rows)),
                                    ("ten_items", len(submitted) >= 10), ("early_bird", early(conn, year, pid, "curator"))] if ok}
        rating = dict(label="My resource score", score=round(avg, 1) if avg else None, outOf=10,
                      basis=f"Average of {len(scores)} reviewed resources" if scores else "You get a score once a resource is reviewed")
        progress = [dict(label="Chapters complete", done=sum(c["status"] == "complete" for c in rows), total=len(rows), color="teal"),
                    dict(label="Resources approved", done=len(approved), total=len(items), color="grape")]
        work = dict(title="Your regular work", listTitle="Chapters assigned to you", actions=[],
                    items=[dict(title=f"Grade {c['grade']} {c['subject']} · {c['chapter_title']}",
                                meta=f"Due {c['deadline']}" if c["deadline"] else "", status=c["status"].replace("_", " ").capitalize(),
                                statusKind="done" if c["status"] == "complete" else "alert" if c["status"] == "returned" else "progress",
                                icon="book", color="teal", href="/council/curriculum/tasks/" + c["chapter_task_id"]) for c in rows])
    elif role == "analyst":
        row = initial_row(conn, year, pid, "analyst")
        review = json.loads(row["review_json"] or "{}") if row else {}
        visits = conn.execute(
            """SELECT visit_date,slot,grade,section,subject,status FROM observation_visits
            WHERE academic_year=? AND analyst_person_id=? AND status<>'cancelled' ORDER BY visit_date DESC""", (year, pid)).fetchall()
        noted = sum(v["status"] == "notes_complete" for v in visits)
        reports = count(conn, "SELECT 1 FROM observation_reports WHERE academic_year=? AND analyst_person_id=?", (year, pid))
        earned |= {k for k, ok in [("case_submitted", row and row["status"] in ("submitted", "accepted")),
                                    ("case_scored", (review.get("total") or 0) >= 75), ("first_visit", noted >= 1),
                                    ("five_visits", noted >= 5), ("first_report", reports >= 1),
                                    ("early_bird", early(conn, year, pid, "analyst"))] if ok}
        rating = dict(label="My case study score", score=review.get("total"), outOf=100,
                      basis=review.get("band") or "Scored by your secretary after you submit")
        answered = sum(1 for v in json.loads(row["answers_json"] or "{}").values() if v) if row else 0
        progress = [dict(label="Case study sections answered", done=answered, total=6, color="grape"),
                    dict(label="Visit notes complete", done=noted, total=len(visits), color="sky")]
        work = dict(title="Your regular work", listTitle="Your observation visits", actions=[
            dict(label="My visits", hint="Observation visits and reports", href="/council/analyst", color="grape", icon="search")],
            items=[dict(title=f"Grade {v['grade']}-{v['section']} · {v['subject']}", meta=f"{nice_day(v['visit_date'])} · {v['slot']}",
                        status={"notes_complete": "Notes done", "done_unfinished": "Notes due"}.get(v["status"], "Upcoming"),
                        statusKind={"notes_complete": "done", "done_unfinished": "alert"}.get(v["status"], "info"),
                        icon="search", color="grape", href="/council/analyst") for v in visits[:6]])
    else:  # class_rep, grade_rep
        reqs = conn.execute(
            """SELECT subject,chapter_topic,concern_kind,status,created_at FROM mentoring_requests
            WHERE academic_year=? AND originating_person_id=? ORDER BY created_at DESC""", (year, pid)).fetchall()
        concerns = sum(r["concern_kind"] == "other_academic" for r in reqs)
        feedback_done = count(conn, "SELECT 1 FROM mentoring_feedback_tasks WHERE rep_person_id=? AND status='submitted'", (pid,))
        feedback_due = count(conn, "SELECT 1 FROM mentoring_feedback_tasks WHERE rep_person_id=? AND status='pending'", (pid,))
        row = initial_row(conn, year, pid, role)
        status = row["status"] if row else None
        earned |= {k for k, ok in [("first_request", any(r["concern_kind"] == "mentoring" for r in reqs)),
                                    ("review_submitted", status in ("submitted", "accepted")), ("review_accepted", status == "accepted"),
                                    ("three_feedback", feedback_done >= 3), ("three_concerns", concerns >= 3),
                                    ("five_requests", len(reqs) >= 5), ("early_bird", early(conn, year, pid, role))] if ok}
        rating = dict(label="My contribution points", score=rep_points(conn, year, pid), outOf=None,
                      basis="5 for each request or concern, 10 for each feedback, 20 for your review (30 once accepted)")
        scheduled = sum(r["status"] in ("scheduled", "closed", "resolved") for r in reqs if r["concern_kind"] == "mentoring")
        progress = [dict(label="Session feedback given", done=feedback_done, total=feedback_done + feedback_due, color="sun"),
                    dict(label="Requests turned into sessions", done=scheduled,
                         total=sum(r["concern_kind"] == "mentoring" for r in reqs), color="coral")]
        who = "classmates" if role == "class_rep" else "students in your grade"
        actions = [dict(label="Request a mentor session", hint=f"For {who} who need help", href="/council/mentoring", color="coral", icon="chat"),
                   dict(label="Raise an academic concern", hint="Something the council should know", href="/council/mentoring", color="orange", icon="flag")]
        if role == "class_rep":
            actions.append(dict(label="Give session feedback", hint="Tell us how the session went", href="/council/mentoring",
                                color="sun", icon="star", count=feedback_due))
        work = dict(title="Your regular work", listTitle="Your requests", actions=actions,
                    items=[dict(title=f"{r['subject']} · {r['chapter_topic']}",
                                meta=("Mentor request" if r["concern_kind"] == "mentoring" else "Academic concern") + " · " + f"{date.fromisoformat(r['created_at'][:10]):%d %b}",
                                status=r["status"].capitalize() if r["status"] != "open" else "Submitted",
                                statusKind="done" if r["status"] in ("scheduled", "closed", "resolved") else "info",
                                icon="chat" if r["concern_kind"] == "mentoring" else "flag",
                                color="coral" if r["concern_kind"] == "mentoring" else "orange", href="/council/mentoring")
                           for r in reqs[:6]])
    return dict(rating=rating, progress=progress, work=work, badges=badge_list(role, earned))


def lead_view(conn, year, ctx, today):
    """Secretaries and admins: their cell's (or the council's) regular work."""
    start, end = week_bounds(today)
    open_requests = conn.execute(
        """SELECT r.grade,r.sections_json,r.subject,r.chapter_topic,r.planned_headcount,p.full_name FROM mentoring_requests r
        JOIN persons p ON p.person_id=r.originating_person_id WHERE r.academic_year=? AND r.concern_kind='mentoring'
        AND r.status IN ('open','claimed') ORDER BY r.created_at""", (year,)).fetchall()
    week_sessions = conn.execute(
        """SELECT m.status FROM mentoring_meetings m JOIN mentoring_series s ON s.series_id=m.series_id
        WHERE s.academic_year=? AND m.meeting_date BETWEEN ? AND ? AND m.status<>'cancelled'""", (year, start, end)).fetchall()
    chapter_rows = conn.execute(
        """SELECT ct.chapter_task_id,ct.status,cc.chapter_title,ca.grade,ca.subject,ca.deadline,p.full_name FROM chapter_tasks ct
        JOIN curriculum_assignments ca ON ca.assignment_id=ct.assignment_id JOIN curriculum_chapters cc ON cc.chapter_id=ct.chapter_id
        JOIN persons p ON p.person_id=ct.curator_person_id WHERE ca.academic_year=? ORDER BY ca.deadline""", (year,)).fetchall()
    visits = conn.execute(
        """SELECT v.visit_date,v.slot,v.grade,v.section,v.subject,v.status,p.full_name FROM observation_visits v
        JOIN persons p ON p.person_id=v.analyst_person_id WHERE v.academic_year=? AND v.visit_date BETWEEN ? AND ?
        AND v.status<>'cancelled' ORDER BY v.visit_date,v.slot""", (year, start, end)).fetchall()
    n, avg = mentor_stats(conn, year)
    done_week = sum(s["status"] == "done" for s in week_sessions)
    open_chapters = [c for c in chapter_rows if c["status"] != "complete"]
    if ctx.is_senior:
        people = count(conn, "SELECT DISTINCT person_id FROM role_assignments WHERE academic_year=? AND is_active=1", (year,))
        return dict(
            rating=stars_rating("Council session rating", n, avg, "class reps after each session"),
            progress=[dict(label="Sessions done this week", done=done_week, total=len(week_sessions), color="coral"),
                      dict(label="Chapters complete", done=len(chapter_rows) - len(open_chapters), total=len(chapter_rows), color="teal"),
                      dict(label="Visit notes complete this week", done=sum(v["status"] == "notes_complete" for v in visits),
                           total=len(visits), color="grape")],
            work=dict(title="Council at a glance", listTitle="", items=[], actions=[
                dict(label="Student Support", hint=f"{len(open_requests)} requests waiting to be scheduled", href="/council/mentoring",
                     color="coral", icon="chat", count=len(open_requests)),
                dict(label="Academic Resources", hint=f"{len(open_chapters)} chapters in progress", href="/council/curriculum", color="teal", icon="book"),
                dict(label="Research and Insights", hint=f"{len(visits)} observation visits this week", href="/council/analyst", color="grape", icon="search"),
                dict(label="Council Members", hint=f"{people} members", href="/members", color="sky", icon="users")]))
    if ctx.has_role("student_support_sec"):
        return dict(
            rating=stars_rating("Your cell's session rating", n, avg, "class reps after each session"),
            progress=[dict(label="Sessions done this week", done=done_week, total=len(week_sessions), color="coral")],
            work=dict(title="Your regular work", listTitle="Requests waiting for a session", actions=[
                dict(label="Schedule a session", hint="Pick a mentor, period and room", href="/council/mentoring", color="coral",
                     icon="calendar", count=len(open_requests)),
                dict(label="Session feedback", hint="Read what class reps said", href="/council/mentoring", color="sun", icon="star"),
                dict(label="Weekly timetable", hint="See every session", href="/calendar", color="sky", icon="clock")],
                items=[dict(title=f"Grade {r['grade']} · {r['subject']} · {r['chapter_topic']}",
                            meta=f"From {r['full_name']} · {r['planned_headcount']} students", status="Waiting", statusKind="alert",
                            icon="chat", color="coral", href="/council/mentoring") for r in open_requests[:6]]))
    if ctx.has_role("resource_sec"):
        return dict(
            progress=[dict(label="Chapters complete", done=len(chapter_rows) - len(open_chapters), total=len(chapter_rows), color="teal")],
            work=dict(title="Your regular work", listTitle="Chapters in progress", actions=[
                dict(label="Assign a curator", hint="Choose grade, chapter and deadline", href="/council/curriculum", color="teal", icon="book"),
                dict(label="Import curriculum", hint="Upload the syllabus sheet", href="/council/curriculum", color="sky", icon="upload"),
                dict(label="Review submissions", hint="Approve or send back", href="/council/curriculum", color="grape", icon="check")],
                items=[dict(title=f"Grade {c['grade']} {c['subject']} · {c['chapter_title']}",
                            meta=f"{c['full_name']}" + (f" · due {c['deadline']}" if c["deadline"] else ""),
                            status=c["status"].replace("_", " ").capitalize(), statusKind="progress", icon="book", color="teal",
                            href="/council/curriculum/tasks/" + c["chapter_task_id"]) for c in open_chapters[:6]]))
    return dict(
        progress=[dict(label="Visit notes complete this week", done=sum(v["status"] == "notes_complete" for v in visits),
                       total=len(visits), color="grape")],
        work=dict(title="Your regular work", listTitle="Visits this week", actions=[
            dict(label="Plan an observation", hint="Pick analyst, class and period", href="/council/analyst", color="grape", icon="search"),
            dict(label="Weekly timetable", hint="See every visit", href="/calendar", color="sky", icon="clock")],
            items=[dict(title=f"Grade {v['grade']}-{v['section']} · {v['subject']}",
                        meta=f"{nice_day(v['visit_date'])} · {v['slot']} · {v['full_name']}",
                        status={"notes_complete": "Notes done", "done_unfinished": "Notes due"}.get(v["status"], "Upcoming"),
                        statusKind={"notes_complete": "done", "done_unfinished": "alert"}.get(v["status"], "info"),
                        icon="search", color="grape", href="/council/analyst") for v in visits]))


def hello_line(view, card):
    if card and card["status"] in ("Returned for changes", "Changes requested", "Retest needed"):
        return "Your initial task needs another go. You can do it!"
    if card and card["stepIndex"] == 0:
        return "Let's get your initial task started!"
    count_ = sum(1 for i in (view.get("work") or {}).get("items", []) if i["statusKind"] in ("alert", "info"))
    if count_:
        return f"You have {count_} thing{'s' if count_ != 1 else ''} on your list. Keep it up!"
    return "You're all caught up. Great work!"


def dashboard(req):
    conn, year, ctx = req.conn, req.config.academic_year, req.ctx
    today = now_ist().date()
    role = ctx.active_role_code if ctx.active_role_code in TRACKED_ROLES else next(
        (r for r in TRACKED_ROLES if ctx.has_role(r)), None)
    lead = ctx.is_senior or ctx.has_role(*SECRETARY_POST)
    initial = initial_card(conn, year, ctx, role, today) if role and not lead else None
    view = lead_view(conn, year, ctx, today) if lead else member_view(conn, year, ctx, role, today) if role else {}
    locked = None
    if ctx.locked:
        verified = initial and initial["statusKind"] == "done"
        submitted = initial and initial["statusKind"] in ("done", "review")
        locked = dict(
            badges=len(view.get("badges") or []),
            step=2 if verified else 1 if submitted else 0,
            text=("Your task is checked. A General Secretary will unlock your full dashboard soon."
                  if verified else "Your task is with your secretary for checking." if submitted
                  else "Finish your initial task first. Once it is checked, your full dashboard opens up."))
        view = {}
    cell = ROLE_DEFINITIONS.get(ctx.active_role_code, {}).get("cell", "Core Team")
    hello = dict(first=ctx.full_name.split()[0], initials="".join(w[0] for w in ctx.full_name.split()[:2]).upper(),
                 role=role_label(ctx.active_role_code), cell=cell, color=CELL_COLOURS.get(cell, "sky"),
                 line="Your initial task comes first. Let's do it!" if locked and locked["step"] == 0 else hello_line(view, initial))
    activity = [[r["created_at"][:10], r["action_label"], r["current_state"]] for r in get_my_activity(conn, ctx.person_id, 8)]
    return component("dashboard", dict(hello=hello, initial=initial, council=council_card(conn, year, ctx, today), locked=locked,
                                       activity=activity, token=ctx.csrf_token, **view))
