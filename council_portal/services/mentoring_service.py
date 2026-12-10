"""Session conflict checks, completion and class representative feedback tasks."""

from __future__ import annotations

import json
from council_portal.config import PortalConfig
from council_portal.db import DbConnection, transaction, utc_now_iso
import uuid
from typing import Any

from council_portal.domain import (
    validate_date_iso,
    validate_school_day,
    validate_slot,
)
from council_portal.services.auth_service import UserContext, record_activity, record_audit
from council_portal.services.mail_service import enqueue_mail_events


class ConflictError(ValueError):
    """Raised on atomic claim conflicts or timetable/venue scheduling collisions."""


def _concerned_rep_ids_for_series(conn: DbConnection, series_id: str, academic_year: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT r.originating_person_id, r.proposer_person_id, r.grade, r.sections_json
        FROM mentoring_series_requests sr
        JOIN mentoring_requests r ON r.request_id = sr.request_id
        WHERE sr.series_id = ?
        """,
        (series_id,),
    ).fetchall()
    ids: list[str] = []
    for r in rows:
        if r["originating_person_id"]:
            ids.append(r["originating_person_id"])
        sections = json.loads(r["sections_json"] or "[]")
        for sec in sections:
            rep_rows = conn.execute(
                """
                SELECT ra.person_id
                FROM role_assignments ra
                JOIN persons p ON p.person_id = ra.person_id
                WHERE ra.academic_year = ? AND ra.is_active = 1 AND p.is_active = 1
                  AND ra.role_code IN ('class_rep', 'grade_rep')
                  AND ra.grade = ? AND (ra.section = ? OR ra.role_code = 'grade_rep')
                """,
                (academic_year, r["grade"], sec),
            ).fetchall()
            ids.extend(rr["person_id"] for rr in rep_rows)
    return ids


def _check_meeting_conflicts(
    conn: DbConnection,
    *,
    assigned_mentor_id: str,
    meetings: list[dict[str, Any]],
    exclude_meeting_id: str | None = None,
) -> None:
    """Validate every meeting's date, slot, venue, and mentor/venue availability before committing anything."""
    seen_in_batch: set[tuple[str, str]] = set()
    for idx, m in enumerate(meetings, start=1):
        d = validate_date_iso(m["meeting_date"], f"meeting {idx} date")
        validate_school_day(d)
        slot = validate_slot(m["slot"])
        venue = (m.get("venue") or "").strip()
        if not venue:
            raise ValueError(f"Meeting {idx} venue is required.")

        key = (d.isoformat(), slot)
        if key in seen_in_batch:
            raise ConflictError(f"Duplicate date and slot within this schedule: {d.isoformat()} {slot}.")
        seen_in_batch.add(key)

        params_mentor: list[Any] = [assigned_mentor_id, d.isoformat(), slot]
        excl_sql = ""
        if exclude_meeting_id:
            excl_sql = " AND meeting_id != ?"
            params_mentor.append(exclude_meeting_id)

        mentor_busy = conn.execute(
            f"""
            SELECT m.meeting_id, s.subject, s.grade
            FROM mentoring_meetings m
            JOIN mentoring_series s ON s.series_id = m.series_id
            WHERE m.assigned_mentor_id = ?
              AND m.meeting_date = ?
              AND m.slot = ?
              AND m.status IN ('scheduled', 'clash_reported')
              {excl_sql}
            """,
            tuple(params_mentor),
        ).fetchone()
        if mentor_busy:
            raise ConflictError(
                f"Mentor conflict on {d.isoformat()} ({slot}): mentor already scheduled for Grade {mentor_busy['grade']} {mentor_busy['subject']} ({mentor_busy['meeting_id']})."
            )

        # Also check if mentor has an analyst observation visit at that exact date+slot
        obs_busy = conn.execute(
            """
            SELECT visit_id, subject, grade FROM observation_visits
            WHERE analyst_person_id = ? AND visit_date = ? AND slot = ? AND status != 'cancelled'
            """,
            (assigned_mentor_id, d.isoformat(), slot),
        ).fetchone()
        if obs_busy:
            raise ConflictError(
                f"Mentor conflict on {d.isoformat()} ({slot}): person also has a scheduled analyst observation ({obs_busy['visit_id']})."
            )

        params_venue: list[Any] = [venue.lower(), d.isoformat(), slot]
        if exclude_meeting_id:
            params_venue.append(exclude_meeting_id)
        venue_busy = conn.execute(
            f"""
            SELECT meeting_id, series_id FROM mentoring_meetings
            WHERE LOWER(venue) = ? AND meeting_date = ? AND slot = ?
              AND status IN ('scheduled', 'clash_reported')
              {excl_sql}
            """,
            tuple(params_venue),
        ).fetchone()
        if venue_busy:
            raise ConflictError(
                f"Venue conflict on {d.isoformat()} ({slot}): '{venue}' is already booked by {venue_busy['meeting_id']}."
            )


def _refresh_series_completion_state(conn: DbConnection, series_id: str, now: str) -> None:
    counts = conn.execute(
        """
        SELECT
            SUM(CASE WHEN status IN ('scheduled', 'clash_reported') THEN 1 ELSE 0 END) AS pending_cnt,
            SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_cnt
        FROM mentoring_meetings
        WHERE series_id = ?
        """,
        (series_id,),
    ).fetchone()
    pending_cnt = int(counts["pending_cnt"] or 0)
    done_cnt = int(counts["done_cnt"] or 0)
    if pending_cnt > 0:
        new_series_status = "active"
        new_req_status = "scheduled"
    elif done_cnt > 0:
        new_series_status = "completed"
        new_req_status = "completed"
    else:
        new_series_status = "cancelled"
        new_req_status = "claimed"

    conn.execute(
        "UPDATE mentoring_series SET status = ?, updated_at = ? WHERE series_id = ?",
        (new_series_status, now, series_id),
    )
    conn.execute(
        """
        UPDATE mentoring_requests SET status = ?, updated_at = ?
        WHERE request_id IN (SELECT request_id FROM mentoring_series_requests WHERE series_id = ?)
        """,
        (new_req_status, now, series_id),
    )


def mark_meeting_done(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    meeting_id: str,
) -> list[str]:
    if not (ctx.has_role("student_support_sec") or ctx.is_senior):
        raise PermissionError(
            "Only the responsible Student Support secretary (or admins) can mark a mentoring session Done."
        )
    mtg = conn.execute(
        """
        SELECT m.*, s.grade, s.sections_json, s.subject, s.topic
        FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        WHERE m.meeting_id = ?
        """,
        (meeting_id,),
    ).fetchone()
    if not mtg:
        raise ValueError("Meeting not found.")
    if mtg["status"] == "cancelled":
        raise ValueError("Cancelled meetings cannot be marked Done.")
    if mtg["status"] == "done":
        return []

    now = utc_now_iso()
    sections = json.loads(mtg["sections_json"] or "[]") or ["All"]
    feedback_task_ids: list[str] = []
    rep_ids: list[str] = []

    with transaction(conn):
        conn.execute(
            """
            UPDATE mentoring_meetings
            SET status = 'done', completed_at = ?, completed_by_person_id = ?, updated_at = ?, version = version + 1
            WHERE meeting_id = ?
            """,
            (now, ctx.person_id, now, meeting_id),
        )
        _refresh_series_completion_state(conn, mtg["series_id"], now)

        # Generate one feedback task per participating section
        for sec in sections:
            rep_row = conn.execute(
                """
                SELECT ra.person_id
                FROM role_assignments ra
                JOIN persons p ON p.person_id = ra.person_id
                WHERE ra.academic_year = ? AND ra.is_active = 1 AND p.is_active = 1
                  AND ra.role_code = 'class_rep' AND ra.grade = ? AND ra.section = ?
                LIMIT 1
                """,
                (config.academic_year, mtg["grade"], sec),
            ).fetchone()
            rep_pid = rep_row["person_id"] if rep_row else None
            if rep_pid:
                rep_ids.append(rep_pid)

            task_id = f"FBK-{uuid.uuid4().hex[:8].upper()}"
            cur = conn.execute(
                """
                INSERT INTO mentoring_feedback_tasks (
                    task_id, meeting_id, series_id, grade, section, rep_person_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                ON CONFLICT DO NOTHING
                """,
                (task_id, meeting_id, mtg["series_id"], mtg["grade"], sec, rep_pid, now),
            )
            if cur.rowcount > 0:
                feedback_task_ids.append(task_id)
                if rep_pid:
                    record_activity(
                        conn,
                        person_id=rep_pid,
                        action_label=f"Collect section feedback (Grade {mtg['grade']}-{sec})",
                        entity_type="mentoring_feedback",
                        entity_id=task_id,
                        link_url="/council/mentoring",
                        current_state="Pending feedback",
                    )

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="meeting_marked_done",
            entity_type="mentoring_meeting",
            entity_id=meeting_id,
            changed_fields={"feedback_tasks_created": feedback_task_ids},
            summary=f"Marked meeting {meeting_id} (Session {mtg['session_number']}) Done",
        )

        # Update mentor activity & send completion notifications
        record_activity(
            conn,
            person_id=mtg["assigned_mentor_id"],
            action_label=f"Mentoring session {mtg['session_number']} marked Done",
            entity_type="mentoring_series",
            entity_id=mtg["series_id"],
            link_url="/council/mentoring",
            current_state="Session Done",
        )

        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_completed_mentor",
            event_key=f"mtg_done_mentor:{meeting_id}",
            recipient_person_ids=[mtg["assigned_mentor_id"]],
            subject=f"Grade {mtg['grade']} {mtg['subject']} — session {mtg['session_number']} marked Done",
            next_action="Review remaining sessions in your mentoring series.",
            deep_link="/council/mentoring",
        )
        for tid, sec in zip(feedback_task_ids, sections):
            # Individual feedback link per participating class rep
            task_row = conn.execute(
                "SELECT rep_person_id FROM mentoring_feedback_tasks WHERE task_id = ?", (tid,)
            ).fetchone()
            if task_row and task_row["rep_person_id"]:
                enqueue_mail_events(
                    conn,
                    config,
                    event_type="mentoring_feedback_task",
                    event_key=f"mtg_done_fbk:{meeting_id}:{sec}",
                    recipient_person_ids=[task_row["rep_person_id"]],
                    subject=f"Grade {mtg['grade']}-{sec} {mtg['subject']} — collect attendee feedback",
                    next_action="Record actual attendance and session feedback.",
                    deep_link="/council/mentoring",
                )
    return feedback_task_ids
