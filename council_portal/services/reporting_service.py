"""Leadership consolidated calendar (Day/Week/Month) and monthly review metrics with drill-down."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from council_portal.db import DbConnection
from council_portal.domain import week_monday


def get_consolidated_calendar_events(
    conn: DbConnection,
    *,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Return both mentoring meetings and analyst classroom observations in date range."""
    events: list[dict[str, Any]] = []

    mtg_rows = conn.execute(
        """
        SELECT m.*, s.subject, s.topic, s.grade, s.sections_json, p.full_name AS person_name
        FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        JOIN persons p ON p.person_id = m.assigned_mentor_id
        WHERE m.meeting_date BETWEEN ? AND ?
        ORDER BY m.meeting_date ASC, m.slot ASC
        """,
        (start_date.isoformat(), end_date.isoformat()),
    ).fetchall()
    for r in mtg_rows:
        secs = "/".join(json.loads(r["sections_json"] or "[]"))
        events.append(
            {
                "kind": "mentoring",
                "id": r["meeting_id"],
                "date": r["meeting_date"],
                "slot": r["slot"],
                "time_label": r["time_label"],
                "venue": r["venue"],
                "grade": r["grade"],
                "section": secs,
                "subject": r["subject"],
                "title": f"Session {r['session_number']}: {r['topic']}",
                "owner_name": r["person_name"],
                "status": r["status"],
                "link": f"/council/mentoring/series/{r['series_id']}",
            }
        )

    obs_rows = conn.execute(
        """
        SELECT o.*, p.full_name AS person_name
        FROM observation_visits o
        JOIN persons p ON p.person_id = o.analyst_person_id
        WHERE o.visit_date BETWEEN ? AND ?
        ORDER BY o.visit_date ASC, o.slot ASC
        """,
        (start_date.isoformat(), end_date.isoformat()),
    ).fetchall()
    for r in obs_rows:
        events.append(
            {
                "kind": "observation",
                "id": r["visit_id"],
                "date": r["visit_date"],
                "slot": r["slot"],
                "time_label": r["time_label"],
                "venue": r["classroom"],
                "grade": r["grade"],
                "section": r["section"],
                "subject": r["subject"],
                "title": f"Observation: Grade {r['grade']}-{r['section']} {r['subject']}",
                "owner_name": r["person_name"],
                "status": r["status"],
                "link": f"/council/analyst/observations/{r['visit_id']}",
            }
        )

    events.sort(key=lambda e: (e["date"], e["slot"], e["kind"]))
    return events


def get_calendar_range(view_mode: str, anchor_date: date) -> tuple[date, date]:
    if view_mode == "day":
        return anchor_date, anchor_date
    if view_mode == "month":
        first = anchor_date.replace(day=1)
        if first.month == 12:
            next_first = first.replace(year=first.year + 1, month=1, day=1)
        else:
            next_first = first.replace(month=first.month + 1, day=1)
        return first, next_first - timedelta(days=1)
    # Default: weekly Monday..Saturday
    mon = week_monday(anchor_date)
    return mon, mon + timedelta(days=5)


def get_monthly_review_summary(conn: DbConnection, academic_year: str) -> dict[str, Any]:
    """Compute leadership totals separately (requests vs series vs completed meetings, curriculum, analyst)."""
    mentoring_requests_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM mentoring_requests WHERE academic_year = ? AND concern_kind = 'mentoring'",
        (academic_year,),
    ).fetchone()["c"]
    general_concerns_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM mentoring_requests WHERE academic_year = ? AND concern_kind = 'other_academic'",
        (academic_year,),
    ).fetchone()["c"]
    series_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM mentoring_series WHERE academic_year = ?",
        (academic_year,),
    ).fetchone()["c"]
    completed_meetings_cnt = conn.execute(
        """
        SELECT COUNT(*) AS c FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        WHERE s.academic_year = ? AND m.status = 'done'
        """,
        (academic_year,),
    ).fetchone()["c"]
    scheduled_meetings_cnt = conn.execute(
        """
        SELECT COUNT(*) AS c FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        WHERE s.academic_year = ? AND m.status IN ('scheduled', 'clash_reported')
        """,
        (academic_year,),
    ).fetchone()["c"]

    fbk_stats = conn.execute(
        """
        SELECT COUNT(*) AS total_tasks,
               SUM(CASE WHEN status = 'submitted' THEN 1 ELSE 0 END) AS submitted_cnt,
               COALESCE(SUM(actual_attended_count), 0) AS total_attended,
               COALESCE(SUM(actual_answered_count), 0) AS total_answered
        FROM mentoring_feedback_tasks
        """
    ).fetchone()

    cur_stats = conn.execute(
        """
        SELECT COUNT(*) AS total_tasks,
               SUM(CASE WHEN status = 'complete' THEN 1 ELSE 0 END) AS accepted_chapters,
               SUM(CASE WHEN status = 'awaiting_review' THEN 1 ELSE 0 END) AS awaiting_review,
               SUM(CASE WHEN status = 'returned' THEN 1 ELSE 0 END) AS returned_chapters
        FROM chapter_tasks
        """
    ).fetchone()
    revision_decisions_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM resource_review_decisions WHERE decision = 'changes_requested'"
    ).fetchone()["c"]

    ind_stats = conn.execute(
        """
        SELECT COUNT(*) AS assigned_cnt,
               SUM(CASE WHEN status IN ('released', 'submitted') THEN 1 ELSE 0 END) AS released_cnt,
               SUM(CASE WHEN status = 'submitted' THEN 1 ELSE 0 END) AS submitted_cnt
        FROM induction_assignments
        """
    ).fetchone()

    obs_cnt = conn.execute(
        "SELECT COUNT(*) AS total_obs, SUM(CASE WHEN status = 'notes_complete' THEN 1 ELSE 0 END) AS notes_done FROM observation_visits"
    ).fetchone()
    rep_stats = conn.execute(
        """
        SELECT COUNT(*) AS total_reports,
               SUM(CASE WHEN status = 'escalated' THEN 1 ELSE 0 END) AS escalated_cnt,
               SUM(CASE WHEN status = 'closed' THEN 1 ELSE 0 END) AS closed_cnt,
               SUM(CASE WHEN suggestion_tried = 1 THEN 1 ELSE 0 END) AS tried_cnt
        FROM observation_reports
        """
    ).fetchone()

    return {
        "mentoring_requests": int(mentoring_requests_cnt or 0),
        "general_concerns": int(general_concerns_cnt or 0),
        "mentoring_series": int(series_cnt or 0),
        "completed_meetings": int(completed_meetings_cnt or 0),
        "scheduled_meetings": int(scheduled_meetings_cnt or 0),
        "feedback_submitted": int(fbk_stats["submitted_cnt"] or 0),
        "feedback_total": int(fbk_stats["total_tasks"] or 0),
        "actual_attendance_total": int(fbk_stats["total_attended"] or 0),
        "actual_answered_total": int(fbk_stats["total_answered"] or 0),
        "chapters_total": int(cur_stats["total_tasks"] or 0),
        "chapters_accepted": int(cur_stats["accepted_chapters"] or 0),
        "chapters_awaiting_review": int(cur_stats["awaiting_review"] or 0),
        "chapters_returned": int(cur_stats["returned_chapters"] or 0),
        "resource_revisions_requested": int(revision_decisions_cnt or 0),
        "induction_assigned": int(ind_stats["assigned_cnt"] or 0),
        "induction_released": int(ind_stats["released_cnt"] or 0),
        "induction_submitted": int(ind_stats["submitted_cnt"] or 0),
        "observations_total": int(obs_cnt["total_obs"] or 0),
        "observations_notes_done": int(obs_cnt["notes_done"] or 0),
        "reports_total": int(rep_stats["total_reports"] or 0),
        "reports_escalated": int(rep_stats["escalated_cnt"] or 0),
        "reports_closed": int(rep_stats["closed_cnt"] or 0),
        "suggestions_tried": int(rep_stats["tried_cnt"] or 0),
    }


def get_drilldown_records(conn: DbConnection, category: str, academic_year: str) -> tuple[str, list[dict[str, Any]]]:
    """Return supporting records for each monthly leadership total."""
    if category == "mentoring_requests":
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS originator_name
            FROM mentoring_requests r
            JOIN persons p ON p.person_id = r.originating_person_id
            WHERE r.academic_year = ? AND r.concern_kind = 'mentoring'
            ORDER BY r.created_at DESC
            """,
            (academic_year,),
        ).fetchall()
        return "Mentoring Requests", [
            {"id": r["request_id"], "title": f"Grade {r['grade']} {r['subject']} — {r['chapter_topic']}", "meta": f"{r['source']} • {r['originator_name']}", "status": r["status"], "link": f"/council/mentoring/requests/{r['request_id']}"}
            for r in rows
        ]
    if category == "general_concerns":
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS originator_name
            FROM mentoring_requests r
            JOIN persons p ON p.person_id = r.originating_person_id
            WHERE r.academic_year = ? AND r.concern_kind = 'other_academic'
            ORDER BY r.created_at DESC
            """,
            (academic_year,),
        ).fetchall()
        return "General Academic Concerns", [
            {"id": r["request_id"], "title": f"Grade {r['grade']} {r['subject']} — {r['chapter_topic']}", "meta": r["originator_name"], "status": r["status"], "link": f"/council/mentoring/requests/{r['request_id']}"}
            for r in rows
        ]
    if category == "mentoring_series":
        rows = conn.execute(
            """
            SELECT s.*, p.full_name AS mentor_name
            FROM mentoring_series s
            JOIN persons p ON p.person_id = s.assigned_mentor_id
            WHERE s.academic_year = ?
            ORDER BY s.created_at DESC
            """,
            (academic_year,),
        ).fetchall()
        return "Mentoring Series", [
            {"id": r["series_id"], "title": f"Grade {r['grade']} {r['subject']} — {r['topic']}", "meta": f"Mentor: {r['mentor_name']}", "status": r["status"], "link": f"/council/mentoring/series/{r['series_id']}"}
            for r in rows
        ]
    if category == "completed_meetings":
        rows = conn.execute(
            """
            SELECT m.*, s.grade, s.subject, s.topic, p.full_name AS mentor_name
            FROM mentoring_meetings m
            JOIN mentoring_series s ON s.series_id = m.series_id
            JOIN persons p ON p.person_id = m.assigned_mentor_id
            WHERE s.academic_year = ? AND m.status = 'done'
            ORDER BY m.meeting_date DESC
            """,
            (academic_year,),
        ).fetchall()
        return "Completed Mentoring Meetings", [
            {"id": r["meeting_id"], "title": f"{r['meeting_date']} ({r['slot']}) — Grade {r['grade']} {r['subject']} Session {r['session_number']}", "meta": f"Mentor: {r['mentor_name']} • {r['venue']}", "status": "done", "link": f"/council/mentoring/series/{r['series_id']}"}
            for r in rows
        ]
    if category == "feedback":
        rows = conn.execute(
            """
            SELECT f.*, s.subject
            FROM mentoring_feedback_tasks f
            JOIN mentoring_series s ON s.series_id = f.series_id
            ORDER BY f.created_at DESC
            """
        ).fetchall()
        return "Section Feedback Records", [
            {"id": r["task_id"], "title": f"Grade {r['grade']}-{r['section']} {r['subject']}", "meta": f"Attended: {r['actual_attended_count'] or 0} / Answered: {r['actual_answered_count'] or 0}", "status": r["status"], "link": f"/council/mentoring/feedback/{r['task_id']}"}
            for r in rows
        ]
    if category == "accepted_chapters":
        rows = conn.execute(
            """
            SELECT t.*, a.grade, a.subject, c.chapter_title, p.full_name AS curator_name
            FROM chapter_tasks t
            JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
            JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
            JOIN persons p ON p.person_id = t.curator_person_id
            WHERE t.status = 'complete'
            ORDER BY t.accepted_at DESC
            """
        ).fetchall()
        return "Accepted Chapters", [
            {"id": r["chapter_task_id"], "title": f"Grade {r['grade']} {r['subject']} — {r['chapter_title']}", "meta": f"Curator: {r['curator_name']}", "status": "complete", "link": f"/council/curriculum/tasks/{r['chapter_task_id']}"}
            for r in rows
        ]
    if category == "revisions":
        rows = conn.execute(
            """
            SELECT d.*, i.title AS item_title, i.chapter_task_id, p.full_name AS reviewer_name
            FROM resource_review_decisions d
            JOIN resource_items i ON i.item_id = d.item_id
            JOIN persons p ON p.person_id = d.reviewer_person_id
            WHERE d.decision = 'changes_requested'
            ORDER BY d.decided_at DESC
            """
        ).fetchall()
        return "Resource Revisions Requested", [
            {"id": str(r["decision_id"]), "title": f"{r['item_title']} (v{r['version_num']})", "meta": f"By {r['reviewer_name']}: {r['comment']}", "status": "changes_requested", "link": f"/council/curriculum/tasks/{r['chapter_task_id']}"}
            for r in rows
        ]
    if category == "observations":
        rows = conn.execute(
            """
            SELECT o.*, p.full_name AS analyst_name
            FROM observation_visits o
            JOIN persons p ON p.person_id = o.analyst_person_id
            ORDER BY o.visit_date DESC
            """
        ).fetchall()
        return "Observation Cycles", [
            {"id": r["visit_id"], "title": f"{r['visit_date']} ({r['slot']}) — Grade {r['grade']}-{r['section']} {r['subject']}", "meta": f"Analyst: {r['analyst_name']} • {r['classroom']}", "status": r["status"], "link": f"/council/analyst/observations/{r['visit_id']}"}
            for r in rows
        ]
    if category == "reports":
        rows = conn.execute(
            """
            SELECT r.*, p.full_name AS analyst_name
            FROM observation_reports r
            JOIN persons p ON p.person_id = r.analyst_person_id
            ORDER BY r.created_at DESC
            """
        ).fetchall()
        return "Analyst Reports & Resulting Actions", [
            {"id": r["report_id"], "title": f"Grade {r['grade']} {r['subject']} ({r['change_category']})", "meta": f"Analyst: {r['analyst_name']} • Tried: {'Yes' if r['suggestion_tried'] else 'No'}", "status": r["status"], "link": f"/council/analyst/reports/{r['report_id']}"}
            for r in rows
        ]
    return "Records", []
