"""Curriculum catalogue import preview, assignments, private resource storage, and secretary review."""

from __future__ import annotations

import csv
import io
import json
from council_portal.config import CURRENT_ACADEMIC_YEAR, PortalConfig
from council_portal.db import DbConnection, transaction, utc_now_iso
import uuid
from pathlib import Path
from typing import Any

from council_portal.domain import validate_date_iso, validate_safe_external_url
from council_portal.security import validate_upload_file
from council_portal.services.auth_service import UserContext, record_activity, record_audit, update_activity_state
from council_portal.services.mail_service import enqueue_mail_events, get_active_role_person_ids
from council_portal.services.mentoring_service import ConflictError


def parse_curriculum_csv(csv_text: str) -> tuple[list[str], list[dict[str, str]]]:
    reader = csv.DictReader(io.StringIO((csv_text or "").strip()))
    headers = list(reader.fieldnames or [])
    rows = [dict(row) for row in reader]
    return headers, rows


def _extract_mapped_row(conn: DbConnection, raw: dict[str, Any], mapping: dict[str, str], default_year: str) -> dict[str, Any]:
    def val(field: str) -> str:
        col = mapping.get(field, field)
        return str(raw.get(col, "") if raw.get(col) is not None else "").strip()

    year = val("year") or default_year
    grade_str = val("grade")
    subject = val("subject")
    book = val("book")
    ch_title = val("chapter_title")
    subtopic = val("concept") if "concept" in mapping and "subtopic" not in mapping else val("subtopic")
    row_id = val("row_id")
    views_str = val("views")

    grade = int(grade_str) if grade_str.isdigit() else None
    views = int(views_str) if views_str.isdigit() else None

    if not book:
        # Keep existing chapter IDs when importing titles from older named books.
        matches = conn.execute(
            """
            SELECT DISTINCT b.book_or_part FROM curriculum_books b
            JOIN curriculum_chapters c ON c.book_id = b.book_id
            WHERE b.academic_year = ? AND b.grade = ? AND LOWER(b.subject) = LOWER(?)
              AND LOWER(c.chapter_title) = LOWER(?)
            """,
            (year, grade, subject, ch_title),
        ).fetchall()
        if len(matches) > 1:
            raise ValueError(f"Chapter '{ch_title}' occurs in multiple books for grade {grade} {subject}. "
                             "Use the original CSV with its book column to select the intended chapter.")
        book = matches[0]["book_or_part"] if matches else f"{subject} Main Book"

    return {
        "row_id": row_id,
        "year": year,
        "grade": grade,
        "subject": subject,
        "book": book,
        "chapter_title": ch_title,
        "subtopic": subtopic,
        "views": views,
        "raw": raw,
    }


def preview_curriculum_rows(
    conn: DbConnection,
    rows: list[dict[str, Any]],
    mapping: dict[str, str],
    default_year: str = CURRENT_ACADEMIC_YEAR,
) -> dict[str, Any]:
    """Preview additions, updates, duplicate rows, missing identifiers, and unmatched records before applying."""
    additions: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    duplicate_rows: list[dict[str, Any]] = []
    missing_identifiers: list[dict[str, Any]] = []
    unmatched_records: list[dict[str, Any]] = []
    unchanged = 0
    preview_rows = []

    seen_keys: set[tuple[Any, ...]] = set()
    for idx, raw in enumerate(rows, start=1):
        m = _extract_mapped_row(conn, raw, mapping, default_year)
        preview_rows.append(m)
        if m["grade"] is None or not m["subject"] or not m["chapter_title"]:
            missing_identifiers.append({"line": idx, "row": m, "reason": "Missing grade, subject, or chapter title"})
            continue

        dedup_key = (m["year"], m["grade"], m["subject"].lower(), m["book"].lower(), m["chapter_title"].lower(), m["subtopic"].lower())
        if dedup_key in seen_keys:
            duplicate_rows.append({"line": idx, "row": m, "reason": "Duplicate chapter/concept key in import batch"})
            continue
        seen_keys.add(dedup_key)

        book_row = conn.execute(
            """
            SELECT * FROM curriculum_books
            WHERE academic_year = ? AND grade = ? AND LOWER(subject) = LOWER(?) AND LOWER(book_or_part) = LOWER(?)
            """,
            (m["year"], m["grade"], m["subject"], m["book"]),
        ).fetchone()
        if not book_row:
            additions.append({"line": idx, "type": "book+chapter", "row": m})
            continue

        ch_row = conn.execute(
            "SELECT * FROM curriculum_chapters WHERE book_id = ? AND LOWER(chapter_title) = LOWER(?) ORDER BY chapter_order LIMIT 1",
            (book_row["book_id"], m["chapter_title"]),
        ).fetchone()
        if not ch_row:
            additions.append({"line": idx, "type": "chapter", "row": m})
            continue

        # Check title correction or new concept
        if ch_row["chapter_title"] != m["chapter_title"]:
            updates.append({"line": idx, "type": "chapter_title_update", "old": ch_row["chapter_title"], "new": m["chapter_title"], "row": m})
        elif m["subtopic"]:
            con_row = conn.execute(
                "SELECT * FROM curriculum_concepts WHERE chapter_id = ? AND LOWER(concept_title) = LOWER(?)",
                (ch_row["chapter_id"], m["subtopic"]),
            ).fetchone()
            if not con_row:
                additions.append({"line": idx, "type": "concept", "row": m})
            else:
                unchanged += 1
        else:
            unchanged += 1

    return {
        "total_rows": len(rows),
        "rows": preview_rows,
        "additions": additions,
        "updates": updates,
        "duplicate_rows": duplicate_rows,
        "missing_identifiers": missing_identifiers,
        "unmatched_records": unmatched_records,
        "unchanged": unchanged,
    }


def apply_curriculum_rows(
    conn: DbConnection,
    *,
    rows: list[dict[str, Any]],
    actor_person_id: str | None,
    source_name: str,
    mapping: dict[str, str],
    default_year: str = CURRENT_ACADEMIC_YEAR,
) -> dict[str, int]:
    """Idempotently apply curriculum rows while retaining stable internal book_id, chapter_id, and concept_id."""
    now = utc_now_iso()
    summary = {"books_added": 0, "chapters_added": 0, "chapters_updated": 0, "concepts_added": 0, "skipped": 0}
    seen_keys: set[tuple[Any, ...]] = set()

    # Callers wrap the complete import in a transaction. SQLite takes a write
    # lock at BEGIN IMMEDIATE. Serialize PostgreSQL imports before allocating orders.
    if conn.dialect == "postgres":
        conn.execute("LOCK TABLE curriculum_books IN SHARE ROW EXCLUSIVE MODE")

    for raw in rows:
        m = _extract_mapped_row(conn, raw, mapping, default_year)
        if m["grade"] is None or not m["subject"] or not m["chapter_title"]:
            summary["skipped"] += 1
            continue

        dedup_key = (m["year"], m["grade"], m["subject"].lower(), m["book"].lower(), m["chapter_title"].lower(), m["subtopic"].lower())
        if dedup_key in seen_keys:
            summary["skipped"] += 1
            continue
        seen_keys.add(dedup_key)

        book_row = conn.execute(
            """
            SELECT book_id FROM curriculum_books
            WHERE academic_year = ? AND grade = ? AND LOWER(subject) = LOWER(?) AND LOWER(book_or_part) = LOWER(?)
            """,
            (m["year"], m["grade"], m["subject"], m["book"]),
        ).fetchone()
        if book_row:
            book_id = book_row["book_id"]
            if m["views"] is not None:
                conn.execute("UPDATE curriculum_books SET views_count = ?, updated_at = ? WHERE book_id = ?", (m["views"], now, book_id))
        else:
            book_id = f"BK-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO curriculum_books (
                    book_id, academic_year, grade, subject, book_or_part, external_key, views_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (book_id, m["year"], m["grade"], m["subject"], m["book"], m["row_id"], m["views"], now, now),
            )
            summary["books_added"] += 1

        ch_row = conn.execute(
            "SELECT chapter_id, chapter_title FROM curriculum_chapters WHERE book_id = ? AND LOWER(chapter_title) = LOWER(?) ORDER BY chapter_order LIMIT 1",
            (book_id, m["chapter_title"]),
        ).fetchone()
        if ch_row:
            chapter_id = ch_row["chapter_id"]
            if ch_row["chapter_title"] != m["chapter_title"]:
                conn.execute(
                    "UPDATE curriculum_chapters SET chapter_title = ?, source_row_json = ?, updated_at = ? WHERE chapter_id = ?",
                    (m["chapter_title"], json.dumps(m["raw"], ensure_ascii=False), now, chapter_id),
                )
                summary["chapters_updated"] += 1
        else:
            next_order = conn.execute(
                "SELECT COALESCE(MAX(chapter_order), 0) + 1 AS next_order FROM curriculum_chapters WHERE book_id = ?",
                (book_id,),
            ).fetchone()["next_order"]
            chapter_id = f"CH-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO curriculum_chapters (
                    chapter_id, book_id, chapter_order, chapter_title, external_row_key,
                    source_row_json, required_coverage_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (chapter_id, book_id, next_order, m["chapter_title"], m["row_id"], json.dumps(m["raw"], ensure_ascii=False), now, now),
            )
            summary["chapters_added"] += 1

        if m["subtopic"]:
            existing_con = conn.execute(
                "SELECT concept_id FROM curriculum_concepts WHERE chapter_id = ? AND LOWER(concept_title) = LOWER(?)",
                (chapter_id, m["subtopic"]),
            ).fetchone()
            if not existing_con:
                max_ord = conn.execute(
                    "SELECT COALESCE(MAX(concept_order), 0) AS mo FROM curriculum_concepts WHERE chapter_id = ?",
                    (chapter_id,),
                ).fetchone()
                concept_id = f"CON-{uuid.uuid4().hex[:8].upper()}"
                conn.execute(
                    """
                    INSERT INTO curriculum_concepts (
                        concept_id, chapter_id, concept_order, concept_title, external_key, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (concept_id, chapter_id, int(max_ord["mo"]) + 1, m["subtopic"], m["row_id"], now, now),
                )
                summary["concepts_added"] += 1

    import_id = f"IMP-{uuid.uuid4().hex[:8].upper()}"
    if actor_person_id:
        conn.execute(
            """
            INSERT INTO curriculum_import_runs (import_id, imported_at, imported_by_person_id, source_name, column_mapping_json, summary_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (import_id, now, actor_person_id, source_name, json.dumps(mapping), json.dumps(summary)),
        )
        record_audit(
            conn,
            actor_person_id=actor_person_id,
            action="curriculum_import_applied",
            entity_type="curriculum_import",
            entity_id=import_id,
            changed_fields=summary,
            summary=f"Applied curriculum import {source_name}",
        )
    return summary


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
) -> str:
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can assign curriculum tasks.")
    if scope_type not in {"chapter", "subject"}:
        raise ValueError("Scope type must be 'chapter' or 'subject'.")
    curator = conn.execute(
        """
        SELECT p.person_id, p.full_name FROM persons p
        JOIN role_assignments ra ON ra.person_id = p.person_id
        WHERE p.person_id = ? AND ra.academic_year = ? AND ra.role_code = 'curator' AND ra.is_active = 1 AND p.is_active = 1
        """,
        (curator_person_id, config.academic_year),
    ).fetchone()
    if not curator:
        raise ValueError("Selected curator is not active in the current academic year.")
    book = conn.execute("SELECT * FROM curriculum_books WHERE book_id = ?", (book_id,)).fetchone()
    if not book:
        raise ValueError("Selected book not found.")
    if deadline.strip():
        validate_date_iso(deadline, "deadline")

    if scope_type == "chapter":
        chapters = conn.execute(
            "SELECT * FROM curriculum_chapters WHERE chapter_id = ? AND book_id = ?",
            (chapter_id, book_id),
        ).fetchall()
        if not chapters:
            raise ValueError("Selected chapter not found in this book.")
    else:
        chapters = conn.execute(
            "SELECT * FROM curriculum_chapters WHERE book_id = ? ORDER BY chapter_order ASC",
            (book_id,),
        ).fetchall()
        if not chapters:
            raise ValueError("Selected book has no chapters to expand.")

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
            changed_fields={"curator_person_id": curator_person_id, "scope_type": scope_type, "chapters": len(chapters)},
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
            details_lines=[f"Chapters assigned: {len(chapters)}", f"Brief: {brief.strip() or 'See portal chapter brief'}"],
        )
    return assignment_id


def reassign_curriculum_assignment(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    *,
    assignment_id: str,
    new_curator_person_id: str,
) -> None:
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can reassign curriculum work.")
    asg = conn.execute(
        """
        SELECT a.*, b.book_or_part
        FROM curriculum_assignments a
        JOIN curriculum_books b ON b.book_id = a.book_id
        WHERE a.assignment_id = ?
        """,
        (assignment_id,),
    ).fetchone()
    if not asg:
        raise ValueError("Assignment not found.")
    old_curator = asg["curator_person_id"]
    if old_curator == new_curator_person_id:
        return

    first_task = conn.execute(
        "SELECT chapter_task_id FROM chapter_tasks WHERE assignment_id = ? ORDER BY chapter_order ASC LIMIT 1",
        (assignment_id,),
    ).fetchone()
    link = f"/council/curriculum/tasks/{first_task['chapter_task_id']}" if first_task else "/council/curriculum"
    now = utc_now_iso()

    with transaction(conn):
        conn.execute(
            "UPDATE curriculum_assignments SET curator_person_id = ?, updated_at = ? WHERE assignment_id = ?",
            (new_curator_person_id, now, assignment_id),
        )
        conn.execute(
            "UPDATE chapter_tasks SET curator_person_id = ?, updated_at = ? WHERE assignment_id = ? AND status != 'complete'",
            (new_curator_person_id, now, assignment_id),
        )
        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            action="curriculum_reassigned",
            entity_type="curriculum_assignment",
            entity_id=assignment_id,
            changed_fields={"old_curator": old_curator, "new_curator": new_curator_person_id},
            summary=f"Reassigned curriculum assignment {assignment_id}",
        )
        enqueue_mail_events(
            conn,
            config,
            event_type="resource_reassigned",
            event_key=f"res_reasg:{assignment_id}:{now}",
            recipient_person_ids=[old_curator, new_curator_person_id],
            subject=f"Grade {asg['grade']} {asg['subject']} — assignment reassigned ({asg['book_or_part']})",
            next_action="Check your updated curriculum assignment.",
            deep_link=link,
            due_date=asg["deadline"],
        )


def update_chapter_coverage_note(
    conn: DbConnection,
    ctx: UserContext,
    chapter_id: str,
    note: str,
) -> None:
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can update chapter coverage requirements.")
    with transaction(conn):
        conn.execute(
            "UPDATE curriculum_chapters SET required_coverage_note = ?, updated_at = ? WHERE chapter_id = ?",
            (note.strip(), utc_now_iso(), chapter_id),
        )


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
    task = conn.execute("SELECT * FROM chapter_tasks WHERE chapter_task_id = ?", (chapter_task_id,)).fetchone()
    if not task:
        raise ValueError("Chapter task not found.")
    if task["curator_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
        raise PermissionError("Only the assigned curator can draft resources for this chapter.")
    if not title.strip():
        raise ValueError("Resource title is required.")

    stored_rel_path = ""
    mime_type = ""
    file_size = 0
    clean_url = ""
    orig_name = ""

    if upload_bytes is not None and upload_filename:
        item_kind, mime_type = validate_upload_file(upload_filename, upload_bytes)
        config.upload_dir.mkdir(parents=True, exist_ok=True)
        safe_ext = Path(upload_filename).suffix.lower()
        stored_filename = f"{uuid.uuid4().hex}{safe_ext}"
        dest = config.upload_dir / stored_filename
        dest.write_bytes(upload_bytes)
        stored_rel_path = stored_filename
        orig_name = Path(upload_filename).name
        file_size = len(upload_bytes)
    elif external_url.strip():
        clean_url = validate_safe_external_url(external_url)
        item_kind = "link"
    else:
        raise ValueError("Attach a PDF, worksheet, or image file, or provide a valid http(s) resource link.")

    now = utc_now_iso()
    with transaction(conn):
        if existing_item_id:
            item = conn.execute(
                "SELECT * FROM resource_items WHERE item_id = ? AND chapter_task_id = ?",
                (existing_item_id, chapter_task_id),
            ).fetchone()
            if not item:
                raise ValueError("Existing resource item not found in this chapter task.")
            if item["status"] == "approved":
                raise ValueError("Approved items cannot be overwritten; create a new item if adding supplementary material.")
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
                (item_id, chapter_task_id, task["curator_person_id"], title.strip(), item_kind, json.dumps(concept_ids), now, now),
            )

        version_id = f"RVER-{uuid.uuid4().hex[:10].upper()}"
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
            update_activity_state(conn, entity_type="chapter_task", entity_id=chapter_task_id, current_state="In progress")

        record_audit(
            conn,
            actor_person_id=ctx.person_id,
            effective_owner_person_id=ctx.effective_person_id,
            action="resource_item_drafted",
            entity_type="resource_item",
            entity_id=item_id,
            changed_fields={"version_num": new_ver_num, "item_kind": item_kind},
            summary=f"Drafted resource '{title.strip()}' v{new_ver_num}",
        )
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
    if task["curator_person_id"] != ctx.effective_person_id and not ctx.is_leadership:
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
        row_own = conn.execute("SELECT is_active FROM persons WHERE person_id = ?", (existing_owner,)).fetchone()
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
            effective_owner_person_id=ctx.effective_person_id,
            action="resource_submitted",
            entity_type="resource_submission",
            entity_id=submission_id,
            changed_fields={"chapter_task_id": chapter_task_id, "submission_num": sub_num, "item_count": len(items)},
            summary=f"Submitted {len(items)} item(s) for {task['chapter_title']} (v{sub_num})",
        )

        if is_revision and existing_owner:
            recipients = [existing_owner]
            subj = f"Grade {task['grade']} {task['subject']} — revision submitted ({task['chapter_title']})"
        else:
            recipients = get_active_role_person_ids(conn, config.academic_year, ["resource_sec"])
            subj = f"Grade {task['grade']} {task['subject']} — new resource submission ({task['chapter_title']})"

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
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can claim resource reviews.")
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
            raise ConflictError(f"Review already claimed by {row['full_name'] or row['claimed_by_person_id']}.")

        sub = conn.execute("SELECT chapter_task_id FROM resource_submissions WHERE submission_id = ?", (submission_id,)).fetchone()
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
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can review resource items.")
    if decision not in {"approved", "changes_requested", "declined"}:
        raise ValueError("Decision must be 'approved', 'changes_requested', or 'declined'.")
    if decision in {"changes_requested", "declined"} and not comment.strip():
        raise ValueError("Comments/reason are required when requesting changes or declining an item.")
    if internal_score is not None and not (1 <= internal_score <= 10):
        raise ValueError("Optional internal score must be between 1 and 10.")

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

    with transaction(conn):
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
            (item_id, item["current_version_num"], sub_id, ctx.person_id, decision, comment.strip(), internal_score, now),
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
            conn.execute("UPDATE resource_submissions SET status = 'reviewed' WHERE submission_id = ?", (sub_id,))

        state_label = "Returned for changes" if new_task_status == "returned" else "Awaiting chapter acceptance"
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
            changed_fields={"decision": decision, "version_num": item["current_version_num"], "internal_score": internal_score},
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
            next_action="Revise returned items and resubmit." if decision == "changes_requested" else "Open chapter task to review feedback.",
            deep_link=f"/council/curriculum/tasks/{item['chapter_task_id']}",
            due_date=item["deadline"],
            details_lines=[f"Item: {item['title']}", f"Comment: {comment.strip() or 'No additional comment'}"],
        )


def accept_chapter_task(
    conn: DbConnection,
    config: PortalConfig,
    ctx: UserContext,
    chapter_task_id: str,
) -> None:
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can accept a chapter.")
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

    items = conn.execute("SELECT status FROM resource_items WHERE chapter_task_id = ?", (chapter_task_id,)).fetchall()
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
    if not (ctx.has_effective_role("resource_sec") or ctx.is_leadership):
        raise PermissionError("Only Academic Resource secretaries or Leadership can withdraw an approval.")
    if not reason.strip():
        raise ValueError("A reason is required when withdrawing an approval.")
    item = conn.execute("SELECT * FROM resource_items WHERE item_id = ?", (item_id,)).fetchone()
    if not item:
        raise ValueError("Resource item not found.")

    now = utc_now_iso()
    with transaction(conn):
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


def can_access_resource_version(conn: DbConnection, ctx: UserContext, version_id: str) -> dict[str, Any] | None:
    """Return version row if authorised, else raise PermissionError (403) or return None if missing."""
    row = conn.execute(
        """
        SELECT v.*, i.curator_person_id, i.status AS item_status, i.is_public_to_approved_collection
        FROM resource_item_versions v
        JOIN resource_items i ON i.item_id = v.item_id
        WHERE v.version_id = ?
        """,
        (version_id,),
    ).fetchone()
    if not row:
        return None
    if ctx.is_leadership or ctx.has_effective_role("resource_sec"):
        return dict(row)
    if row["curator_person_id"] == ctx.effective_person_id:
        return dict(row)
    if row["is_public_to_approved_collection"] == 1:
        return dict(row)
    raise PermissionError("Private resource: access is restricted to the submitting curator, Resource Secretaries, and Leadership until approved.")


def get_curator_progress_summary(conn: DbConnection, curator_person_id: str, academic_year: str) -> list[dict[str, Any]]:
    assignments = conn.execute(
        """
        SELECT a.*, b.book_or_part
        FROM curriculum_assignments a
        JOIN curriculum_books b ON b.book_id = a.book_id
        WHERE a.curator_person_id = ? AND a.academic_year = ?
        ORDER BY a.created_at DESC
        """,
        (curator_person_id, academic_year),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for a in assignments:
        tasks = conn.execute(
            """
            SELECT t.*, c.chapter_title
            FROM chapter_tasks t
            JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
            WHERE t.assignment_id = ?
            ORDER BY t.chapter_order ASC
            """,
            (a["assignment_id"],),
        ).fetchall()
        task_list = [dict(t) for t in tasks]
        counts = {
            "total": len(task_list),
            "assigned": sum(1 for t in task_list if t["status"] == "assigned"),
            "in_progress": sum(1 for t in task_list if t["status"] == "in_progress"),
            "awaiting_review": sum(1 for t in task_list if t["status"] == "awaiting_review"),
            "returned": sum(1 for t in task_list if t["status"] == "returned"),
            "complete": sum(1 for t in task_list if t["status"] == "complete"),
        }
        next_ch = next((t for t in task_list if t["status"] in {"returned", "in_progress", "assigned"}), None)
        d = dict(a)
        d["tasks"] = task_list
        d["counts"] = counts
        d["next_chapter"] = next_ch
        result.append(d)
    return result
