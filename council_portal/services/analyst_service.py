"""Classroom observation scheduling."""

from __future__ import annotations

from council_portal.config import (
    DEFAULT_SLOT_TIMES,
    DEFAULT_VENUES,
    DEFAULT_SECTIONS,
    TIMETABLE_SLOTS,
    JUNIOR_GRADES,
    PortalConfig,
)
from council_portal.db import DbConnection, transaction, utc_now_iso
import uuid

from council_portal.domain import (
    validate_date_iso,
    validate_school_day,
    validate_slot,
)
from council_portal.services.auth_service import UserContext, record_activity, record_audit
from council_portal.services.mail_service import enqueue_mail_events
from council_portal.services.mentoring_service import ConflictError


def schedule_observation_visit(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    analyst_person_id: str,
    visit_date: str,
    slot: str,
    classroom: str,
    grade: int,
    section: str,
    subject: str,
    time_label: str = "",
) -> str:
    if not (ctx.has_role("research_sec") or ctx.is_senior):
        raise PermissionError(
            "Only Research and Insights secretaries or admins can schedule classroom observations."
        )
    d = validate_date_iso(visit_date, "visit date")
    validate_school_day(d)
    slot = validate_slot(slot)
    if (
        grade not in JUNIOR_GRADES
        or slot not in TIMETABLE_SLOTS[1:-1]
        or classroom not in DEFAULT_VENUES
        or not subject.strip()
        or section not in DEFAULT_SECTIONS
    ):
        raise ValueError("Venue, section, and subject are required.")

    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute("SELECT pg_advisory_xact_lock(19484219)")
        analyst = conn.execute(
            """
            SELECT p.person_id, p.full_name FROM persons p
            JOIN role_assignments ra ON ra.person_id = p.person_id
            WHERE p.person_id = ? AND ra.academic_year = ? AND ra.grade > ? AND ra.grade <= 12 AND ra.role_code = 'analyst' AND ra.is_active = 1 AND p.is_active = 1
            """,
            (analyst_person_id, config.academic_year, grade),
        ).fetchone()
        if not analyst:
            raise ValueError("Selected person is not an active Academic Analyst.")

        busy_obs = conn.execute(
            "SELECT visit_id FROM observation_visits WHERE analyst_person_id = ? AND visit_date = ? AND slot = ? AND status != 'cancelled'",
            (analyst_person_id, d.isoformat(), slot),
        ).fetchone()
        if busy_obs:
            raise ConflictError(
                f"Analyst already has an observation visit scheduled on {d.isoformat()} ({slot})."
            )

        busy_mtg = conn.execute(
            "SELECT meeting_id FROM mentoring_meetings WHERE assigned_mentor_id = ? AND meeting_date = ? AND slot = ? AND status IN ('scheduled', 'clash_reported')",
            (analyst_person_id, d.isoformat(), slot),
        ).fetchone()
        if busy_mtg:
            raise ConflictError(
                f"Analyst is also a mentor with a scheduled mentoring meeting on {d.isoformat()} ({slot})."
            )

        visit_id = f"OBS-{uuid.uuid4().hex[:8].upper()}"
        now = utc_now_iso()
        tlabel = time_label.strip() or DEFAULT_SLOT_TIMES.get(slot, "")
        sec = section.strip().upper()

        conn.execute(
            """
            INSERT INTO observation_visits (
                visit_id, academic_year, analyst_person_id, scheduled_by_person_id,
                visit_date, slot, time_label, classroom, grade, section, subject,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?)
            """,
            (
                visit_id,
                config.academic_year,
                analyst_person_id,
                ctx.person_id,
                d.isoformat(),
                slot,
                tlabel,
                classroom.strip(),
                grade,
                sec,
                subject.strip(),
                now,
                now,
            ),
        )
        record_activity(
            conn,
            person_id=analyst_person_id,
            action_label=f"Scheduled observation: Grade {grade}-{sec} {subject}",
            entity_type="observation_visit",
            entity_id=visit_id,
            link_url="/council/analyst",
            current_state=f"Scheduled • {d.isoformat()} {slot}",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="observation_scheduled",
            entity_type="observation_visit",
            entity_id=visit_id,
            changed_fields={
                "analyst_person_id": analyst_person_id,
                "visit_date": d.isoformat(),
                "slot": slot,
            },
            summary=f"Scheduled observation {visit_id} for Grade {grade}-{sec} {subject}",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="observation_scheduled",
            event_key=f"obs_sched:{visit_id}",
            recipient_person_ids=[analyst_person_id],
            subject=f"Grade {grade}-{sec} {subject} — classroom observation scheduled",
            next_action="Observe quietly during the scheduled lesson and submit your observation report afterwards.",
            deep_link="/council/analyst",
            due_date=d.isoformat(),
            details_lines=[f"When: {d.isoformat()} • {slot} ({tlabel})", f"Venue: {classroom.strip()}"],
        )
    return visit_id
