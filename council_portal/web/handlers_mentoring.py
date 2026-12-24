import json
from uuid import uuid4
from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, DEFAULT_VENUES, TIMETABLE_SLOTS
from council_portal.db import transaction, utc_now_iso
from council_portal.domain import now_ist, normalize_attendee_names
from council_portal.question_configs import MENTORING_FEEDBACK_QUESTIONS
from council_portal.services.reporting_service import events, feedback_answers, mentoring_status
from council_portal.services.scheduling import candidates, require_candidate
from council_portal.services.mentoring_service import (
    _check_meeting_conflicts, change_meeting, find_meeting, lock_schedule, mark_meeting_done,
)
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.services.auth_service import record_activity, record_audit, update_activity_state
from council_portal.web.templates import assignment, component, element, field, form, panels, table
from council_portal.web.handlers_ops import page, require, week_grid
from council_portal.web.router import Response

BASE = "/council/mentoring"
SUBMITTED_REQUESTS = BASE + "?panel=requests"
DELETABLE_REQUEST = """
    source='portal' AND concern_kind='mentoring' AND status='open'
    AND NOT EXISTS (
        SELECT 1 FROM mentoring_series_requests AS link
        WHERE link.request_id=mentoring_requests.request_id
    )
"""
RATING_CHOICES = [("", "Choose a rating"), ("5", "5 stars: excellent"), ("4", "4 stars: very helpful"),
                  ("3", "3 stars: helpful"), ("2", "2 stars: a little helpful"), ("1", "1 star: not helpful")]


def questions(items):
    return [element("label", q, element("textarea", name=f"answer{i}", required=True))
            for i, q in enumerate(items)]


def answers(req, items):
    result = {q: req.form_one(f"answer{i}").strip() for i, q in enumerate(items)}
    if not all(result.values()):
        raise ValueError("Answer every question.")
    return json.dumps(result, ensure_ascii=False)


def schedule_form(req, path, role, grades, title, **props):
    return assignment(req, path, role, grades, title, sections=DEFAULT_SECTIONS,
                      slots=TIMETABLE_SLOTS if role == "mentor" else TIMETABLE_SLOTS[1:-1],
                      venues=DEFAULT_VENUES, today=now_ist().date().isoformat(), **props)


def notify(req, pid, identifier, label, link, date, details):
    record_activity(
        req.conn,
        person_id=pid,
        action_label=label,
        entity_type="assignment",
        entity_id=identifier,
        link_url=link,
        current_state="Scheduled",
    )
    enqueue_mail_events(
        req.conn,
        req.config,
        event_type="scheduled",
        event_key=identifier,
        recipient_person_ids=[pid],
        subject=label,
        next_action="Review your schedule in the portal.",
        deep_link=link,
        due_date=date,
        details_lines=details,
    )


def register_mentoring_routes(router):
    @router.get("/candidates/{role}")
    def choices(req):
        role = req.path_params["role"]
        require(
            req,
            {"mentor": "student_support_sec", "curator": "resource_sec", "analyst": "research_sec"}.get(
                role, ""
            ),
        )
        return Response.json(
            candidates(
                req.conn, req.config.academic_year, role, int(req.query_one("grade")), req.query_one("date")
            )
        )

    @router.get(BASE)
    def support(req):
        require(req, "mentor", "class_rep", "grade_rep", "student_support_sec")
        manager = req.ctx.is_senior or req.ctx.has_role("student_support_sec")
        parts = []
        fields = (
            field("Grade", "grade", choices=ALL_GRADES)
            + field("Section", "section", choices=DEFAULT_SECTIONS)
            + field("Subject", "subject")
            + field("Chapter / Topic", "topic")
            + field("Details", "details")
        )
        if manager or req.ctx.has_role("class_rep", "grade_rep"):
            for kind, label in [("request", "Request Mentor Session"), ("concern", "Academic Concern")]:
                parts.append(
                    (
                        label,
                        form(
                            req,
                            BASE + "/" + kind,
                            fields + (field("Attendee Names", "attendees") if kind == "request" else []),
                            label,
                        ),
                    )
                )
        feedback = req.conn.execute(
            """SELECT f.*,m.meeting_date,s.subject FROM mentoring_feedback_tasks f JOIN mentoring_meetings m ON m.meeting_id=f.meeting_id
            JOIN mentoring_series s ON s.series_id=f.series_id WHERE s.academic_year=? AND (f.rep_person_id=? OR ?=1) ORDER BY m.meeting_date DESC""",
            (req.config.academic_year, req.ctx.person_id, int(manager)),
        ).fetchall()
        detail = []
        for f in feedback:
            detail += element("h3", f"{f['meeting_date']} · {f['subject']} · {f['section']}")
            if (
                f["status"] == "pending"
                and req.ctx.has_role("class_rep")
                and req.ctx.person_id == f["rep_person_id"]
            ):
                detail += form(
                    req,
                    BASE + "/feedback/" + f["task_id"],
                    field("How helpful was the session?", "rating", choices=RATING_CHOICES)
                    + questions(MENTORING_FEEDBACK_QUESTIONS),
                    "Submit Feedback",
                )
            else:
                rated = [("Rating", "★" * f["rating"] + f" ({f['rating']} of 5)")] if f["rating"] else []
                detail += (
                    table(["Question", "Answer"], [*rated, *feedback_answers(f).items()])
                    if f["status"] == "submitted"
                    else element("p", "Pending")
                )
        if manager or req.ctx.has_role("class_rep"):
            parts.append(("Session Feedbacks", detail or element("p", "No feedback yet.")))
        rows = req.conn.execute(
            f"""SELECT request_id,grade,subject,chapter_topic,difficulty,status,
                       CASE WHEN originating_person_id=? AND {DELETABLE_REQUEST} THEN 1 ELSE 0 END AS can_delete
                FROM mentoring_requests WHERE academic_year=? AND (originating_person_id=? OR ?=1)
                ORDER BY created_at DESC""",
            (req.ctx.person_id, req.config.academic_year, req.ctx.person_id, int(manager)),
        ).fetchall()
        request_rows = []
        for row in rows:
            action = element(
                "a", "Delete", href=f"{BASE}/requests/{row['request_id']}/delete",
                **{"aria-label": f"Delete request for {row['subject']}: {row['chapter_topic']}"},
            ) if row["can_delete"] else ""
            request_rows.append([row["grade"], row["subject"], row["chapter_topic"], row["difficulty"],
                                 row["status"], action])
        parts.append(
            (
                "Submitted Requests",
                table(["Grade", "Subject", "Topic", "Details", "Status", "Actions"], request_rows)
                if request_rows else element("p", "No submitted requests."),
            )
        )
        if manager:
            requests = req.conn.execute(
                """SELECT request_id,grade,sections_json,subject,chapter_topic,attendee_names_json FROM mentoring_requests
                WHERE academic_year=? AND concern_kind='mentoring' AND status IN ('open','claimed') ORDER BY created_at""",
                (req.config.academic_year,),
            ).fetchall()
            submitted = [
                dict(id=r["request_id"], grade=r["grade"], subject=r["subject"],
                     topic=r["chapter_topic"], section=next(iter(json.loads(r["sections_json"])), "A"),
                     attendees=", ".join(json.loads(r["attendee_names_json"])))
                for r in requests
            ]
            parts.append(("Schedule Session", schedule_form(
                req, BASE + "/schedule", "mentor", ALL_GRADES, "Schedule Session", requests=submitted,
            )))
            sessions = [
                dict(id=e["id"], day=e["day"], slot=e["slot"], venue=e["venue"], grade=e["grade"],
                     sections=", ".join(json.loads(e["sections_json"])), subject=e["subject"],
                     mentor=e["full_name"], status=mentoring_status(e["status"]), version=e["version"])
                for e in events(req, "student_support")
            ]
            parts.append(("Scheduled Sessions", component("sessions", dict(
                sessions=sessions, token=req.ctx.csrf_token,
            ))))
        selected = "Scheduled Sessions" if req.query_one("panel") == "sessions" and manager else ""
        if req.query_one("panel") == "requests":
            selected = "Submitted Requests"
        notice = element("p", "Mentoring request deleted.", role="status") if req.query_one("deleted") else []
        body = notice + panels(parts, selected) + element("h2", "Weekly Timetable") + week_grid(req, "student_support")
        return page(req, "Student Support", body)

    @router.get(BASE + "/requests/{id}/delete")
    def confirm_delete_request(req):
        require(req, "mentor", "student_support_sec", "class_rep", "grade_rep")
        row = req.conn.execute(
            f"""SELECT subject,chapter_topic FROM mentoring_requests
                WHERE request_id=? AND academic_year=? AND originating_person_id=? AND {DELETABLE_REQUEST}""",
            (req.path_params["id"], req.config.academic_year, req.ctx.person_id),
        ).fetchone()
        if not row:
            raise ValueError("Only your own open mentoring requests can be deleted before they are scheduled.")
        return page(req, "Delete Mentoring Request", element(
            "section",
            element("p", f"Delete your request for {row['subject']} · {row['chapter_topic']}?"),
            form(req, req.path, [], "Delete Request", submitClass="danger-button"),
            element("a", "Cancel", href=SUBMITTED_REQUESTS),
            className="card",
        ))

    @router.post(BASE + "/requests/{id}/delete")
    def delete_request(req):
        require(req, "mentor", "student_support_sec", "class_rep", "grade_rep")
        request_id = req.path_params["id"]
        with transaction(req.conn):
            deleted = req.conn.execute(
                f"""DELETE FROM mentoring_requests
                    WHERE request_id=? AND academic_year=? AND originating_person_id=? AND {DELETABLE_REQUEST}""",
                (request_id, req.config.academic_year, req.ctx.person_id),
            )
            if not deleted.rowcount:
                raise ValueError("Only your own open mentoring requests can be deleted before they are scheduled.")
            update_activity_state(req.conn, entity_type="mentoring_request", entity_id=request_id,
                                  current_state="Deleted")
            record_audit(req.conn, actor_person_id=req.ctx.person_id, action="mentoring_request_deleted",
                         entity_type="mentoring_request", entity_id=request_id)
        return Response.redirect(SUBMITTED_REQUESTS + "&deleted=1")

    @router.get(BASE + "/sessions/{id}/edit")
    def edit_session(req):
        require(req, "student_support_sec")
        meeting = find_meeting(req.conn, req.config.academic_year, req.path_params["id"])
        if mentoring_status(meeting["status"]) != "Pending":
            raise ValueError("Only pending sessions can be edited.")
        initial = {key: meeting[key] for key in ("grade", "venue", "slot", "subject", "chapter", "topic", "version")}
        initial.update(date=meeting["meeting_date"], mentor=meeting["assigned_mentor_id"],
                       section=next(iter(json.loads(meeting["sections_json"])), "A"),
                       attendees=", ".join(json.loads(meeting["attendee_names_json"])))
        return page(req, "Edit Session", schedule_form(
            req, req.path, "mentor", ALL_GRADES, "Save Session", initial=initial, shared=meeting["series_size"] != 1,
        ) + element("a", "Back to Scheduled Sessions", href=BASE + "?panel=sessions"))

    @router.post(BASE + "/sessions/{id}/edit")
    def update_session(req):
        require(req, "student_support_sec")
        fields = {name: req.form_one(name) for name in (
            "grade", "venue", "section", "slot", "date", "subject", "chapter", "topic", "mentor", "attendees",
        )}
        change_meeting(req.conn, req.config, req.ctx, req.path_params["id"],
                       version=int(req.form_one("version")), fields=fields)
        return Response.redirect(BASE + "?panel=sessions")

    @router.post(BASE + "/sessions/{id}/cancel")
    def cancel_session(req):
        require(req, "student_support_sec")
        change_meeting(req.conn, req.config, req.ctx, req.path_params["id"], version=int(req.form_one("version")))
        return Response.redirect(BASE + "?panel=sessions")

    @router.post(BASE + "/feedback/{id}")
    def feedback(req):
        require(req, "class_rep")
        result = answers(req, MENTORING_FEEDBACK_QUESTIONS)
        rating = req.form_one("rating")
        if rating not in ("1", "2", "3", "4", "5"):
            raise ValueError("Choose a star rating for the session.")
        if not req.conn.execute(
            "UPDATE mentoring_feedback_tasks SET answers_json=?,rating=?,status='submitted',submitted_at=?,submitted_by_person_id=? WHERE task_id=? AND rep_person_id=? AND status='pending'",
            (result, int(rating), utc_now_iso(), req.ctx.person_id, req.path_params["id"], req.ctx.person_id),
        ).rowcount:
            raise PermissionError("Feedback is restricted to the assigned representative.")
        return Response.redirect(BASE)

    @router.post(BASE + "/done/{id}")
    def done(req):
        require(req, "student_support_sec")
        mark_meeting_done(req.conn, req.config, req.ctx, req.path_params["id"])
        return Response.redirect(BASE)

    @router.post(BASE + "/schedule")
    def schedule(req):
        require(req, "student_support_sec")
        f = req.form_one
        now = utc_now_iso()
        series, meeting = uuid4().hex, uuid4().hex
        names = normalize_attendee_names(f("attendees"))
        with transaction(req.conn):
            lock_schedule(req.conn)
            grade = require_candidate(req, "mentor")
            if (
                f("venue") not in DEFAULT_VENUES
                or f("section") not in DEFAULT_SECTIONS
                or not all(f(k).strip() for k in ("subject", "chapter", "topic"))
            ):
                raise ValueError("Complete the session details.")
            _check_meeting_conflicts(
                req.conn,
                assigned_mentor_id=f("mentor"),
                meetings=[dict(meeting_date=f("date"), slot=f("slot"), venue=f("venue"))],
            )
            req.conn.execute(
                """INSERT INTO mentoring_series(series_id,academic_year,subject,chapter,topic,grade,sections_json,assigned_mentor_id,created_by_person_id,planned_headcount,attendee_names_json,created_at,updated_at)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    series,
                    req.config.academic_year,
                    f("subject"),
                    f("chapter"),
                    f("topic"),
                    grade,
                    json.dumps([f("section")]),
                    f("mentor"),
                    req.ctx.person_id,
                    len(names),
                    json.dumps(names),
                    now,
                    now,
                ),
            )
            req.conn.execute(
                """INSERT INTO mentoring_meetings(meeting_id,series_id,session_number,meeting_date,slot,time_label,venue,assigned_mentor_id,created_at,updated_at)
                             VALUES (?,?,1,?,?,'',?,?,?,?)""",
                (meeting, series, f("date"), f("slot"), f("venue"), f("mentor"), now, now),
            )
            if f("request_id"):
                changed = req.conn.execute(
                    """UPDATE mentoring_requests SET status='scheduled',updated_at=? WHERE request_id=? AND academic_year=?
                    AND grade=? AND concern_kind='mentoring' AND status IN ('open','claimed')""",
                    (now, f("request_id"), req.config.academic_year, grade),
                )
                if not changed.rowcount:
                    raise ValueError("Choose an open request for this grade.")
                req.conn.execute(
                    """DELETE FROM mentoring_series_requests WHERE request_id=?
                       AND series_id IN (SELECT series_id FROM mentoring_series WHERE status='cancelled')""",
                    (f("request_id"),),
                )
                req.conn.execute(
                    "INSERT INTO mentoring_series_requests VALUES (?,?,?,?)",
                    (series, f("request_id"), now, req.ctx.person_id),
                )
            notify(
                req,
                f("mentor"),
                meeting,
                "Mentoring session · " + f("subject"),
                BASE,
                f("date"),
                [f("slot"), f("venue")],
            )
        return Response.redirect(BASE)

    @router.post(BASE + "/{kind}")
    def submit(req):
        require(req, "student_support_sec", "class_rep", "grade_rep")
        f = req.form_one
        kind = req.path_params["kind"]
        grade, section = int(f("grade")), f("section")
        if (
            kind not in ("request", "concern")
            or grade not in ALL_GRADES
            or section not in DEFAULT_SECTIONS
            or not all(f(k).strip() for k in ("subject", "topic", "details"))
        ):
            raise ValueError("Complete the request details.")
        if not (
            req.ctx.is_senior
            or req.ctx.has_role("student_support_sec")
            or (grade, section) in req.ctx.section_scopes()
            or grade in req.ctx.grade_scopes()
        ):
            raise PermissionError("Choose your assigned class.")
        names = normalize_attendee_names(f("attendees"))
        now = utc_now_iso()
        identifier = uuid4().hex
        with transaction(req.conn):
            req.conn.execute(
                """INSERT INTO mentoring_requests(request_id,academic_year,source,concern_kind,originating_person_id,entered_by_person_id,grade,sections_json,subject,chapter_topic,difficulty,attendee_names_json,planned_headcount,created_at,updated_at)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    identifier,
                    req.config.academic_year,
                    "portal" if kind == "request" else "grade_concern",
                    "mentoring" if kind == "request" else "other_academic",
                    req.ctx.person_id,
                    req.ctx.person_id,
                    grade,
                    json.dumps([section]),
                    f("subject"),
                    f("topic"),
                    f("details"),
                    json.dumps(names),
                    len(names),
                    now,
                    now,
                ),
            )
            record_activity(
                req.conn,
                person_id=req.ctx.person_id,
                action_label="Academic concern" if kind == "concern" else "Mentoring request",
                entity_type="mentoring_request",
                entity_id=identifier,
                link_url=BASE,
                current_state="Submitted",
            )
            sec_ids = [
                pid
                for pid in get_active_role_person_ids(req.conn, req.config.academic_year, ["student_support_sec"])
                if pid != req.ctx.person_id
            ]
            if sec_ids:
                kind_label = "Academic concern" if kind == "concern" else "Mentoring request"
                enqueue_mail_events(
                    req.conn,
                    req.config,
                    event_type="mentoring_request_submitted",
                    event_key=f"mentoring_req:{identifier}",
                    recipient_person_ids=sec_ids,
                    subject=f"New {kind_label.lower()}: Grade {grade}-{section} {f('subject').strip()}",
                    next_action="Open Student Support in the portal to review and schedule a session if needed.",
                    deep_link=BASE,
                    details_lines=[f"Topic: {f('topic').strip()}"],
                )
        return Response.redirect(SUBMITTED_REQUESTS if kind == "request" else BASE)
