"""Mentoring requests, paper/proposals/concerns, atomic claims, series builder, calendar, and feedback."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date
from typing import Any

from council_portal.config import DEFAULT_SLOT_TIMES, PortalConfig
from council_portal.db import transaction, utc_now_iso
from council_portal.domain import (
    normalize_attendee_names,
    now_ist,
    validate_date_iso,
    validate_school_day,
    validate_slot,
)
from council_portal.services.auth_service import UserContext, record_activity, record_audit, update_activity_state
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids


class ConflictError(Exception):
    """Raised on atomic claim conflicts or timetable/venue scheduling collisions."""


def _concerned_rep_ids_for_series(conn: sqlite3.Connection, series_id: str, academic_year: str) -> list[str]:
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


def can_view_request(ctx: UserContext, req: dict[str, Any]) -> bool:
    if ctx.is_leadership or ctx.has_effective_role("student_support_sec"):
        return True
    if ctx.has_effective_role("research_sec") and req["routed_cell"] == "research_insights":
        return True
    if ctx.has_effective_role("resource_sec") and req["routed_cell"] == "academic_resource":
        return True
    if req["originating_person_id"] == ctx.effective_person_id or req["proposer_person_id"] == ctx.effective_person_id:
        return True
    sections = json.loads(req["sections_json"] or "[]")
    req_grade = int(req["grade"])
    if req_grade in ctx.grade_scopes():
        return True
    for g, s in ctx.section_scopes():
        if g == req_grade and s in sections:
            return True
    return False


def can_view_attendees_for_request(ctx: UserContext, req: dict[str, Any]) -> bool:
    if ctx.is_leadership or ctx.has_effective_role("student_support_sec"):
        return True
    if req["originating_person_id"] == ctx.effective_person_id:
        return True
    sections = json.loads(req["sections_json"] or "[]")
    req_grade = int(req["grade"])
    if req_grade in ctx.grade_scopes():
        return True
    for g, s in ctx.section_scopes():
        if g == req_grade and s in sections:
            return True
    return False


def can_view_series(conn: sqlite3.Connection, ctx: UserContext, series: dict[str, Any]) -> bool:
    if ctx.is_leadership or ctx.has_effective_role("student_support_sec"):
        return True
    if series["assigned_mentor_id"] == ctx.effective_person_id or series["proposer_person_id"] == ctx.effective_person_id:
        return True
    sections = json.loads(series["sections_json"] or "[]")
    s_grade = int(series["grade"])
    if s_grade in ctx.grade_scopes():
        return True
    for g, s in ctx.section_scopes():
        if g == s_grade and s in sections:
            return True
    linked = conn.execute(
        """
        SELECT 1 FROM mentoring_series_requests sr
        JOIN mentoring_requests r ON r.request_id = sr.request_id
        WHERE sr.series_id = ? AND r.originating_person_id = ?
        """,
        (series["series_id"], ctx.effective_person_id),
    ).fetchone()
    return linked is not None


def create_portal_request(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    grade: int,
    section: str,
    subject: str,
    chapter_topic: str,
    difficulty: str,
    attendee_names_raw: str | list[str],
    headcount: int,
    need_by_date: str,
    preferred_time: str,
) -> str:
    if not (ctx.has_effective_role("class_rep", "grade_rep") or ctx.is_leadership):
        raise PermissionError("Only class or grade representatives can submit a portal mentoring request.")
    sec = (section or "").strip().upper()
    if not sec:
        raise ValueError("Section is required.")
    if not ctx.is_leadership:
        allowed = ((grade, sec) in ctx.section_scopes()) or (grade in ctx.grade_scopes())
        if not allowed:
            raise PermissionError(f"You can only submit mentoring requests for your assigned class/grade, not Grade {grade}-{sec}.")

    names = normalize_attendee_names(attendee_names_raw)
    if not names:
        raise ValueError("Include attendee names in the request.")
    if headcount <= 0:
        raise ValueError("Headcount must be at least 1.")
    if not subject.strip() or not chapter_topic.strip() or not difficulty.strip():
        raise ValueError("Subject, chapter/topic, and precise difficulty are required.")
    if need_by_date.strip():
        validate_date_iso(need_by_date, "need-by date")

    request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    actor = ctx.person_id
    originator = ctx.effective_person_id

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO mentoring_requests (
                request_id, academic_year, source, concern_kind, routed_cell,
                originating_person_id, entered_by_person_id, grade, sections_json,
                subject, chapter_topic, difficulty, attendee_names_json, planned_headcount,
                need_by_date, preferred_time, status, created_at, updated_at
            ) VALUES (?, ?, 'portal', 'mentoring', 'student_support', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                request_id,
                config.academic_year,
                originator,
                actor,
                grade,
                json.dumps([sec]),
                subject.strip(),
                chapter_topic.strip(),
                difficulty.strip(),
                json.dumps(names),
                headcount,
                need_by_date.strip(),
                preferred_time.strip(),
                now,
                now,
            ),
        )
        record_audit(
            conn,
            actor_person_id=actor,
            effective_owner_person_id=originator,
            action="mentoring_request_created",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"source": "portal", "grade": grade, "section": sec, "subject": subject},
            summary=f"Portal mentoring request for Grade {grade}-{sec} {subject}",
        )
        record_activity(
            conn,
            person_id=originator,
            action_label="Submitted mentoring request",
            entity_type="mentoring_request",
            entity_id=request_id,
            link_url=f"/council/mentoring/requests/{request_id}",
            current_state="Open — awaiting Student Support",
        )
        ss_secs = get_active_role_person_ids(conn, config.academic_year, ["student_support_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_request_new",
            event_key=f"mreq_new:{request_id}",
            recipient_person_ids=ss_secs,
            subject=f"Grade {grade}-{sec} {subject} — new mentoring request",
            next_action="Claim the request in Student Support and schedule a mentoring series.",
            deep_link=f"/council/mentoring/requests/{request_id}",
            due_date=need_by_date.strip(),
            details_lines=[f"Topic: {chapter_topic.strip()}", f"Planned headcount: {headcount}"],
        )
    return request_id


def create_paper_request(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    originating_person_id: str,
    grade: int,
    section: str,
    subject: str,
    chapter_topic: str,
    difficulty: str,
    attendee_names_raw: str | list[str],
    headcount: int,
    need_by_date: str,
    preferred_time: str,
) -> str:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can record paper requests.")
    orig = conn.execute("SELECT person_id FROM persons WHERE person_id = ?", (originating_person_id,)).fetchone()
    if not orig:
        raise ValueError("Originating representative account not found.")
    sec = (section or "").strip().upper()
    names = normalize_attendee_names(attendee_names_raw)
    if not names or headcount <= 0:
        raise ValueError("Attendee names and positive headcount are required.")
    if not subject.strip() or not chapter_topic.strip():
        raise ValueError("Subject and topic are required.")
    if need_by_date.strip():
        validate_date_iso(need_by_date, "need-by date")

    request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO mentoring_requests (
                request_id, academic_year, source, concern_kind, routed_cell,
                originating_person_id, entered_by_person_id, grade, sections_json,
                subject, chapter_topic, difficulty, attendee_names_json, planned_headcount,
                need_by_date, preferred_time, status, created_at, updated_at
            ) VALUES (?, ?, 'paper', 'mentoring', 'student_support', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                request_id,
                config.academic_year,
                originating_person_id,
                ctx.person_id,
                grade,
                json.dumps([sec]),
                subject.strip(),
                chapter_topic.strip(),
                difficulty.strip(),
                json.dumps(names),
                headcount,
                need_by_date.strip(),
                preferred_time.strip(),
                now,
                now,
            ),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="paper_request_recorded",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"source": "paper", "originating_person_id": originating_person_id},
            summary=f"Recorded paper mentoring request for Grade {grade}-{sec} {subject}",
        )
        record_activity(
            conn,
            person_id=originating_person_id,
            action_label="Paper mentoring request logged",
            entity_type="mentoring_request",
            entity_id=request_id,
            link_url=f"/council/mentoring/requests/{request_id}",
            current_state="Open — awaiting Student Support",
        )
        ss_secs = get_active_role_person_ids(conn, config.academic_year, ["student_support_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_request_new",
            event_key=f"mreq_new:{request_id}",
            recipient_person_ids=ss_secs,
            subject=f"Grade {grade}-{sec} {subject} — paper mentoring request recorded",
            next_action="Review and claim the paper request in Student Support.",
            deep_link=f"/council/mentoring/requests/{request_id}",
            due_date=need_by_date.strip(),
        )
    return request_id


def create_grade_concern(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    grade: int,
    sections: list[str],
    concern_kind: str,
    subject: str,
    chapter_topic: str,
    difficulty: str,
    attendee_names_raw: str | list[str],
    headcount: int,
    need_by_date: str,
    preferred_time: str = "",
) -> str:
    if not (ctx.has_effective_role("grade_rep") or ctx.is_leadership):
        raise PermissionError("Only Grade Representatives can raise grade or multi-section concerns.")
    if not ctx.is_leadership and grade not in ctx.grade_scopes():
        raise PermissionError(f"You can only raise concerns for your assigned grade, not Grade {grade}.")
    clean_sections = sorted({s.strip().upper() for s in sections if s.strip()})
    if not clean_sections:
        raise ValueError("Select at least one affected section.")
    if concern_kind not in {"mentoring", "other_academic"}:
        raise ValueError("Concern kind must be 'mentoring' or 'other_academic'.")
    if not subject.strip() or not chapter_topic.strip():
        raise ValueError("Subject and summary/topic are required.")
    if need_by_date.strip():
        validate_date_iso(need_by_date, "need-by date")

    routed_cell = "student_support" if concern_kind == "mentoring" else "leadership"
    names = normalize_attendee_names(attendee_names_raw)
    request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO mentoring_requests (
                request_id, academic_year, source, concern_kind, routed_cell,
                originating_person_id, entered_by_person_id, grade, sections_json,
                subject, chapter_topic, difficulty, attendee_names_json, planned_headcount,
                need_by_date, preferred_time, status, created_at, updated_at
            ) VALUES (?, ?, 'grade_concern', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (
                request_id,
                config.academic_year,
                concern_kind,
                routed_cell,
                ctx.effective_person_id,
                ctx.person_id,
                grade,
                json.dumps(clean_sections),
                subject.strip(),
                chapter_topic.strip(),
                difficulty.strip(),
                json.dumps(names),
                max(0, headcount),
                need_by_date.strip(),
                preferred_time.strip(),
                now,
                now,
            ),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="grade_concern_created",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"concern_kind": concern_kind, "routed_cell": routed_cell, "sections": clean_sections},
            summary=f"Grade {grade} concern ({concern_kind}) routed to {routed_cell}",
        )
        state_label = "Open — routed to Student Support" if routed_cell == "student_support" else "Open — routed to General Secretaries"
        record_activity(
            conn,
            person_id=ctx.effective_person_id,
            action_label="Raised grade concern",
            entity_type="mentoring_request",
            entity_id=request_id,
            link_url=f"/council/mentoring/requests/{request_id}",
            current_state=state_label,
        )
        target_roles = ["student_support_sec"] if routed_cell == "student_support" else ["general_sec"]
        recipients = get_active_role_person_ids(conn, config.academic_year, target_roles)
        sec_str = ", ".join(clean_sections)
        enqueue_mail_events(
            conn,
            config,
            event_type="grade_concern_new",
            event_key=f"mreq_new:{request_id}",
            recipient_person_ids=recipients,
            subject=f"Grade {grade} ({sec_str}) {subject} — new grade concern",
            next_action="Review the grade concern and claim, schedule, refer, or reply.",
            deep_link=f"/council/mentoring/requests/{request_id}",
            due_date=need_by_date.strip(),
        )
    return request_id


def create_mentor_proposal(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    grade: int,
    sections: list[str],
    subject: str,
    topic: str,
    estimated_group_size: int,
    requested_deadline: str,
    rationale: str = "",
) -> str:
    if not (ctx.has_effective_role("mentor") or ctx.is_leadership):
        raise PermissionError("Only Student Mentors can submit a mentor proposal.")
    if estimated_group_size <= 0:
        raise ValueError("Estimated group size must be positive.")
    if not subject.strip() or not topic.strip():
        raise ValueError("Subject and topic are required.")
    if requested_deadline.strip():
        validate_date_iso(requested_deadline, "requested deadline")
    clean_sections = sorted({s.strip().upper() for s in sections if s.strip()}) or ["All"]

    request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    proposer = ctx.effective_person_id

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO mentoring_requests (
                request_id, academic_year, source, concern_kind, routed_cell,
                originating_person_id, entered_by_person_id, proposer_person_id,
                grade, sections_json, subject, chapter_topic, difficulty,
                attendee_names_json, planned_headcount, need_by_date, preferred_time,
                status, created_at, updated_at
            ) VALUES (?, ?, 'mentor_proposal', 'mentoring', 'student_support', ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, '', 'open', ?, ?)
            """,
            (
                request_id,
                config.academic_year,
                proposer,
                ctx.person_id,
                proposer,
                grade,
                json.dumps(clean_sections),
                subject.strip(),
                topic.strip(),
                rationale.strip(),
                estimated_group_size,
                requested_deadline.strip(),
                now,
                now,
            ),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=proposer,
            action="mentor_proposal_created",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"proposer_person_id": proposer, "grade": grade, "subject": subject},
            summary=f"Mentor proposal for Grade {grade} {subject}: {topic}",
        )
        record_activity(
            conn,
            person_id=proposer,
            action_label="Submitted mentor proposal",
            entity_type="mentoring_request",
            entity_id=request_id,
            link_url=f"/council/mentoring/requests/{request_id}",
            current_state="Open — awaiting Student Support",
        )
        ss_secs = get_active_role_person_ids(conn, config.academic_year, ["student_support_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="mentor_proposal_new",
            event_key=f"mreq_new:{request_id}",
            recipient_person_ids=ss_secs,
            subject=f"Grade {grade} {subject} — new mentor session proposal",
            next_action="Review the proposal and schedule the initial mentoring series.",
            deep_link=f"/council/mentoring/requests/{request_id}",
            due_date=requested_deadline.strip(),
        )
    return request_id


def resolve_or_refer_general_concern(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    request_id: str,
    action: str,
    note: str,
    refer_to_cell: str = "",
) -> None:
    if not ctx.is_leadership:
        raise PermissionError("Only General Secretaries or Leadership can resolve or refer general concerns.")
    req = conn.execute("SELECT * FROM mentoring_requests WHERE request_id = ?", (request_id,)).fetchone()
    if not req:
        raise ValueError("Concern record not found.")
    if not note.strip():
        raise ValueError("A response or referral note is required.")

    now = utc_now_iso()
    with transaction(conn):
        if action == "refer":
            if refer_to_cell not in {"student_support", "academic_resource", "research_insights"}:
                raise ValueError("Target cell must be student_support, academic_resource, or research_insights.")
            conn.execute(
                """
                UPDATE mentoring_requests
                SET routed_cell = ?, referred_to_cell = ?, resolution_note = ?, status = 'referred', updated_at = ?, version = version + 1
                WHERE request_id = ?
                """,
                (refer_to_cell, refer_to_cell, note.strip(), now, request_id),
            )
            role_map = {
                "student_support": ["student_support_sec"],
                "academic_resource": ["resource_sec"],
                "research_insights": ["research_sec"],
            }
            recipients = get_active_role_person_ids(conn, config.academic_year, role_map[refer_to_cell])
            enqueue_mail_events(
                conn,
                config,
                event_type="concern_referred",
                event_key=f"concern_refer:{request_id}:{refer_to_cell}",
                recipient_person_ids=recipients,
                subject=f"Grade {req['grade']} {req['subject']} — general concern referred to {refer_to_cell.replace('_', ' ')}",
                next_action="Review the referred concern and take cell action.",
                deep_link=f"/council/mentoring/requests/{request_id}",
                details_lines=[f"Referral note: {note.strip()}"],
            )
            update_activity_state(
                conn,
                entity_type="mentoring_request",
                entity_id=request_id,
                current_state=f"Referred to {refer_to_cell.replace('_', ' ')}",
                outcome=note.strip(),
            )
        elif action == "resolve":
            conn.execute(
                """
                UPDATE mentoring_requests
                SET status = 'resolved', resolution_note = ?, updated_at = ?, version = version + 1
                WHERE request_id = ?
                """,
                (note.strip(), now, request_id),
            )
            recipients = [req["originating_person_id"]]
            if req["claimed_by_person_id"]:
                recipients.append(req["claimed_by_person_id"])
            enqueue_mail_events(
                conn,
                config,
                event_type="concern_resolved",
                event_key=f"concern_resolved:{request_id}",
                recipient_person_ids=recipients,
                subject=f"Grade {req['grade']} {req['subject']} — general concern resolved",
                next_action="Review the outcome and any required follow-up.",
                deep_link=f"/council/mentoring/requests/{request_id}",
                details_lines=[f"Outcome: {note.strip()}"],
            )
            update_activity_state(
                conn,
                entity_type="mentoring_request",
                entity_id=request_id,
                current_state="Resolved",
                outcome=note.strip(),
            )
        else:
            raise ValueError("Action must be 'resolve' or 'refer'.")

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action=f"concern_{action}",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"action": action, "refer_to_cell": refer_to_cell, "note": note.strip()},
            summary=f"General concern {request_id} {action}",
        )


def claim_mentoring_request(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    request_id: str,
) -> None:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can claim mentoring requests.")
    now = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE mentoring_requests
            SET claimed_by_person_id = ?, claimed_at = ?, status = CASE WHEN status = 'open' THEN 'claimed' ELSE status END,
                updated_at = ?, version = version + 1
            WHERE request_id = ? AND claimed_by_person_id IS NULL
            """,
            (ctx.person_id, now, now, request_id),
        )
        if cur.rowcount == 0:
            row = conn.execute(
                """
                SELECT r.claimed_by_person_id, p.full_name
                FROM mentoring_requests r
                LEFT JOIN persons p ON p.person_id = r.claimed_by_person_id
                WHERE r.request_id = ?
                """,
                (request_id,),
            ).fetchone()
            if not row:
                raise ValueError("Mentoring request not found.")
            owner_name = row["full_name"] or row["claimed_by_person_id"]
            raise ConflictError(f"Request already claimed by {owner_name}.")

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="mentoring_request_claimed",
            entity_type="mentoring_request",
            entity_id=request_id,
            changed_fields={"claimed_by_person_id": ctx.person_id},
            summary=f"Claimed mentoring request {request_id}",
        )
        update_activity_state(
            conn,
            entity_type="mentoring_request",
            entity_id=request_id,
            current_state="Claimed by Student Support",
        )


def _check_meeting_conflicts(
    conn: sqlite3.Connection,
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


def create_mentoring_series(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    request_ids: list[str],
    assigned_mentor_id: str,
    meetings: list[dict[str, Any]],
    verbal_approval_confirmed: bool,
    verbal_approval_by: str = "",
) -> str:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can book mentoring series.")
    if not request_ids:
        raise ValueError("Select at least one mentoring request to schedule.")
    if len(meetings) < 2 or len(meetings) > 3:
        raise ValueError("Initial booking requires 2 or 3 sessions; use Add session afterwards to extend to 4, 5, or more.")
    if not verbal_approval_confirmed:
        raise ValueError("Confirm verbal senior scheduling approval before sending the series.")

    mentor_row = conn.execute(
        """
        SELECT p.person_id, p.full_name, p.is_active
        FROM persons p
        JOIN role_assignments ra ON ra.person_id = p.person_id
        WHERE p.person_id = ? AND ra.academic_year = ? AND ra.role_code = 'mentor' AND ra.is_active = 1 AND p.is_active = 1
        """,
        (assigned_mentor_id, config.academic_year),
    ).fetchone()
    if not mentor_row:
        raise ValueError("Selected mentor is not an active mentor in the current academic year.")

    placeholders = ",".join("?" for _ in request_ids)
    req_rows = conn.execute(
        f"SELECT * FROM mentoring_requests WHERE request_id IN ({placeholders})",
        tuple(request_ids),
    ).fetchall()
    if len(req_rows) != len(set(request_ids)):
        raise ValueError("One or more selected requests do not exist.")

    # Ensure no request is already linked to another series
    already_linked = conn.execute(
        f"SELECT request_id, series_id FROM mentoring_series_requests WHERE request_id IN ({placeholders})",
        tuple(request_ids),
    ).fetchall()
    if already_linked:
        raise ConflictError(f"Request {already_linked[0]['request_id']} is already linked to series {already_linked[0]['series_id']}.")

    # Validate ALL meeting dates/slots/venues before committing ANY row
    _check_meeting_conflicts(conn, assigned_mentor_id=assigned_mentor_id, meetings=meetings)

    # Aggregate request metadata while preserving individual requests in mentoring_series_requests
    primary = req_rows[0]
    all_sections: list[str] = []
    all_attendees: list[str] = []
    total_headcount = 0
    proposer_id = None
    concerned_recipients: list[str] = []

    for r in req_rows:
        for s in json.loads(r["sections_json"] or "[]"):
            if s not in all_sections:
                all_sections.append(s)
        for name in json.loads(r["attendee_names_json"] or "[]"):
            if name not in all_attendees:
                all_attendees.append(name)
        total_headcount += int(r["planned_headcount"] or 0)
        if r["proposer_person_id"] and not proposer_id:
            proposer_id = r["proposer_person_id"]
        concerned_recipients.append(r["originating_person_id"])

    series_id = f"SER-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    sorted_meetings = sorted(meetings, key=lambda m: (m["meeting_date"], m["slot"]))

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO mentoring_series (
                series_id, academic_year, subject, topic, grade, sections_json,
                proposer_person_id, assigned_mentor_id, created_by_person_id,
                planned_headcount, attendee_names_json, verbal_approval_confirmed,
                verbal_approval_by, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'active', ?, ?)
            """,
            (
                series_id,
                config.academic_year,
                primary["subject"],
                primary["chapter_topic"],
                primary["grade"],
                json.dumps(all_sections),
                proposer_id,
                assigned_mentor_id,
                ctx.person_id,
                total_headcount,
                json.dumps(all_attendees),
                verbal_approval_by.strip() or "Verbal senior approval confirmed",
                now,
                now,
            ),
        )

        for r in req_rows:
            conn.execute(
                """
                INSERT INTO mentoring_series_requests (series_id, request_id, linked_at, linked_by_person_id)
                VALUES (?, ?, ?, ?)
                """,
                (series_id, r["request_id"], now, ctx.person_id),
            )
            conn.execute(
                """
                UPDATE mentoring_requests
                SET status = 'scheduled', claimed_by_person_id = COALESCE(claimed_by_person_id, ?),
                    claimed_at = CASE WHEN claimed_at = '' THEN ? ELSE claimed_at END,
                    updated_at = ?, version = version + 1
                WHERE request_id = ?
                """,
                (ctx.person_id, now, now, r["request_id"]),
            )
            update_activity_state(
                conn,
                entity_type="mentoring_request",
                entity_id=r["request_id"],
                current_state=f"Scheduled in series {series_id}",
            )

        date_lines: list[str] = []
        for idx, m in enumerate(sorted_meetings, start=1):
            meeting_id = f"MTG-{uuid.uuid4().hex[:8].upper()}"
            slot = m["slot"]
            tlabel = (m.get("time_label") or "").strip() or DEFAULT_SLOT_TIMES.get(slot, "")
            venue = m["venue"].strip()
            conn.execute(
                """
                INSERT INTO mentoring_meetings (
                    meeting_id, series_id, session_number, meeting_date, slot,
                    time_label, venue, assigned_mentor_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?)
                """,
                (meeting_id, series_id, idx, m["meeting_date"], slot, tlabel, venue, assigned_mentor_id, now, now),
            )
            date_lines.append(f"Session {idx}: {m['meeting_date']} • {slot} ({tlabel}) • {venue}")

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="mentoring_series_created",
            entity_type="mentoring_series",
            entity_id=series_id,
            changed_fields={"request_ids": request_ids, "assigned_mentor_id": assigned_mentor_id, "meeting_count": len(sorted_meetings)},
            summary=f"Scheduled {len(sorted_meetings)} sessions in {series_id}",
        )
        record_activity(
            conn,
            person_id=assigned_mentor_id,
            action_label=f"Assigned mentoring series ({len(sorted_meetings)} sessions)",
            entity_type="mentoring_series",
            entity_id=series_id,
            link_url=f"/council/mentoring/series/{series_id}",
            current_state=f"0 of {len(sorted_meetings)} done",
        )

        # Recipients: assigned mentor, distinct proposer if different, and concerned reps
        recipients = [assigned_mentor_id]
        if proposer_id and proposer_id != assigned_mentor_id:
            recipients.append(proposer_id)
        recipients.extend(concerned_recipients)
        recipients.extend(_concerned_rep_ids_for_series(conn, series_id, config.academic_year))

        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_series_scheduled",
            event_key=f"series_scheduled:{series_id}",
            recipient_person_ids=recipients,
            subject=f"Grade {primary['grade']} {primary['subject']} — mentoring schedule ({len(sorted_meetings)} sessions)",
            next_action="Prepare for the scheduled sessions; representatives should inform classmates.",
            deep_link=f"/council/mentoring/series/{series_id}",
            due_date=sorted_meetings[0]["meeting_date"],
            details_lines=date_lines,
        )
    return series_id


def link_request_to_series(conn: sqlite3.Connection, ctx: UserContext, series_id: str, request_id: str) -> None:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can link requests.")
    series = conn.execute("SELECT * FROM mentoring_series WHERE series_id = ?", (series_id,)).fetchone()
    req = conn.execute("SELECT * FROM mentoring_requests WHERE request_id = ?", (request_id,)).fetchone()
    if not series or not req:
        raise ValueError("Series or request not found.")
    existing = conn.execute("SELECT series_id FROM mentoring_series_requests WHERE request_id = ?", (request_id,)).fetchone()
    if existing:
        raise ConflictError(f"Request {request_id} is already linked to {existing['series_id']}.")

    now = utc_now_iso()
    sections = json.loads(series["sections_json"] or "[]")
    for s in json.loads(req["sections_json"] or "[]"):
        if s not in sections:
            sections.append(s)
    attendees = json.loads(series["attendee_names_json"] or "[]")
    for n in json.loads(req["attendee_names_json"] or "[]"):
        if n not in attendees:
            attendees.append(n)
    headcount = int(series["planned_headcount"] or 0) + int(req["planned_headcount"] or 0)

    with transaction(conn):
        conn.execute(
            "INSERT INTO mentoring_series_requests (series_id, request_id, linked_at, linked_by_person_id) VALUES (?, ?, ?, ?)",
            (series_id, request_id, now, ctx.person_id),
        )
        conn.execute(
            """
            UPDATE mentoring_series
            SET sections_json = ?, attendee_names_json = ?, planned_headcount = ?, updated_at = ?
            WHERE series_id = ?
            """,
            (json.dumps(sections), json.dumps(attendees), headcount, now, series_id),
        )
        conn.execute(
            "UPDATE mentoring_requests SET status = 'scheduled', updated_at = ?, version = version + 1 WHERE request_id = ?",
            (now, request_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="series_request_linked",
            entity_type="mentoring_series",
            entity_id=series_id,
            changed_fields={"request_id": request_id},
            summary=f"Linked request {request_id} to series {series_id}",
        )


def unlink_request_from_series(conn: sqlite3.Connection, ctx: UserContext, series_id: str, request_id: str) -> None:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can separate linked requests.")
    count_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM mentoring_series_requests WHERE series_id = ?",
        (series_id,),
    ).fetchone()
    if not count_row or int(count_row["cnt"]) <= 1:
        raise ValueError("Cannot separate the sole request linked to a series.")

    now = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            "DELETE FROM mentoring_series_requests WHERE series_id = ? AND request_id = ?",
            (series_id, request_id),
        )
        if cur.rowcount == 0:
            raise ValueError("Link not found.")
        conn.execute(
            "UPDATE mentoring_requests SET status = 'claimed', updated_at = ?, version = version + 1 WHERE request_id = ?",
            (now, request_id),
        )
        # Recompute aggregate series planned attendees from remaining linked requests
        rem = conn.execute(
            """
            SELECT r.sections_json, r.attendee_names_json, r.planned_headcount
            FROM mentoring_series_requests sr
            JOIN mentoring_requests r ON r.request_id = sr.request_id
            WHERE sr.series_id = ?
            """,
            (series_id,),
        ).fetchall()
        sections: list[str] = []
        attendees: list[str] = []
        headcount = 0
        for r in rem:
            for s in json.loads(r["sections_json"] or "[]"):
                if s not in sections:
                    sections.append(s)
            for n in json.loads(r["attendee_names_json"] or "[]"):
                if n not in attendees:
                    attendees.append(n)
            headcount += int(r["planned_headcount"] or 0)
        conn.execute(
            "UPDATE mentoring_series SET sections_json = ?, attendee_names_json = ?, planned_headcount = ?, updated_at = ? WHERE series_id = ?",
            (json.dumps(sections), json.dumps(attendees), headcount, now, series_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="series_request_unlinked",
            entity_type="mentoring_series",
            entity_id=series_id,
            changed_fields={"request_id": request_id},
            summary=f"Separated request {request_id} from series {series_id}",
        )


def add_sessions_to_series(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    series_id: str,
    new_meetings: list[dict[str, Any]],
) -> list[str]:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can extend a series.")
    if not new_meetings:
        raise ValueError("Provide at least one session to add.")

    series = conn.execute("SELECT * FROM mentoring_series WHERE series_id = ?", (series_id,)).fetchone()
    if not series:
        raise ValueError("Mentoring series not found.")
    if series["status"] == "cancelled":
        raise ValueError("Cannot extend a cancelled series.")

    _check_meeting_conflicts(conn, assigned_mentor_id=series["assigned_mentor_id"], meetings=new_meetings)

    max_row = conn.execute(
        "SELECT COALESCE(MAX(session_number), 0) AS max_num FROM mentoring_meetings WHERE series_id = ?",
        (series_id,),
    ).fetchone()
    next_num = int(max_row["max_num"]) + 1
    now = utc_now_iso()
    sorted_new = sorted(new_meetings, key=lambda m: (m["meeting_date"], m["slot"]))
    added_ids: list[str] = []
    added_lines: list[str] = []

    with transaction(conn):
        for offset, m in enumerate(sorted_new):
            snum = next_num + offset
            meeting_id = f"MTG-{uuid.uuid4().hex[:8].upper()}"
            slot = m["slot"]
            tlabel = (m.get("time_label") or "").strip() or DEFAULT_SLOT_TIMES.get(slot, "")
            venue = m["venue"].strip()
            conn.execute(
                """
                INSERT INTO mentoring_meetings (
                    meeting_id, series_id, session_number, meeting_date, slot,
                    time_label, venue, assigned_mentor_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?)
                """,
                (meeting_id, series_id, snum, m["meeting_date"], slot, tlabel, venue, series["assigned_mentor_id"], now, now),
            )
            added_ids.append(meeting_id)
            added_lines.append(f"Added Session {snum}: {m['meeting_date']} • {slot} ({tlabel}) • {venue}")

        # Keep series and linked requests active while meetings are pending
        conn.execute("UPDATE mentoring_series SET status = 'active', updated_at = ? WHERE series_id = ?", (now, series_id))
        conn.execute(
            """
            UPDATE mentoring_requests SET status = 'scheduled', updated_at = ?
            WHERE request_id IN (SELECT request_id FROM mentoring_series_requests WHERE series_id = ?)
            """,
            (now, series_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="mentoring_series_extended",
            entity_type="mentoring_series",
            entity_id=series_id,
            changed_fields={"added_meeting_ids": added_ids},
            summary=f"Extended series {series_id} with {len(added_ids)} session(s)",
        )
        recipients = [series["assigned_mentor_id"]]
        if series["proposer_person_id"]:
            recipients.append(series["proposer_person_id"])
        recipients.extend(_concerned_rep_ids_for_series(conn, series_id, config.academic_year))

        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_series_extended",
            event_key=f"series_extended:{series_id}:{uuid.uuid4().hex[:8]}",
            recipient_person_ids=recipients,
            subject=f"Grade {series['grade']} {series['subject']} — series extended ({len(added_ids)} added session(s))",
            next_action="Check the newly added mentoring dates; representatives should inform classmates.",
            deep_link=f"/council/mentoring/series/{series_id}",
            due_date=sorted_new[0]["meeting_date"],
            details_lines=added_lines,
        )
    return added_ids


def report_meeting_clash(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    meeting_id: str,
    reason: str,
) -> None:
    mtg = conn.execute(
        """
        SELECT m.*, s.grade, s.subject, s.created_by_person_id
        FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        WHERE m.meeting_id = ?
        """,
        (meeting_id,),
    ).fetchone()
    if not mtg:
        raise ValueError("Meeting not found.")
    if mtg["assigned_mentor_id"] != ctx.effective_person_id and not ctx.is_leadership:
        raise PermissionError("Only the assigned mentor can report a clash on this meeting.")
    if mtg["status"] in {"done", "cancelled"}:
        raise ValueError("Cannot report a clash on a completed or cancelled meeting.")
    if not reason.strip():
        raise ValueError("Provide a reason for the clash.")

    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE mentoring_meetings
            SET status = 'clash_reported', clash_reason = ?, clash_reported_by = ?, updated_at = ?, version = version + 1
            WHERE meeting_id = ?
            """,
            (reason.strip(), ctx.effective_person_id, now, meeting_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="meeting_clash_reported",
            entity_type="mentoring_meeting",
            entity_id=meeting_id,
            changed_fields={"reason": reason.strip()},
            summary=f"Clash reported for meeting {meeting_id}",
        )
        recipients = [mtg["created_by_person_id"]] if mtg["created_by_person_id"] else []
        recipients.extend(get_active_role_person_ids(conn, config.academic_year, ["student_support_sec"]))
        enqueue_mail_events(
            conn,
            config,
            event_type="meeting_clash",
            event_key=f"clash:{meeting_id}:{now}",
            recipient_person_ids=recipients,
            subject=f"Grade {mtg['grade']} {mtg['subject']} — clash reported for {mtg['meeting_date']}",
            next_action="Reschedule or reassign the affected meeting.",
            deep_link=f"/council/mentoring/series/{mtg['series_id']}",
            due_date=mtg["meeting_date"],
            details_lines=[f"Session {mtg['session_number']} ({mtg['slot']}): {reason.strip()}"],
        )


def edit_meeting(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    meeting_id: str,
    new_date: str | None = None,
    new_slot: str | None = None,
    new_venue: str | None = None,
    new_time_label: str | None = None,
    new_mentor_id: str | None = None,
    cancel: bool = False,
    reason: str = "",
) -> None:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only Student Support secretaries or Leadership can modify or cancel a scheduled meeting.")
    mtg = conn.execute(
        """
        SELECT m.*, s.grade, s.subject, s.proposer_person_id
        FROM mentoring_meetings m
        JOIN mentoring_series s ON s.series_id = m.series_id
        WHERE m.meeting_id = ?
        """,
        (meeting_id,),
    ).fetchone()
    if not mtg:
        raise ValueError("Meeting not found.")
    if mtg["status"] == "done":
        raise ValueError("Completed meetings cannot be modified; completed history remains intact.")
    if mtg["status"] == "cancelled":
        raise ValueError("Cancelled meetings cannot be edited.")

    now = utc_now_iso()
    old_vals = {
        "meeting_date": mtg["meeting_date"],
        "slot": mtg["slot"],
        "venue": mtg["venue"],
        "assigned_mentor_id": mtg["assigned_mentor_id"],
        "status": mtg["status"],
    }

    if cancel:
        with transaction(conn):
            conn.execute(
                """
                UPDATE mentoring_meetings
                SET status = 'cancelled', updated_at = ?, version = version + 1
                WHERE meeting_id = ?
                """,
                (now, meeting_id),
            )
            conn.execute(
                """
                INSERT INTO mentoring_meeting_changes (meeting_id, changed_at, changed_by_person_id, change_type, old_values_json, new_values_json, reason)
                VALUES (?, ?, ?, 'cancelled', ?, ?, ?)
                """,
                (meeting_id, now, ctx.person_id, json.dumps(old_vals), json.dumps({"status": "cancelled"}), reason.strip()),
            )
            _refresh_series_completion_state(conn, mtg["series_id"], now)
            record_audit(
                conn,
                actor_person_id=ctx.person_id,
                action="meeting_cancelled",
                entity_type="mentoring_meeting",
                entity_id=meeting_id,
                changed_fields={"reason": reason.strip()},
                summary=f"Cancelled meeting {meeting_id}",
            )
            recipients = [mtg["assigned_mentor_id"]]
            if mtg["proposer_person_id"]:
                recipients.append(mtg["proposer_person_id"])
            recipients.extend(_concerned_rep_ids_for_series(conn, mtg["series_id"], config.academic_year))
            enqueue_mail_events(
                conn,
                config,
                event_type="meeting_cancelled",
                event_key=f"mtg_cancel:{meeting_id}",
                recipient_person_ids=recipients,
                subject=f"Grade {mtg['grade']} {mtg['subject']} — session {mtg['session_number']} cancelled",
                next_action="Note the cancelled date; remaining series dates stay unchanged unless rescheduled.",
                deep_link=f"/council/mentoring/series/{mtg['series_id']}",
                details_lines=[f"Cancelled session: {mtg['meeting_date']} • {mtg['slot']} • {mtg['venue']}", f"Reason: {reason.strip() or 'Updated by Student Support'}"],
            )
        return

    target_date = (new_date or mtg["meeting_date"]).strip()
    target_slot = (new_slot or mtg["slot"]).strip()
    target_venue = (new_venue or mtg["venue"]).strip()
    target_time = (new_time_label if new_time_label is not None else mtg["time_label"]).strip() or DEFAULT_SLOT_TIMES.get(target_slot, "")
    target_mentor = (new_mentor_id or mtg["assigned_mentor_id"]).strip()

    _check_meeting_conflicts(
        conn,
        assigned_mentor_id=target_mentor,
        meetings=[{"meeting_date": target_date, "slot": target_slot, "venue": target_venue}],
        exclude_meeting_id=meeting_id,
    )

    change_type = "reassigned" if target_mentor != mtg["assigned_mentor_id"] else "rescheduled"
    new_vals = {
        "meeting_date": target_date,
        "slot": target_slot,
        "venue": target_venue,
        "assigned_mentor_id": target_mentor,
        "status": "scheduled",
    }

    with transaction(conn):
        conn.execute(
            """
            UPDATE mentoring_meetings
            SET meeting_date = ?, slot = ?, time_label = ?, venue = ?, assigned_mentor_id = ?,
                status = 'scheduled', clash_reason = '', updated_at = ?, version = version + 1
            WHERE meeting_id = ?
            """,
            (target_date, target_slot, target_time, target_venue, target_mentor, now, meeting_id),
        )
        conn.execute(
            """
            INSERT INTO mentoring_meeting_changes (meeting_id, changed_at, changed_by_person_id, change_type, old_values_json, new_values_json, reason)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (meeting_id, now, ctx.person_id, change_type, json.dumps(old_vals), json.dumps(new_vals), reason.strip()),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action=f"meeting_{change_type}",
            entity_type="mentoring_meeting",
            entity_id=meeting_id,
            changed_fields={"old": old_vals, "new": new_vals, "reason": reason.strip()},
            summary=f"{change_type.title()} meeting {meeting_id} to {target_date} {target_slot}",
        )
        recipients = [mtg["assigned_mentor_id"], target_mentor]  # includes both old and new mentors on replacement
        if mtg["proposer_person_id"]:
            recipients.append(mtg["proposer_person_id"])
        recipients.extend(_concerned_rep_ids_for_series(conn, mtg["series_id"], config.academic_year))

        enqueue_mail_events(
            conn,
            config,
            event_type=f"meeting_{change_type}",
            event_key=f"mtg_edit:{meeting_id}:{now}:{target_date}:{target_slot}:{target_mentor}",
            recipient_person_ids=recipients,
            subject=f"Grade {mtg['grade']} {mtg['subject']} — session {mtg['session_number']} {change_type}",
            next_action="Update your calendar for the changed session.",
            deep_link=f"/council/mentoring/series/{mtg['series_id']}",
            due_date=target_date,
            details_lines=[
                f"Previous: {mtg['meeting_date']} • {mtg['slot']} • {mtg['venue']}",
                f"Updated: {target_date} • {target_slot} ({target_time}) • {target_venue}",
            ],
        )


def _refresh_series_completion_state(conn: sqlite3.Connection, series_id: str, now: str) -> None:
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

    conn.execute("UPDATE mentoring_series SET status = ?, updated_at = ? WHERE series_id = ?", (new_series_status, now, series_id))
    conn.execute(
        """
        UPDATE mentoring_requests SET status = ?, updated_at = ?
        WHERE request_id IN (SELECT request_id FROM mentoring_series_requests WHERE series_id = ?)
        """,
        (new_req_status, now, series_id),
    )


def mark_meeting_done(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    meeting_id: str,
) -> list[str]:
    if not (ctx.has_effective_role("student_support_sec") or ctx.is_leadership):
        raise PermissionError("Only the responsible Student Support secretary (or Leadership) can mark a mentoring session Done.")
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
            if not rep_row:
                # Fallback to grade rep or originating requester of linked request
                rep_row = conn.execute(
                    """
                    SELECT ra.person_id
                    FROM role_assignments ra
                    JOIN persons p ON p.person_id = ra.person_id
                    WHERE ra.academic_year = ? AND ra.is_active = 1 AND p.is_active = 1
                      AND ra.role_code = 'grade_rep' AND ra.grade = ?
                    LIMIT 1
                    """,
                    (config.academic_year, mtg["grade"]),
                ).fetchone()
            rep_pid = rep_row["person_id"] if rep_row else None
            if rep_pid:
                rep_ids.append(rep_pid)

            task_id = f"FBK-{uuid.uuid4().hex[:8].upper()}"
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO mentoring_feedback_tasks (
                    task_id, meeting_id, series_id, grade, section, rep_person_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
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
                        link_url=f"/council/mentoring/feedback/{task_id}",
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
            link_url=f"/council/mentoring/series/{mtg['series_id']}",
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
            deep_link=f"/council/mentoring/series/{mtg['series_id']}",
        )
        for tid, sec in zip(feedback_task_ids, sections):
            # Individual feedback link per participating class rep
            task_row = conn.execute("SELECT rep_person_id FROM mentoring_feedback_tasks WHERE task_id = ?", (tid,)).fetchone()
            if task_row and task_row["rep_person_id"]:
                enqueue_mail_events(
                    conn,
                    config,
                    event_type="mentoring_feedback_task",
                    event_key=f"mtg_done_fbk:{meeting_id}:{sec}",
                    recipient_person_ids=[task_row["rep_person_id"]],
                    subject=f"Grade {mtg['grade']}-{sec} {mtg['subject']} — collect attendee feedback",
                    next_action="Record actual attendance and the five attendee feedback responses.",
                    deep_link=f"/council/mentoring/feedback/{tid}",
                )
    return feedback_task_ids


def submit_section_feedback(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    task_id: str,
    actual_attended_count: int,
    actual_answered_count: int,
    q1_alone_count: int,
    q1_little_help_count: int,
    q1_showing_count: int,
    q2_explanation_notes: str,
    q3_qa_outcome: str,
    q3_notes: str,
    q4_activity_notes: str,
    q5_keep_change_notes: str,
) -> None:
    task = conn.execute(
        """
        SELECT f.*, s.subject, s.created_by_person_id
        FROM mentoring_feedback_tasks f
        JOIN mentoring_series s ON s.series_id = f.series_id
        WHERE f.task_id = ?
        """,
        (task_id,),
    ).fetchone()
    if not task:
        raise ValueError("Feedback task not found.")

    authorised = (
        ctx.is_leadership
        or ctx.has_effective_role("student_support_sec")
        or task["rep_person_id"] == ctx.effective_person_id
        or (int(task["grade"]), task["section"]) in ctx.section_scopes()
        or int(task["grade"]) in ctx.grade_scopes()
    )
    if not authorised:
        raise PermissionError("You are not authorised to submit feedback for this section.")

    if actual_attended_count < 0 or actual_answered_count < 0:
        raise ValueError("Attendance and response counts cannot be negative.")
    if actual_answered_count > actual_attended_count:
        raise ValueError("Actual answered count cannot exceed actual attended count.")
    if (q1_alone_count + q1_little_help_count + q1_showing_count) > actual_answered_count:
        raise ValueError("Question 1 response counts cannot exceed total respondents.")
    if q3_qa_outcome not in {"cleared_up", "partly_helped", "left_unclear", "no_questions"}:
        raise ValueError("Invalid Question 3 outcome.")

    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE mentoring_feedback_tasks
            SET status = 'submitted', actual_attended_count = ?, actual_answered_count = ?,
                q1_alone_count = ?, q1_little_help_count = ?, q1_showing_count = ?,
                q2_explanation_notes = ?, q3_qa_outcome = ?, q3_notes = ?,
                q4_activity_notes = ?, q5_keep_change_notes = ?,
                submitted_at = ?, submitted_by_person_id = ?
            WHERE task_id = ?
            """,
            (
                actual_attended_count,
                actual_answered_count,
                q1_alone_count,
                q1_little_help_count,
                q1_showing_count,
                q2_explanation_notes.strip(),
                q3_qa_outcome,
                q3_notes.strip(),
                q4_activity_notes.strip(),
                q5_keep_change_notes.strip(),
                now,
                ctx.person_id,
                task_id,
            ),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="section_feedback_submitted",
            entity_type="mentoring_feedback",
            entity_id=task_id,
            changed_fields={"actual_attended_count": actual_attended_count, "actual_answered_count": actual_answered_count},
            summary=f"Submitted feedback for Grade {task['grade']}-{task['section']}",
        )
        update_activity_state(
            conn,
            entity_type="mentoring_feedback",
            entity_id=task_id,
            current_state="Submitted",
            outcome=f"{actual_attended_count} attended, {actual_answered_count} answered",
        )
        recipients = [task["created_by_person_id"]] if task["created_by_person_id"] else []
        recipients.extend(get_active_role_person_ids(conn, config.academic_year, ["student_support_sec"]))
        enqueue_mail_events(
            conn,
            config,
            event_type="mentoring_feedback_submitted",
            event_key=f"fbk_sub:{task_id}",
            recipient_person_ids=recipients,
            subject=f"Grade {task['grade']}-{task['section']} {task['subject']} — section feedback submitted",
            next_action="Review section feedback summary in Student Support.",
            deep_link=f"/council/mentoring/series/{task['series_id']}",
            details_lines=[f"Attended: {actual_attended_count} • Answered: {actual_answered_count}"],
        )


def list_mentor_weekly_meetings(
    conn: sqlite3.Connection,
    *,
    mentor_person_id: str | None,
    week_start: date,
    week_end: date,
) -> list[dict[str, Any]]:
    if mentor_person_id:
        rows = conn.execute(
            """
            SELECT m.*, s.subject, s.topic, s.grade, s.sections_json,
                   p.full_name AS mentor_name,
                   (SELECT COUNT(*) FROM mentoring_meetings m2 WHERE m2.series_id = m.series_id AND m2.status != 'cancelled') AS active_total,
                   (SELECT COUNT(*) FROM mentoring_meetings m3 WHERE m3.series_id = m.series_id AND m3.status = 'done') AS done_total
            FROM mentoring_meetings m
            JOIN mentoring_series s ON s.series_id = m.series_id
            JOIN persons p ON p.person_id = m.assigned_mentor_id
            WHERE m.assigned_mentor_id = ?
              AND m.meeting_date BETWEEN ? AND ?
              AND m.status != 'cancelled'
            ORDER BY m.meeting_date ASC, m.slot ASC
            """,
            (mentor_person_id, week_start.isoformat(), week_end.isoformat()),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT m.*, s.subject, s.topic, s.grade, s.sections_json,
                   p.full_name AS mentor_name,
                   (SELECT COUNT(*) FROM mentoring_meetings m2 WHERE m2.series_id = m.series_id AND m2.status != 'cancelled') AS active_total,
                   (SELECT COUNT(*) FROM mentoring_meetings m3 WHERE m3.series_id = m.series_id AND m3.status = 'done') AS done_total
            FROM mentoring_meetings m
            JOIN mentoring_series s ON s.series_id = m.series_id
            JOIN persons p ON p.person_id = m.assigned_mentor_id
            WHERE m.meeting_date BETWEEN ? AND ?
              AND m.status != 'cancelled'
            ORDER BY m.meeting_date ASC, m.slot ASC
            """,
            (week_start.isoformat(), week_end.isoformat()),
        ).fetchall()

    today_iso = now_ist().date().isoformat()
    result: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["sections"] = json.loads(d["sections_json"] or "[]")
        d["awaiting_confirmation"] = d["status"] == "scheduled" and d["meeting_date"] <= today_iso
        result.append(d)
    return result
