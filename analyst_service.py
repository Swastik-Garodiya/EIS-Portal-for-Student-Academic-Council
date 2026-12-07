"""Academic analyst induction (AA-01..AA-12), fieldwork observations, and multi-visit reports."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any

from council_portal.config import DEFAULT_SLOT_TIMES, IST, PortalConfig
from council_portal.db import transaction, utc_now_iso
from council_portal.domain import (
    count_words,
    is_after_cutoff,
    now_ist,
    validate_date_iso,
    validate_school_day,
    validate_slot,
)
from council_portal.services.auth_service import UserContext, record_activity, record_audit, update_activity_state
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.services.mentoring_service import ConflictError


class CutoffError(Exception):
    """Raised when an induction submission arrives at or after the Asia/Kolkata cutoff."""


def assign_induction_case(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    case_id: str,
    analyst_person_id: str,
) -> str:
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research and Insights secretaries or Leadership can assign induction cases.")

    case = conn.execute("SELECT * FROM induction_cases WHERE case_id = ?", (case_id,)).fetchone()
    if not case:
        raise ValueError(f"Induction case {case_id} not found.")

    analyst = conn.execute(
        """
        SELECT p.person_id, p.full_name, ra.grade
        FROM persons p
        JOIN role_assignments ra ON ra.person_id = p.person_id
        WHERE p.person_id = ? AND ra.academic_year = ? AND ra.role_code = 'analyst' AND ra.is_active = 1 AND p.is_active = 1
        """,
        (analyst_person_id, config.academic_year),
    ).fetchone()
    if not analyst:
        raise ValueError("Selected person is not an active Academic Analyst.")
    if analyst["grade"] is not None and int(analyst["grade"]) != int(case["analyst_grade"]):
        raise ValueError(
            f"Grade mismatch: {case_id} is written for a Grade {case['analyst_grade']} analyst, "
            f"but {analyst['full_name']} is Grade {analyst['grade']}."
        )

    existing_case = conn.execute(
        "SELECT induction_assignment_id, status FROM induction_assignments WHERE case_id = ?",
        (case_id,),
    ).fetchone()
    if existing_case:
        raise ConflictError(f"Case {case_id} is already assigned ({existing_case['induction_assignment_id']}).")

    existing_analyst = conn.execute(
        "SELECT induction_assignment_id, case_id FROM induction_assignments WHERE analyst_person_id = ?",
        (analyst_person_id,),
    ).fetchone()
    if existing_analyst:
        raise ConflictError(f"Analyst already has assigned case {existing_analyst['case_id']}.")

    frozen_case = {
        "case_id": case["case_id"],
        "batch_title": case["batch_title"],
        "analyst_grade": case["analyst_grade"],
        "classroom_grade": case["classroom_grade"],
        "subject": case["subject"],
        "title": case["title"],
        "visits": json.loads(case["visits_json"]),
        "questions": json.loads(case["questions_json"]),
        "instructions": case["instructions"],
        "release_date": case["release_date"],
        "due_date": case["due_date"],
        "cutoff_iso": case["cutoff_iso"],
        "max_words_per_answer": case["max_words_per_answer"],
        "case_version": case["case_version"],
    }

    assignment_id = f"IND-{case_id}"
    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO induction_assignments (
                induction_assignment_id, case_id, analyst_person_id, assigned_by_person_id,
                frozen_case_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'assigned', ?, ?)
            """,
            (assignment_id, case_id, analyst_person_id, ctx.person_id, json.dumps(frozen_case, ensure_ascii=False), now, now),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="induction_case_assigned",
            entity_type="induction_assignment",
            entity_id=assignment_id,
            changed_fields={"case_id": case_id, "analyst_person_id": analyst_person_id},
            summary=f"Assigned {case_id} privately to {analyst['full_name']}",
        )
    return assignment_id


def auto_assign_all_induction_cases(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
) -> list[str]:
    """Convenience helper for Research Secretary to pair unassigned cases to matching-grade unassigned analysts."""
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research secretaries or Leadership can prepare induction mappings.")

    cases = conn.execute("SELECT * FROM induction_cases ORDER BY case_id ASC").fetchall()
    analysts = conn.execute(
        """
        SELECT p.person_id, p.full_name, ra.grade
        FROM persons p
        JOIN role_assignments ra ON ra.person_id = p.person_id
        WHERE ra.academic_year = ? AND ra.role_code = 'analyst' AND ra.is_active = 1 AND p.is_active = 1
          AND p.person_id NOT IN (SELECT analyst_person_id FROM induction_assignments)
        ORDER BY p.person_id ASC
        """,
        (config.academic_year,),
    ).fetchall()

    created: list[str] = []
    used_analysts: set[str] = set()
    for c in cases:
        already = conn.execute("SELECT 1 FROM induction_assignments WHERE case_id = ?", (c["case_id"],)).fetchone()
        if already:
            continue
        match = next((a for a in analysts if a["person_id"] not in used_analysts and a["grade"] == c["analyst_grade"]), None)
        if match:
            used_analysts.add(match["person_id"])
            created.append(assign_induction_case(conn, config, ctx, case_id=c["case_id"], analyst_person_id=match["person_id"]))
    return created


def release_induction_mapping(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    assignment_ids: list[str] | None = None,
) -> list[str]:
    """Deliberate, idempotent release: repeated release never creates duplicate assignments or emails."""
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research and Insights secretaries or Leadership can release induction cases.")

    if assignment_ids:
        placeholders = ",".join("?" for _ in assignment_ids)
        rows = conn.execute(
            f"SELECT * FROM induction_assignments WHERE induction_assignment_id IN ({placeholders}) AND status = 'assigned'",
            tuple(assignment_ids),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM induction_assignments WHERE status = 'assigned' ORDER BY case_id ASC").fetchall()

    now = utc_now_iso()
    released_ids: list[str] = []
    with transaction(conn):
        for r in rows:
            cur = conn.execute(
                """
                UPDATE induction_assignments
                SET status = 'released', released_at = ?, released_by_person_id = ?, updated_at = ?
                WHERE induction_assignment_id = ? AND status = 'assigned'
                """,
                (now, ctx.person_id, now, r["induction_assignment_id"]),
            )
            if cur.rowcount == 0:
                continue
            released_ids.append(r["induction_assignment_id"])
            frozen = json.loads(r["frozen_case_json"])
            record_activity(
                conn,
                person_id=r["analyst_person_id"],
                action_label=f"Induction case released: {frozen['title']}",
                entity_type="induction_assignment",
                entity_id=r["induction_assignment_id"],
                link_url=f"/council/analyst/induction/{r['induction_assignment_id']}",
                current_state="Released — due 25 Dec 2026",
            )
            record_audit(
                conn,
                actor_person_id=ctx.person_id,
                action="induction_case_released",
                entity_type="induction_assignment",
                entity_id=r["induction_assignment_id"],
                changed_fields={"case_id": r["case_id"], "analyst_person_id": r["analyst_person_id"]},
                summary=f"Released {r['case_id']} to analyst",
            )
            enqueue_mail_events(
                conn,
                config,
                event_type="induction_released",
                event_key=f"ind_rel:{r['induction_assignment_id']}",
                recipient_person_ids=[r["analyst_person_id"]],
                subject=f"Academic Analyst Induction — {frozen['title']} ({r['case_id']})",
                next_action="Read all four classroom visits, draft your five responses, and submit before the cutoff.",
                deep_link=f"/council/analyst/induction/{r['induction_assignment_id']}",
                due_date=frozen["due_date"],
            )
    return released_ids


def can_view_induction_assignment(ctx: UserContext, assignment: dict[str, Any]) -> bool:
    if ctx.is_leadership or ctx.has_effective_role("research_sec"):
        return True
    if assignment["analyst_person_id"] == ctx.effective_person_id and assignment["status"] in {"released", "submitted"}:
        return True
    return False


def save_induction_draft(
    conn: sqlite3.Connection,
    ctx: UserContext,
    *,
    assignment_id: str,
    answers: dict[str, str],
) -> dict[str, Any]:
    asg = conn.execute("SELECT * FROM induction_assignments WHERE induction_assignment_id = ?", (assignment_id,)).fetchone()
    if not asg:
        raise ValueError("Induction assignment not found.")
    if asg["analyst_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
        raise PermissionError("Only the assigned analyst can save drafts for this case.")
    if asg["status"] == "assigned":
        raise PermissionError("This case has not been released yet.")
    if asg["status"] == "submitted":
        raise ValueError("Final submission already completed; draft is locked.")

    clean_answers = {f"q{i}": str(answers.get(f"q{i}", "")) for i in range(1, 6)}
    word_counts = {k: count_words(v) for k, v in clean_answers.items()}
    now = utc_now_iso()

    # Preserve over-limit text for editing!
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO induction_drafts (induction_assignment_id, answers_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(induction_assignment_id) DO UPDATE SET
                answers_json = excluded.answers_json,
                updated_at = excluded.updated_at
            """,
            (assignment_id, json.dumps(clean_answers, ensure_ascii=False), now),
        )
    return {"saved": True, "updated_at": now, "word_counts": word_counts}


def submit_induction_response(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    assignment_id: str,
    answers: dict[str, str],
    current_time: datetime | None = None,
    client_retry_key: str = "",
) -> dict[str, Any]:
    asg = conn.execute("SELECT * FROM induction_assignments WHERE induction_assignment_id = ?", (assignment_id,)).fetchone()
    if not asg:
        raise ValueError("Induction assignment not found.")
    if asg["analyst_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
        raise PermissionError("Only the assigned analyst can submit this induction case.")
    if asg["status"] == "assigned":
        raise PermissionError("This case has not been released yet.")

    # Safe retry: if already submitted, return existing receipt idempotently
    existing_sub = conn.execute(
        "SELECT * FROM induction_submissions WHERE induction_assignment_id = ?",
        (assignment_id,),
    ).fetchone()
    if existing_sub:
        return dict(existing_sub)

    frozen = json.loads(asg["frozen_case_json"])
    effective_cutoff = asg["reopened_until_iso"] or frozen.get("cutoff_iso") or config.induction_cutoff_iso
    if is_after_cutoff(effective_cutoff, current_time=current_time):
        raise CutoffError(
            f"Submission closed at {effective_cutoff} (Asia/Kolkata server time). Contact a Research Secretary for exceptional reopening."
        )

    max_words = int(frozen.get("max_words_per_answer", 100))
    clean_answers = {f"q{i}": str(answers.get(f"q{i}", "")).strip() for i in range(1, 6)}
    word_counts = {k: count_words(v) for k, v in clean_answers.items()}

    # Persist current answers in draft first so nothing is lost on validation failure
    save_induction_draft(conn, ctx, assignment_id=assignment_id, answers={f"q{i}": str(answers.get(f"q{i}", "")) for i in range(1, 6)})

    missing = [k for k, v in clean_answers.items() if not v]
    if missing:
        raise ValueError(f"All five answers are required before final submission (missing: {', '.join(missing)}).")
    over_limit = [f"{k} ({word_counts[k]} words)" for k in clean_answers if word_counts[k] > max_words]
    if over_limit:
        raise ValueError(
            f"Each answer must be at most {max_words} words. Over limit: {', '.join(over_limit)}. Your text is preserved for editing."
        )

    submission_id = f"ISUB-{uuid.uuid4().hex[:8].upper()}"
    ist_now = now_ist(current_time).isoformat()
    utc_now = utc_now_iso()

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO induction_submissions (
                submission_id, induction_assignment_id, analyst_person_id,
                answers_json, word_counts_json, submitted_at_ist, submitted_at_utc, client_retry_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                assignment_id,
                asg["analyst_person_id"],
                json.dumps(clean_answers, ensure_ascii=False),
                json.dumps(word_counts),
                ist_now,
                utc_now,
                client_retry_key,
            ),
        )
        conn.execute(
            "UPDATE induction_assignments SET status = 'submitted', updated_at = ? WHERE induction_assignment_id = ?",
            (utc_now, assignment_id),
        )
        update_activity_state(
            conn,
            entity_type="induction_assignment",
            entity_id=assignment_id,
            current_state="Submitted",
            outcome=f"Receipt {submission_id} ({ist_now})",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="induction_submitted",
            entity_type="induction_submission",
            entity_id=submission_id,
            changed_fields={"assignment_id": assignment_id, "word_counts": word_counts, "submitted_at_ist": ist_now},
            summary=f"Submitted induction response {submission_id}",
        )
        ri_secs = get_active_role_person_ids(conn, config.academic_year, ["research_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="induction_submitted",
            event_key=f"ind_sub:{assignment_id}",
            recipient_person_ids=ri_secs,
            subject=f"Induction submission received — {frozen['title']} ({asg['case_id']})",
            next_action="Review the analyst's timestamped submission.",
            deep_link=f"/council/analyst/induction/{assignment_id}",
        )
    row = conn.execute("SELECT * FROM induction_submissions WHERE submission_id = ?", (submission_id,)).fetchone()
    return dict(row)


def reopen_induction_cutoff(
    conn: sqlite3.Connection,
    ctx: UserContext,
    *,
    assignment_id: str,
    new_cutoff_iso: str,
    reason: str,
) -> None:
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research secretaries or Leadership can grant an exceptional cutoff extension.")
    if not reason.strip():
        raise ValueError("Reason is required to reopen or extend an induction cutoff.")
    with transaction(conn):
        conn.execute(
            """
            UPDATE induction_assignments
            SET reopened_until_iso = ?, reopened_reason = ?, updated_at = ?
            WHERE induction_assignment_id = ?
            """,
            (new_cutoff_iso.strip(), reason.strip(), utc_now_iso(), assignment_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="induction_cutoff_reopened",
            entity_type="induction_assignment",
            entity_id=assignment_id,
            changed_fields={"reopened_until_iso": new_cutoff_iso.strip(), "reason": reason.strip()},
            summary=f"Extended cutoff for {assignment_id}",
        )


# Fieldwork Observations & Multi-Visit Reports
def schedule_observation_visit(
    conn: sqlite3.Connection,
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
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research and Insights secretaries or Leadership can schedule classroom observations.")
    d = validate_date_iso(visit_date, "visit date")
    validate_school_day(d)
    slot = validate_slot(slot)
    if not classroom.strip() or not subject.strip() or not section.strip():
        raise ValueError("Classroom, section, and subject are required.")

    analyst = conn.execute(
        """
        SELECT p.person_id, p.full_name FROM persons p
        JOIN role_assignments ra ON ra.person_id = p.person_id
        WHERE p.person_id = ? AND ra.academic_year = ? AND ra.role_code = 'analyst' AND ra.is_active = 1 AND p.is_active = 1
        """,
        (analyst_person_id, config.academic_year),
    ).fetchone()
    if not analyst:
        raise ValueError("Selected person is not an active Academic Analyst.")

    busy_obs = conn.execute(
        "SELECT visit_id FROM observation_visits WHERE analyst_person_id = ? AND visit_date = ? AND slot = ? AND status != 'cancelled'",
        (analyst_person_id, d.isoformat(), slot),
    ).fetchone()
    if busy_obs:
        raise ConflictError(f"Analyst already has an observation visit scheduled on {d.isoformat()} ({slot}).")

    busy_mtg = conn.execute(
        "SELECT meeting_id FROM mentoring_meetings WHERE assigned_mentor_id = ? AND meeting_date = ? AND slot = ? AND status IN ('scheduled', 'clash_reported')",
        (analyst_person_id, d.isoformat(), slot),
    ).fetchone()
    if busy_mtg:
        raise ConflictError(f"Analyst is also a mentor with a scheduled mentoring meeting on {d.isoformat()} ({slot}).")

    visit_id = f"OBS-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    tlabel = time_label.strip() or DEFAULT_SLOT_TIMES.get(slot, "")
    sec = section.strip().upper()

    with transaction(conn):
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
            link_url=f"/council/analyst/observations/{visit_id}",
            current_state=f"Scheduled • {d.isoformat()} {slot}",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="observation_scheduled",
            entity_type="observation_visit",
            entity_id=visit_id,
            changed_fields={"analyst_person_id": analyst_person_id, "visit_date": d.isoformat(), "slot": slot},
            summary=f"Scheduled observation {visit_id} for Grade {grade}-{sec} {subject}",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="observation_scheduled",
            event_key=f"obs_sched:{visit_id}",
            recipient_person_ids=[analyst_person_id],
            subject=f"Grade {grade}-{sec} {subject} — classroom observation scheduled",
            next_action="Observe quietly during the scheduled lesson and record the five notes promptly afterwards.",
            deep_link=f"/council/analyst/observations/{visit_id}",
            due_date=d.isoformat(),
            details_lines=[f"When: {d.isoformat()} • {slot} ({tlabel})", f"Room: {classroom.strip()}"],
        )
    return visit_id


def save_observation_notes(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    visit_id: str,
    prompt1_learning: str,
    prompt2_helped: str,
    prompt3_stuck_easy: str,
    prompt4_repeated_changed: str,
    prompt5_try_next: str,
) -> str:
    visit = conn.execute("SELECT * FROM observation_visits WHERE visit_id = ?", (visit_id,)).fetchone()
    if not visit:
        raise ValueError("Observation visit not found.")
    if visit["analyst_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
        raise PermissionError("Only the assigned analyst can complete notes for this observation.")

    prompts = [
        prompt1_learning.strip(),
        prompt2_helped.strip(),
        prompt3_stuck_easy.strip(),
        prompt4_repeated_changed.strip(),
        prompt5_try_next.strip(),
    ]
    all_done = all(bool(p) for p in prompts)
    new_status = "notes_complete" if all_done else "done_unfinished"
    now = utc_now_iso()
    completed_at = visit["completed_at"] or now

    with transaction(conn):
        conn.execute(
            """
            UPDATE observation_visits
            SET status = ?, prompt1_learning = ?, prompt2_helped = ?, prompt3_stuck_easy = ?,
                prompt4_repeated_changed = ?, prompt5_try_next = ?,
                completed_at = ?, notes_completed_at = ?, updated_at = ?
            WHERE visit_id = ?
            """,
            (
                new_status,
                prompts[0],
                prompts[1],
                prompts[2],
                prompts[3],
                prompts[4],
                completed_at,
                now if all_done else "",
                now,
                visit_id,
            ),
        )
        state_label = "Notes completed" if all_done else "Finish observation notes"
        update_activity_state(conn, entity_type="observation_visit", entity_id=visit_id, current_state=state_label)
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="observation_notes_saved",
            entity_type="observation_visit",
            entity_id=visit_id,
            changed_fields={"status": new_status},
            summary=f"Observation {visit_id} marked {new_status}",
        )
        if all_done:
            recipients = [visit["scheduled_by_person_id"]]
            recipients.extend(get_active_role_person_ids(conn, config.academic_year, ["research_sec"]))
            enqueue_mail_events(
                conn,
                config,
                event_type="observation_notes_complete",
                event_key=f"obs_done:{visit_id}",
                recipient_person_ids=recipients,
                subject=f"Grade {visit['grade']}-{visit['section']} {visit['subject']} — observation notes completed",
                next_action="Review observation notes in Research and Insights.",
                deep_link=f"/council/analyst/observations/{visit_id}",
            )
    return new_status


def create_combined_report(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    grade: int,
    subject: str,
    cited_visit_ids: list[str],
    pattern_or_exception: str,
    observation_summary: str,
    interpretation: str,
    change_category: str,
    proposed_change: str,
    effect_check_method: str,
) -> str:
    if not (ctx.has_effective_role("analyst") or ctx.is_leadership):
        raise PermissionError("Only Academic Analysts can submit combined observation reports.")
    if not cited_visit_ids:
        raise ValueError("Cite at least one completed observation visit for this grade and subject.")
    if change_category not in {"teaching", "curriculum", "study"}:
        raise ValueError("Change category must be 'teaching', 'curriculum', or 'study'.")
    if not (pattern_or_exception.strip() and observation_summary.strip() and interpretation.strip() and proposed_change.strip() and effect_check_method.strip()):
        raise ValueError("All report fields (pattern, distinct observation vs interpretation, proposed change, and effect check) are required.")

    placeholders = ",".join("?" for _ in cited_visit_ids)
    visits = conn.execute(
        f"SELECT * FROM observation_visits WHERE visit_id IN ({placeholders})",
        tuple(cited_visit_ids),
    ).fetchall()
    if len(visits) != len(set(cited_visit_ids)):
        raise ValueError("One or more cited visits do not exist.")
    for v in visits:
        if v["analyst_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
            raise PermissionError("You can only cite your own observation visits.")
        if int(v["grade"]) != grade or v["subject"].lower() != subject.strip().lower():
            raise ValueError("Cited visits must match the selected grade and subject.")

    report_id = f"REP-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    analyst_id = ctx.effective_person_id

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO observation_reports (
                report_id, academic_year, analyst_person_id, grade, subject, cited_visit_ids_json,
                pattern_or_exception, observation_summary, interpretation, change_category,
                proposed_change, effect_check_method, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'submitted', ?, ?)
            """,
            (
                report_id,
                config.academic_year,
                analyst_id,
                grade,
                subject.strip(),
                json.dumps(cited_visit_ids),
                pattern_or_exception.strip(),
                observation_summary.strip(),
                interpretation.strip(),
                change_category,
                proposed_change.strip(),
                effect_check_method.strip(),
                now,
                now,
            ),
        )
        record_activity(
            conn,
            person_id=analyst_id,
            action_label=f"Submitted multi-visit report (Grade {grade} {subject})",
            entity_type="observation_report",
            entity_id=report_id,
            link_url=f"/council/analyst/reports/{report_id}",
            current_state="Submitted — awaiting Research Secretary",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=analyst_id,
            action="observation_report_submitted",
            entity_type="observation_report",
            entity_id=report_id,
            changed_fields={"cited_visit_ids": cited_visit_ids, "change_category": change_category},
            summary=f"Submitted combined report {report_id} for Grade {grade} {subject}",
        )
        ri_secs = get_active_role_person_ids(conn, config.academic_year, ["research_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="analyst_report_submitted",
            event_key=f"rep_sub:{report_id}",
            recipient_person_ids=ri_secs,
            subject=f"Grade {grade} {subject} — multi-visit analyst report submitted",
            next_action="Claim the report to review, request clarification, close, or escalate.",
            deep_link=f"/council/analyst/reports/{report_id}",
        )
    return report_id


def claim_observation_report(conn: sqlite3.Connection, ctx: UserContext, report_id: str) -> None:
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research secretaries or Leadership can claim analyst reports.")
    now = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE observation_reports
            SET claimed_by_person_id = ?, status = CASE WHEN status = 'submitted' THEN 'claimed' ELSE status END,
                updated_at = ?, version = version + 1
            WHERE report_id = ? AND claimed_by_person_id IS NULL
            """,
            (ctx.person_id, now, report_id),
        )
        if cur.rowcount == 0:
            row = conn.execute(
                """
                SELECT r.claimed_by_person_id, p.full_name
                FROM observation_reports r
                LEFT JOIN persons p ON p.person_id = r.claimed_by_person_id
                WHERE r.report_id = ?
                """,
                (report_id,),
            ).fetchone()
            if not row:
                raise ValueError("Observation report not found.")
            raise ConflictError(f"Report already claimed by {row['full_name'] or row['claimed_by_person_id']}.")
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="observation_report_claimed",
            entity_type="observation_report",
            entity_id=report_id,
            summary=f"Claimed analyst report {report_id}",
        )


def post_report_clarification(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    report_id: str,
    message: str,
    request_clarification: bool = False,
) -> None:
    rep = conn.execute("SELECT * FROM observation_reports WHERE report_id = ?", (report_id,)).fetchone()
    if not rep:
        raise ValueError("Observation report not found.")
    is_sec_or_lead = ctx.is_leadership or ctx.has_effective_role("research_sec")
    is_author = rep["analyst_person_id"] == ctx.effective_person_id
    if not (is_sec_or_lead or is_author):
        raise PermissionError("Not authorised to comment on this report.")
    if not message.strip():
        raise ValueError("Message cannot be empty.")

    now = utc_now_iso()
    role_label = "Research/Leadership" if is_sec_or_lead else "Analyst"
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO observation_report_comments (report_id, author_person_id, author_role, message, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (report_id, ctx.person_id, role_label, message.strip(), now),
        )
        if is_sec_or_lead and request_clarification:
            conn.execute(
                """
                UPDATE observation_reports
                SET status = 'clarification_requested', claimed_by_person_id = COALESCE(claimed_by_person_id, ?),
                    updated_at = ?, version = version + 1
                WHERE report_id = ?
                """,
                (ctx.person_id, now, report_id),
            )
            update_activity_state(conn, entity_type="observation_report", entity_id=report_id, current_state="Clarification requested")
            enqueue_mail_events(
                conn,
                config,
                event_type="report_clarification_requested",
                event_key=f"rep_clar:{report_id}:{now}",
                recipient_person_ids=[rep["analyst_person_id"]],
                subject=f"Grade {rep['grade']} {rep['subject']} — clarification requested on report",
                next_action="Reply with additional observation detail on the same report.",
                deep_link=f"/council/analyst/reports/{report_id}",
            )
        elif not is_sec_or_lead:
            # Analyst reply notifies the owning secretary (or both Research secretaries if unclaimed)
            recipients = [rep["claimed_by_person_id"]] if rep["claimed_by_person_id"] else get_active_role_person_ids(conn, config.academic_year, ["research_sec"])
            enqueue_mail_events(
                conn,
                config,
                event_type="report_analyst_replied",
                event_key=f"rep_reply:{report_id}:{now}",
                recipient_person_ids=recipients,
                subject=f"Grade {rep['grade']} {rep['subject']} — analyst replied on report",
                next_action="Review the analyst's clarification reply.",
                deep_link=f"/council/analyst/reports/{report_id}",
            )


def escalate_observation_report(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    report_id: str,
    escalation_note: str,
) -> None:
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research secretaries or Leadership can escalate reports.")
    if not escalation_note.strip():
        raise ValueError("Include a written escalation note for the General Secretaries.")
    rep = conn.execute("SELECT * FROM observation_reports WHERE report_id = ?", (report_id,)).fetchone()
    if not rep:
        raise ValueError("Observation report not found.")

    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE observation_reports
            SET status = 'escalated', escalation_note = ?, escalated_by_person_id = ?, escalated_at = ?,
                claimed_by_person_id = COALESCE(claimed_by_person_id, ?), updated_at = ?, version = version + 1
            WHERE report_id = ?
            """,
            (escalation_note.strip(), ctx.person_id, now, ctx.person_id, now, report_id),
        )
        update_activity_state(conn, entity_type="observation_report", entity_id=report_id, current_state="Escalated to General Secretaries")
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="observation_report_escalated",
            entity_type="observation_report",
            entity_id=report_id,
            changed_fields={"escalation_note": escalation_note.strip()},
            summary=f"Escalated report {report_id} to General Secretaries",
        )
        gs_ids = get_active_role_person_ids(conn, config.academic_year, ["general_sec"])
        enqueue_mail_events(
            conn,
            config,
            event_type="analyst_report_escalated",
            event_key=f"rep_esc:{report_id}",
            recipient_person_ids=gs_ids,
            subject=f"Grade {rep['grade']} {rep['subject']} — analyst report escalated",
            next_action="Discuss with the relevant teacher or senior and record the outcome.",
            deep_link=f"/council/analyst/reports/{report_id}",
            details_lines=[f"Escalation note: {escalation_note.strip()}"],
        )


def record_report_outcome_and_close(
    conn: sqlite3.Connection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    report_id: str,
    suggestion_shared: bool,
    suggestion_agreed: bool,
    suggestion_tried: bool,
    outcome_summary: str,
    closure_reason: str = "",
) -> None:
    if not (ctx.has_effective_role("research_sec") or ctx.is_leadership):
        raise PermissionError("Only Research secretaries or Leadership can record outcomes and close reports.")
    rep = conn.execute("SELECT * FROM observation_reports WHERE report_id = ?", (report_id,)).fetchone()
    if not rep:
        raise ValueError("Observation report not found.")
    if not (outcome_summary.strip() or closure_reason.strip()):
        raise ValueError("Provide the recorded outcome or closure reason.")

    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE observation_reports
            SET status = 'closed',
                suggestion_shared = ?, suggestion_agreed = ?, suggestion_tried = ?,
                outcome_summary = ?, closure_reason = ?,
                outcome_recorded_by_person_id = ?, outcome_recorded_at = ?,
                updated_at = ?, version = version + 1
            WHERE report_id = ?
            """,
            (
                1 if suggestion_shared else 0,
                1 if suggestion_agreed else 0,
                1 if suggestion_tried else 0,
                outcome_summary.strip(),
                closure_reason.strip(),
                ctx.person_id,
                now,
                now,
                report_id,
            ),
        )
        outcome_txt = outcome_summary.strip() or closure_reason.strip()
        update_activity_state(
            conn,
            entity_type="observation_report",
            entity_id=report_id,
            current_state="Closed",
            outcome=outcome_txt,
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="observation_report_closed",
            entity_type="observation_report",
            entity_id=report_id,
            changed_fields={
                "shared": suggestion_shared,
                "agreed": suggestion_agreed,
                "tried": suggestion_tried,
                "outcome": outcome_txt,
            },
            summary=f"Recorded outcome & closed report {report_id}",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="analyst_report_outcome",
            event_key=f"rep_outcome:{report_id}:{now}",
            recipient_person_ids=[rep["analyst_person_id"]],
            subject=f"Grade {rep['grade']} {rep['subject']} — observation report outcome recorded",
            next_action="Review the recorded outcome in your Analyst workspace.",
            deep_link=f"/council/analyst/reports/{report_id}",
            details_lines=[
                f"Shared: {'Yes' if suggestion_shared else 'No'} • Agreed: {'Yes' if suggestion_agreed else 'No'} • Tried: {'Yes' if suggestion_tried else 'No'}",
                f"Outcome: {outcome_txt}",
            ],
        )
