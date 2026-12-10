"""Curriculum catalogue import preview, assignments, private resource storage, and secretary review."""

from __future__ import annotations

import json
from council_portal.config import ALLOWED_UPLOAD_EXTENSIONS, PortalConfig
from council_portal.db import DbConnection, transaction, utc_now_iso
import uuid
from pathlib import Path
from typing import Any

from council_portal.services import storage
from council_portal.domain import validate_date_iso, normalize_youtube_url
from council_portal.security import validate_upload_file
from council_portal.services.auth_service import (
    UserContext,
    record_activity,
    record_audit,
    update_activity_state,
)
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.services.mentoring_service import ConflictError


def create_curriculum_assignment(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    curator_person_id: str,
    book_id: str,
    scope_type: str,
    chapter_id: str | None,
    brief: str,
    deadline: str,
    concept_ids: list[str],
) -> str:
    if not (ctx.has_role("resource_sec") or ctx.is_senior):
        raise PermissionError("Only Academic Resource secretaries or Admins can assign curriculum tasks.")
    if scope_type != "chapter":
        raise ValueError("Select a chapter.")
    available = {
        r["concept_id"]
        for r in conn.execute(
            "SELECT concept_id FROM curriculum_concepts WHERE chapter_id=?", (chapter_id,)
        ).fetchall()
    }
    if not concept_ids or not set(concept_ids) <= available:
        raise ValueError("Select subtopics from this chapter.")
    book = conn.execute("SELECT * FROM curriculum_books WHERE book_id = ?", (book_id,)).fetchone()
    if not book:
        raise ValueError("Selected book not found.")
    from council_portal.services.scheduling import candidates

    eligible = candidates(conn, config.academic_year, "curator", book["grade"])
    curator = next((r for r in eligible if r["person_id"] == curator_person_id), None)
    if not curator or book["academic_year"] != config.academic_year:
        raise ValueError("Select an eligible curator and a chapter from the current academic year.")
    validate_date_iso(deadline, "deadline")

    chapters = conn.execute(
        "SELECT * FROM curriculum_chapters WHERE chapter_id = ? AND book_id = ?",
        (chapter_id, book_id),
    ).fetchall()
    if not chapters:
        raise ValueError("Selected chapter not found in this book.")

    assignment_id = f"ASG-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()
    first_task_id = ""

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO curriculum_assignments (
                assignment_id, academic_year, curator_person_id, assigned_by_person_id,
                scope_type, grade, subject, book_id, chapter_id, brief, deadline, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                assignment_id,
                config.academic_year,
                curator_person_id,
                ctx.person_id,
                scope_type,
                book["grade"],
                book["subject"],
                book_id,
                chapter_id if scope_type == "chapter" else None,
                brief.strip(),
                deadline.strip(),
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE curriculum_assignments SET concept_ids_json=? WHERE assignment_id=?",
            (json.dumps(concept_ids), assignment_id),
        )
        for ch in chapters:
            task_id = f"CTSK-{uuid.uuid4().hex[:8].upper()}"
            if not first_task_id:
                first_task_id = task_id
            conn.execute(
                """
                INSERT INTO chapter_tasks (
                    chapter_task_id, assignment_id, chapter_id, curator_person_id,
                    chapter_order, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'assigned', ?, ?)
                """,
                (task_id, assignment_id, ch["chapter_id"], curator_person_id, ch["chapter_order"], now, now),
            )
            record_activity(
                conn,
                person_id=curator_person_id,
                action_label=f"Assigned chapter: Grade {book['grade']} {book['subject']} — {ch['chapter_title']}",
                entity_type="chapter_task",
                entity_id=task_id,
                link_url=f"/council/curriculum/tasks/{task_id}",
                current_state="Assigned",
            )

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="curriculum_assigned",
            entity_type="curriculum_assignment",
            entity_id=assignment_id,
            changed_fields={
                "curator_person_id": curator_person_id,
                "scope_type": scope_type,
                "chapters": len(chapters),
            },
            summary=f"Assigned {len(chapters)} chapter(s) of {book['book_or_part']} to {curator['full_name']}",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="resource_assigned",
            event_key=f"res_asg:{assignment_id}",
            recipient_person_ids=[curator_person_id],
            subject=f"Grade {book['grade']} {book['subject']} — curriculum assignment ({book['book_or_part']})",
            next_action="Review chapter brief and draft resources for submission.",
            deep_link=f"/council/curriculum/tasks/{first_task_id}",
            due_date=deadline.strip(),
            details_lines=[
                f"Chapters assigned: {len(chapters)}",
                f"Brief: {brief.strip() or 'See portal chapter brief'}",
            ],
        )
    return assignment_id


def draft_resource_item(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    chapter_task_id: str,
    title: str,
    concept_ids: list[str],
    external_url: str = "",
    upload_filename: str = "",
    upload_bytes: bytes | None = None,
    notes: str = "",
    existing_item_id: str = "",
) -> str:
    task = conn.execute(
        "SELECT t.*, a.grade, a.subject, a.academic_year FROM chapter_tasks t "
        "JOIN curriculum_assignments a ON a.assignment_id=t.assignment_id WHERE chapter_task_id=?",
        (chapter_task_id,),
    ).fetchone()
    if not task:
        raise ValueError("Chapter task not found.")
    if task["curator_person_id"] != ctx.person_id and not ctx.is_senior:
        raise PermissionError("Only the assigned curator can draft resources for this chapter.")
    assigned = conn.execute(
        "SELECT a.concept_ids_json,t.chapter_id FROM chapter_tasks t JOIN curriculum_assignments a ON a.assignment_id=t.assignment_id WHERE t.chapter_task_id=?",
        (chapter_task_id,),
    ).fetchone()
    permitted = json.loads(assigned["concept_ids_json"])
    available = {
        r["concept_id"]
        for r in conn.execute(
            "SELECT concept_id FROM curriculum_concepts WHERE chapter_id=?", (assigned["chapter_id"],)
        ).fetchall()
    }
    if (permitted and not concept_ids) or not set(concept_ids) <= set(permitted or available):
        raise ValueError("Select assigned subtopics.")
    if not title.strip():
        raise ValueError("Resource title is required.")

    stored_rel_path = ""
    mime_type = ""
    file_size = 0
    clean_url = ""
    orig_name = ""

    if upload_bytes is not None and upload_filename:
        item_kind, mime_type = validate_upload_file(upload_filename, upload_bytes)
        orig_name = Path(upload_filename.replace(chr(92), "/")).name
        file_size = len(upload_bytes)
    elif external_url.strip():
        clean_url = normalize_youtube_url(external_url)
        item_kind = "link"
    else:
        raise ValueError("Attach a PDF, worksheet, or image file, or provide a YouTube link.")

    now = utc_now_iso()
    with transaction(conn):
        storage.storage_lock(conn)
        if existing_item_id:
            item = conn.execute(
                "SELECT * FROM resource_items WHERE item_id = ? AND chapter_task_id = ?",
                (existing_item_id, chapter_task_id),
            ).fetchone()
            if not item:
                raise ValueError("Existing resource item not found in this chapter task.")
            if item["status"] == "approved":
                raise ValueError(
                    "Approved items cannot be overwritten; create a new item if adding supplementary material."
                )
            item_id = existing_item_id
            new_ver_num = int(item["current_version_num"]) + 1
            conn.execute(
                """
                UPDATE resource_items
                SET title = ?, item_kind = ?, concept_ids_json = ?, current_version_num = ?,
                    status = 'draft', updated_at = ?
                WHERE item_id = ?
                """,
                (title.strip(), item_kind, json.dumps(concept_ids), new_ver_num, now, item_id),
            )
        else:
            item_id = f"RES-{uuid.uuid4().hex[:8].upper()}"
            new_ver_num = 1
            conn.execute(
                """
                INSERT INTO resource_items (
                    item_id, chapter_task_id, curator_person_id, title, item_kind,
                    concept_ids_json, current_version_num, status, is_public_to_approved_collection,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, 'draft', 0, ?, ?)
                """,
                (
                    item_id,
                    chapter_task_id,
                    task["curator_person_id"],
                    title.strip(),
                    item_kind,
                    json.dumps(concept_ids),
                    now,
                    now,
                ),
            )

        version_id = f"RVER-{uuid.uuid4().hex[:10].upper()}"
        if upload_bytes is not None and upload_filename:
            path = "/".join(
                [
                    storage.namespace(config),
                    storage.safe_segment(task["academic_year"]),
                    f"grade-{task['grade']}",
                    storage.safe_segment(task["subject"]),
                    item_id,
                    f"v{new_ver_num}_{version_id}_{storage.safe_segment(orig_name)}",
                ]
            )
            stored_rel_path = storage.reference(config, path)
            clean_url = storage.public_url(config, stored_rel_path)
        conn.execute(
            """
            INSERT INTO resource_item_versions (
                version_id, item_id, version_num, title, concept_ids_json,
                external_url, stored_file_path, original_filename, mime_type, file_size,
                notes, created_at, created_by_person_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id,
                item_id,
                new_ver_num,
                title.strip(),
                json.dumps(concept_ids),
                clean_url,
                stored_rel_path,
                orig_name,
                mime_type,
                file_size,
                notes.strip(),
                now,
                ctx.person_id,
            ),
        )
        if task["status"] == "assigned":
            conn.execute(
                "UPDATE chapter_tasks SET status = 'in_progress', updated_at = ? WHERE chapter_task_id = ?",
                (now, chapter_task_id),
            )
            update_activity_state(
                conn, entity_type="chapter_task", entity_id=chapter_task_id, current_state="In progress"
            )

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.person_id,
            action="resource_item_drafted",
            entity_type="resource_item",
            entity_id=item_id,
            changed_fields={"version_num": new_ver_num, "item_kind": item_kind},
            summary=f"Drafted resource '{title.strip()}' v{new_ver_num}",
        )
        if stored_rel_path:
            storage.upload(config, stored_rel_path, upload_bytes, mime_type)
    return item_id


def submit_chapter_items(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    chapter_task_id: str,
    item_ids: list[str] | None = None,
) -> str:
    task = conn.execute(
        """
        SELECT t.*, a.grade, a.subject, a.deadline, c.chapter_title
        FROM chapter_tasks t
        JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
        JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
        WHERE t.chapter_task_id = ?
        """,
        (chapter_task_id,),
    ).fetchone()
    if not task:
        raise ValueError("Chapter task not found.")
    if task["curator_person_id"] != ctx.person_id and not ctx.is_senior:
        raise PermissionError("Only the assigned curator can submit chapter items.")

    # Select ready items (draft or changes_requested if revised/explicitly included; preserve already-approved items!)
    if item_ids:
        placeholders = ",".join("?" for _ in item_ids)
        items = conn.execute(
            f"SELECT * FROM resource_items WHERE chapter_task_id = ? AND item_id IN ({placeholders}) AND status IN ('draft', 'changes_requested')",
            (chapter_task_id, *item_ids),
        ).fetchall()
    else:
        items = conn.execute(
            "SELECT * FROM resource_items WHERE chapter_task_id = ? AND status = 'draft'",
            (chapter_task_id,),
        ).fetchall()
    if not items:
        raise ValueError("Select at least one drafted or revised resource item to submit.")

    max_sub = conn.execute(
        "SELECT COALESCE(MAX(submission_num), 0) AS ms FROM resource_submissions WHERE chapter_task_id = ?",
        (chapter_task_id,),
    ).fetchone()
    sub_num = int(max_sub["ms"]) + 1
    submission_id = f"SUB-{uuid.uuid4().hex[:8].upper()}"
    now = utc_now_iso()

    # Revisions return to assigned review owner where available and active
    existing_owner = task["review_owner_person_id"]
    owner_active = False
    if existing_owner:
        row_own = conn.execute(
            "SELECT is_active FROM persons WHERE person_id = ?", (existing_owner,)
        ).fetchone()
        owner_active = bool(row_own and row_own["is_active"])

    is_revision = sub_num > 1 and owner_active

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO resource_submissions (
                submission_id, chapter_task_id, submission_num, submitted_by_person_id,
                submitted_at, claimed_by_person_id, claimed_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                chapter_task_id,
                sub_num,
                ctx.person_id,
                now,
                existing_owner if is_revision else None,
                now if is_revision else "",
                "in_review" if is_revision else "pending",
            ),
        )
        for it in items:
            conn.execute(
                "UPDATE resource_items SET status = 'submitted', updated_at = ? WHERE item_id = ?",
                (now, it["item_id"]),
            )
            conn.execute(
                "UPDATE resource_item_versions SET submission_batch_id = ? WHERE item_id = ? AND version_num = ?",
                (submission_id, it["item_id"], it["current_version_num"]),
            )

        conn.execute(
            "UPDATE chapter_tasks SET status = 'awaiting_review', updated_at = ? WHERE chapter_task_id = ?",
            (now, chapter_task_id),
        )
        update_activity_state(
            conn,
            entity_type="chapter_task",
            entity_id=chapter_task_id,
            current_state="Awaiting review",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.person_id,
            action="resource_submitted",
            entity_type="resource_submission",
            entity_id=submission_id,
            changed_fields={
                "chapter_task_id": chapter_task_id,
                "submission_num": sub_num,
                "item_count": len(items),
            },
            summary=f"Submitted {len(items)} item(s) for {task['chapter_title']} (v{sub_num})",
        )

        if is_revision and existing_owner:
            recipients = [existing_owner]
            subj = f"Grade {task['grade']} {task['subject']} — revision submitted ({task['chapter_title']})"
        else:
            recipients = get_active_role_person_ids(conn, config.academic_year, ["resource_sec"])
            subj = (
                f"Grade {task['grade']} {task['subject']} — new resource submission ({task['chapter_title']})"
            )

        enqueue_mail_events(
            conn,
            config,
            event_type="resource_submitted",
            event_key=f"res_sub:{submission_id}",
            recipient_person_ids=recipients,
            subject=subj,
            next_action="Claim the review and assess submitted items.",
            deep_link=f"/council/curriculum/tasks/{chapter_task_id}",
            due_date=task["deadline"],
            details_lines=[f"Submission #{sub_num}: {len(items)} item(s) ready for review."],
        )
    return submission_id


def claim_submission_review(
    conn: DbConnection,
    ctx: UserContext,
    submission_id: str,
) -> None:
    if not (ctx.has_role("resource_sec") or ctx.is_senior):
        raise PermissionError("Only Academic Resource secretaries or Admins can claim resource reviews.")
    now = utc_now_iso()
    with transaction(conn):
        cur = conn.execute(
            """
            UPDATE resource_submissions
            SET claimed_by_person_id = ?, claimed_at = ?, status = 'in_review', version = version + 1
            WHERE submission_id = ? AND claimed_by_person_id IS NULL
            """,
            (ctx.person_id, now, submission_id),
        )
        if cur.rowcount == 0:
            row = conn.execute(
                """
                SELECT s.claimed_by_person_id, p.full_name
                FROM resource_submissions s
                LEFT JOIN persons p ON p.person_id = s.claimed_by_person_id
                WHERE s.submission_id = ?
                """,
                (submission_id,),
            ).fetchone()
            if not row:
                raise ValueError("Submission not found.")
            raise ConflictError(
                f"Review already claimed by {row['full_name'] or row['claimed_by_person_id']}."
            )

        sub = conn.execute(
            "SELECT chapter_task_id FROM resource_submissions WHERE submission_id = ?", (submission_id,)
        ).fetchone()
        if sub:
            conn.execute(
                "UPDATE chapter_tasks SET review_owner_person_id = ?, updated_at = ? WHERE chapter_task_id = ?",
                (ctx.person_id, now, sub["chapter_task_id"]),
            )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="resource_review_claimed",
            entity_type="resource_submission",
            entity_id=submission_id,
            summary=f"Claimed review {submission_id}",
        )


def review_resource_item(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    item_id: str,
    decision: str,
    comment: str,
    internal_score: int | None = None,
) -> None:
    if not (ctx.has_role("resource_sec") or ctx.is_senior):
        raise PermissionError("Only Academic Resource secretaries or Admins can review resource items.")
    if decision not in {"approved", "changes_requested", "declined"}:
        raise ValueError("Decision must be 'approved', 'changes_requested', or 'declined'.")
    if decision in {"changes_requested", "declined"} and not comment.strip():
        raise ValueError("Comments/reason are required when requesting changes or declining an item.")
    if internal_score is not None and not (1 <= internal_score <= 10):
        raise ValueError("Optional internal score must be between 1 and 10.")

    with transaction(conn):
        storage.storage_lock(conn)
        item = conn.execute(
            """
            SELECT i.*, t.assignment_id, t.review_owner_person_id, a.grade, a.subject, a.deadline, c.chapter_title
            FROM resource_items i
            JOIN chapter_tasks t ON t.chapter_task_id = i.chapter_task_id
            JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
            JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
            WHERE i.item_id = ?
            """,
            (item_id,),
        ).fetchone()
        if not item:
            raise ValueError("Resource item not found.")

        ver_row = conn.execute(
            "SELECT submission_batch_id FROM resource_item_versions WHERE item_id = ? AND version_num = ?",
            (item_id, item["current_version_num"]),
        ).fetchone()
        sub_id = ver_row["submission_batch_id"] if ver_row and ver_row["submission_batch_id"] else None
        now = utc_now_iso()

        # Auto-assign review owner if unclaimed
        if not item["review_owner_person_id"]:
            conn.execute(
                "UPDATE chapter_tasks SET review_owner_person_id = ?, updated_at = ? WHERE chapter_task_id = ?",
                (ctx.person_id, now, item["chapter_task_id"]),
            )
        if sub_id:
            conn.execute(
                "UPDATE resource_submissions SET claimed_by_person_id = COALESCE(claimed_by_person_id, ?), claimed_at = CASE WHEN claimed_at = '' THEN ? ELSE claimed_at END WHERE submission_id = ?",
                (ctx.person_id, now, sub_id),
            )

        conn.execute(
            """
            INSERT INTO resource_review_decisions (
                item_id, version_num, submission_id, reviewer_person_id, decision, comment, internal_score, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                item["current_version_num"],
                sub_id,
                ctx.person_id,
                decision,
                comment.strip(),
                internal_score,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE resource_items
            SET status = ?, latest_comment = ?, internal_score = COALESCE(?, internal_score), updated_at = ?
            WHERE item_id = ?
            """,
            (decision, comment.strip(), internal_score, now, item_id),
        )

        # Update chapter task state based on remaining items (supports mixed submissions!)
        all_items = conn.execute(
            "SELECT status FROM resource_items WHERE chapter_task_id = ?",
            (item["chapter_task_id"],),
        ).fetchall()
        statuses = {r["status"] for r in all_items}
        if "changes_requested" in statuses:
            new_task_status = "returned"
        elif "submitted" in statuses:
            new_task_status = "awaiting_review"
        else:
            new_task_status = "awaiting_review"
        conn.execute(
            "UPDATE chapter_tasks SET status = ?, updated_at = ? WHERE chapter_task_id = ?",
            (new_task_status, now, item["chapter_task_id"]),
        )
        if sub_id and "submitted" not in statuses:
            conn.execute(
                "UPDATE resource_submissions SET status = 'reviewed' WHERE submission_id = ?", (sub_id,)
            )

        state_label = (
            "Returned for changes" if new_task_status == "returned" else "Awaiting chapter acceptance"
        )
        update_activity_state(
            conn,
            entity_type="chapter_task",
            entity_id=item["chapter_task_id"],
            current_state=state_label,
            outcome=f"{item['title']}: {decision.replace('_', ' ')}",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="resource_item_reviewed",
            entity_type="resource_item",
            entity_id=item_id,
            changed_fields={
                "decision": decision,
                "version_num": item["current_version_num"],
                "internal_score": internal_score,
            },
            summary=f"{decision} '{item['title']}' (v{item['current_version_num']})",
        )

        label_map = {
            "approved": "item approved",
            "changes_requested": "changes requested",
            "declined": "item declined",
        }
        enqueue_mail_events(
            conn,
            config,
            event_type=f"resource_{decision}",
            event_key=f"res_dec:{item_id}:v{item['current_version_num']}:{decision}:{now}",
            recipient_person_ids=[item["curator_person_id"]],
            subject=f"Grade {item['grade']} {item['subject']} — {label_map[decision]}",
            next_action="Revise returned items and resubmit."
            if decision == "changes_requested"
            else "Open chapter task to review feedback.",
            deep_link=f"/council/curriculum/tasks/{item['chapter_task_id']}",
            due_date=item["deadline"],
            details_lines=[
                f"Item: {item['title']}",
                f"Comment: {comment.strip() or 'No additional comment'}",
            ],
        )
        if decision == "declined":
            _remove_item_files(conn, item_id)
    if decision == "declined":
        storage.flush_deletions(conn, config)


def accept_chapter_task(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    chapter_task_id: str,
) -> None:
    if not (ctx.has_role("resource_sec") or ctx.is_senior):
        raise PermissionError("Only Academic Resource secretaries or Admins can accept a chapter.")
    task = conn.execute(
        """
        SELECT t.*, a.grade, a.subject, c.chapter_title
        FROM chapter_tasks t
        JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
        JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
        WHERE t.chapter_task_id = ?
        """,
        (chapter_task_id,),
    ).fetchone()
    if not task:
        raise ValueError("Chapter task not found.")

    items = conn.execute(
        "SELECT status FROM resource_items WHERE chapter_task_id = ?", (chapter_task_id,)
    ).fetchall()
    approved_cnt = sum(1 for it in items if it["status"] == "approved")
    pending_cnt = sum(1 for it in items if it["status"] in {"submitted", "changes_requested"})
    if approved_cnt == 0:
        raise ValueError("Approve at least one resource item before accepting chapter completion.")
    if pending_cnt > 0:
        raise ValueError("Resolve all submitted or returned items before marking the chapter complete.")

    now = utc_now_iso()
    with transaction(conn):
        conn.execute(
            """
            UPDATE chapter_tasks
            SET status = 'complete', accepted_at = ?, accepted_by_person_id = ?, updated_at = ?
            WHERE chapter_task_id = ?
            """,
            (now, ctx.person_id, now, chapter_task_id),
        )
        conn.execute(
            """
            UPDATE resource_items
            SET is_public_to_approved_collection = 1, updated_at = ?
            WHERE chapter_task_id = ? AND status = 'approved'
            """,
            (now, chapter_task_id),
        )
        # Close subject assignment if all chapter tasks are complete
        incomplete = conn.execute(
            "SELECT COUNT(*) AS cnt FROM chapter_tasks WHERE assignment_id = ? AND status != 'complete'",
            (task["assignment_id"],),
        ).fetchone()
        if incomplete and int(incomplete["cnt"]) == 0:
            conn.execute(
                "UPDATE curriculum_assignments SET status = 'closed', updated_at = ? WHERE assignment_id = ?",
                (now, task["assignment_id"]),
            )

        update_activity_state(
            conn,
            entity_type="chapter_task",
            entity_id=chapter_task_id,
            current_state="Complete",
            outcome="Chapter accepted into internal approved collection",
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="chapter_accepted",
            entity_type="chapter_task",
            entity_id=chapter_task_id,
            changed_fields={"approved_items": approved_cnt},
            summary=f"Accepted chapter '{task['chapter_title']}'",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="chapter_accepted",
            event_key=f"chap_acc:{chapter_task_id}",
            recipient_person_ids=[task["curator_person_id"]],
            subject=f"Grade {task['grade']} {task['subject']} — chapter completed ({task['chapter_title']})",
            next_action="Proceed to your next assigned chapter.",
            deep_link=f"/council/curriculum/tasks/{chapter_task_id}",
        )


def withdraw_item_approval(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    item_id: str,
    reason: str,
) -> None:
    if not reason.strip():
        raise ValueError("A reason is required when withdrawing an approval.")
    with transaction(conn):
        storage.storage_lock(conn)
        item = conn.execute("SELECT * FROM resource_items WHERE item_id = ?", (item_id,)).fetchone()
        if not item:
            raise ValueError("Resource item not found.")

        if not (
            ctx.has_role("resource_sec")
            or ctx.is_senior
            or (ctx.has_role("curator") and item["curator_person_id"] == ctx.person_id)
        ):
            raise PermissionError("Only the assigned curator or a reviewer may withdraw this resource.")
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO resource_review_decisions (
                item_id, version_num, reviewer_person_id, decision, comment, decided_at
            ) VALUES (?, ?, ?, 'withdrawn', ?, ?)
            """,
            (item_id, item["current_version_num"], ctx.person_id, reason.strip(), now),
        )
        conn.execute(
            """
            UPDATE resource_items
            SET status = 'withdrawn', is_public_to_approved_collection = 0, latest_comment = ?, updated_at = ?
            WHERE item_id = ?
            """,
            (f"Withdrawn: {reason.strip()}", now, item_id),
        )
        conn.execute(
            """
            UPDATE chapter_tasks
            SET status = 'returned', withdrawn_reason = ?, accepted_at = '', accepted_by_person_id = NULL, updated_at = ?
            WHERE chapter_task_id = ? AND status = 'complete'
            """,
            (reason.strip(), now, item["chapter_task_id"]),
        )
        conn.execute(
            """
            UPDATE curriculum_assignments SET status = 'active', updated_at = ?
            WHERE assignment_id = (SELECT assignment_id FROM chapter_tasks WHERE chapter_task_id = ?)
            """,
            (now, item["chapter_task_id"]),
        )
        update_activity_state(
            conn,
            entity_type="chapter_task",
            entity_id=item["chapter_task_id"],
            current_state="Returned (approval withdrawn)",
            outcome=reason.strip(),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="resource_approval_withdrawn",
            entity_type="resource_item",
            entity_id=item_id,
            changed_fields={"reason": reason.strip()},
            summary=f"Withdrew approval on {item['title']}: {reason.strip()}",
        )
        _remove_item_files(conn, item_id)
    storage.flush_deletions(conn, config)


def _remove_item_files(conn, item_id):
    rows = conn.execute(
        "SELECT stored_file_path FROM resource_item_versions WHERE item_id = ? AND stored_file_path <> ''",
        (item_id,),
    ).fetchall()
    storage.queue_deletions(conn, [r["stored_file_path"] for r in rows])
    conn.execute(
        "UPDATE resource_item_versions SET stored_file_path = '', external_url = '' WHERE item_id = ? AND stored_file_path <> ''",
        (item_id,),
    )


def delete_resource_item_completely(conn, item_id):
    with transaction(conn):
        storage.storage_lock(conn)
        item = conn.execute("SELECT chapter_task_id FROM resource_items WHERE item_id=?", (item_id,)).fetchone()
        if not item:
            return None
        _remove_item_files(conn, item_id)
        conn.execute("DELETE FROM resource_review_decisions WHERE item_id = ?", (item_id,))
        conn.execute("DELETE FROM resource_item_versions WHERE item_id = ?", (item_id,))
        conn.execute("DELETE FROM resource_items WHERE item_id = ?", (item_id,))

    return item["chapter_task_id"]


def delete_resource_version(conn, version_id):
    with transaction(conn):
        storage.storage_lock(conn)
        ver = conn.execute(
            """SELECT v.*,i.chapter_task_id FROM resource_item_versions v
               JOIN resource_items i ON i.item_id=v.item_id WHERE v.version_id=?""", (version_id,)
        ).fetchone()
        if not ver:
            return
        item_id = ver["item_id"]
        if ver["stored_file_path"]:
            storage.queue_deletions(conn, [ver["stored_file_path"]])
        conn.execute(
            "DELETE FROM resource_review_decisions WHERE item_id = ? AND version_num = ?",
            (item_id, ver["version_num"]),
        )
        conn.execute("DELETE FROM resource_item_versions WHERE version_id = ?", (version_id,))
        latest = conn.execute(
            "SELECT * FROM resource_item_versions WHERE item_id = ? ORDER BY version_num DESC LIMIT 1",
            (item_id,),
        ).fetchone()
        if not latest:
            conn.execute("DELETE FROM resource_review_decisions WHERE item_id = ?", (item_id,))
            conn.execute("DELETE FROM resource_items WHERE item_id = ?", (item_id,))
        elif latest["version_num"] < ver["version_num"]:
            kind = (
                "link"
                if not latest["stored_file_path"]
                else ALLOWED_UPLOAD_EXTENSIONS.get(
                    Path(latest["original_filename"]).suffix.lower(), "worksheet"
                )
            )
            conn.execute(
                "UPDATE resource_items SET current_version_num = ?, title = ?, item_kind = ?, "
                "concept_ids_json = ?, status = 'draft', is_public_to_approved_collection = 0, "
                "latest_comment = '', internal_score = NULL, updated_at = ? WHERE item_id = ?",
                (
                    latest["version_num"],
                    latest["title"],
                    kind,
                    latest["concept_ids_json"],
                    utc_now_iso(),
                    item_id,
                ),
            )

    return ver["chapter_task_id"]


def can_access_resource_version(
    conn: DbConnection, ctx: UserContext, version_id: str
) -> dict[str, Any] | None:
    """Return version row if authorised, else raise PermissionError (403) or return None if missing."""
    row = conn.execute(
        """
        SELECT v.*, i.curator_person_id, i.status AS item_status, i.current_version_num, i.is_public_to_approved_collection
        FROM resource_item_versions v
        JOIN resource_items i ON i.item_id = v.item_id
        WHERE v.version_id = ?
        """,
        (version_id,),
    ).fetchone()
    if not row:
        return None
    if ctx.is_senior or ctx.has_role("resource_sec"):
        return dict(row)
    if row["curator_person_id"] == ctx.person_id:
        return dict(row)
    raise PermissionError(
        "Private resource: access is restricted to the submitting curator, Resource Secretaries, and Admins until approved."
    )
