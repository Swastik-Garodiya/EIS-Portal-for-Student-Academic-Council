"""Transactional Gmail outbox, recipient deduplication, worker, retries, and reconciliation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
import json
import logging
import smtplib
import ssl
import uuid
from typing import Any, Callable

from council_portal.config import PortalConfig
from council_portal.db import DbConnection, get_setting, set_setting, utc_now_iso

MAX_MAIL_ATTEMPTS = 5
RETRY_BACKOFF_SECONDS = (60, 300, 900, 3600)


def _next_retry_iso(attempts: int) -> str:
    if attempts >= MAX_MAIL_ATTEMPTS:
        return ""
    delay = RETRY_BACKOFF_SECONDS[min(max(attempts - 1, 0), len(RETRY_BACKOFF_SECONDS) - 1)]
    return (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()


def get_active_role_person_ids(conn: DbConnection, academic_year: str, role_codes: list[str]) -> list[str]:
    if not role_codes:
        return []
    placeholders = ",".join("?" for _ in role_codes)
    rows = conn.execute(
        f"""
        SELECT DISTINCT ra.person_id
        FROM role_assignments ra
        JOIN persons p ON p.person_id = ra.person_id
        WHERE ra.academic_year = ?
          AND ra.role_code IN ({placeholders})
          AND ra.is_active = 1
          AND p.is_active = 1
        ORDER BY ra.person_id
        """,
        (academic_year, *role_codes),
    ).fetchall()
    return [r["person_id"] for r in rows]


def enqueue_mail_events(
    conn: DbConnection,
    config: PortalConfig,
    *,
    event_type: str,
    event_key: str,
    recipient_person_ids: list[str],
    subject: str,
    next_action: str,
    deep_link: str,
    due_date: str = "",
    details_lines: list[str] | None = None,
) -> list[str]:
    """Write pending mail events inside the active database transaction.

    Deduplicates recipients by person_id (one message per person per event).
    Caller must ensure attendee names, private responses, and passwords are NOT included.
    """
    unique_ids: list[str] = []
    seen: set[str] = set()
    for pid in recipient_person_ids:
        if pid and pid not in seen:
            seen.add(pid)
            unique_ids.append(pid)

    if not unique_ids:
        return []

    placeholders = ",".join("?" for _ in unique_ids)
    person_rows = conn.execute(
        f"SELECT person_id, full_name, email, is_active FROM persons WHERE person_id IN ({placeholders})",
        tuple(unique_ids),
    ).fetchall()
    person_map = {r["person_id"]: r for r in person_rows}

    full_link = deep_link if deep_link.startswith("http") else f"{config.base_url.rstrip('/')}{deep_link}"
    now = utc_now_iso()
    created_ids: list[str] = []

    for pid in unique_ids:
        person = person_map.get(pid)
        if not person or not person["is_active"]:
            continue
        email = (person["email"] or "").strip()
        mail_id = f"MAIL-{uuid.uuid4().hex[:12]}"

        lines = [
            f"Hello {person['full_name']},",
            "",
            f"Event: {subject}",
            f"Next action: {next_action}",
        ]
        if due_date:
            lines.append(f"Due date: {due_date}")
        if details_lines:
            lines.append("")
            lines.extend(details_lines)
        lines.extend(
            [
                "",
                f"Open record (council sign-in required): {full_link}",
                "",
                "Note: Reading this notification does not complete the task in the portal.",
                "— Student Academic Council, Euro International School, Sikar",
            ]
        )
        body_text = "\n".join(lines)

        if not email or "@" not in email:
            # Record immediately as failed in operations queue without blocking portal workflow
            cur = conn.execute(
                """
                INSERT INTO mail_events (
                    mail_id, event_type, event_key, recipient_person_id, recipient_email,
                    sender_address, subject, body_text, deep_link, due_date,
                    status, attempts, last_error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'failed', 1, 'Missing or invalid recipient email address', ?)
                ON CONFLICT DO NOTHING
                """,
                (
                    mail_id,
                    event_type,
                    event_key,
                    pid,
                    email,
                    config.effective_sender,
                    subject,
                    body_text,
                    deep_link,
                    due_date,
                    now,
                ),
            )
            if cur.rowcount > 0:
                created_ids.append(mail_id)
            continue

        cur = conn.execute(
            """
            INSERT INTO mail_events (
                mail_id, event_type, event_key, recipient_person_id, recipient_email,
                sender_address, subject, body_text, deep_link, due_date,
                status, attempts, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)
            ON CONFLICT DO NOTHING
            """,
            (
                mail_id,
                event_type,
                event_key,
                pid,
                email,
                config.school_sender,
                subject,
                body_text,
                deep_link,
                due_date,
                now,
            ),
        )
        if cur.rowcount > 0:
            created_ids.append(mail_id)
    return created_ids


def is_mail_paused(conn: DbConnection) -> bool:
    return get_setting(conn, "pause_outgoing_mail", "0") == "1"


def set_mail_paused(conn: DbConnection, paused: bool, actor_person_id: str) -> None:
    set_setting(conn, "pause_outgoing_mail", "1" if paused else "0", actor_person_id)


def _send_via_fixture_mailbox(config: PortalConfig, mail_row: Any) -> str:
    config.mailbox_dir.mkdir(parents=True, exist_ok=True)
    log_path = config.mailbox_dir / "delivered_emails.jsonl"
    record = {
        "mail_id": mail_row["mail_id"],
        "event_type": mail_row["event_type"],
        "event_key": mail_row["event_key"],
        "sender": mail_row["sender_address"],
        "to": mail_row["recipient_email"],
        "recipient_person_id": mail_row["recipient_person_id"],
        "subject": mail_row["subject"],
        "body": mail_row["body_text"],
        "deep_link": mail_row["deep_link"],
        "due_date": mail_row["due_date"],
        "sent_at": utc_now_iso(),
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return f"fixture-{mail_row['mail_id']}"


def _send_via_smtp(config: PortalConfig, mail_row: Any) -> str:
    if not config.smtp_configured:
        logging.warning("Gmail delivery unavailable. Configure SMTP_USER and SMTP_APP_PASSWORD.")
        raise ValueError("Gmail delivery is not configured.")
    msg = EmailMessage()
    msg["From"] = formataddr((config.smtp_from_name, config.smtp_user))
    msg["To"] = mail_row["recipient_email"]
    msg["Subject"] = mail_row["subject"]
    msg.set_content(mail_row["body_text"])
    transport = smtplib.SMTP_SSL if config.smtp_port == 465 else smtplib.SMTP
    with transport(config.smtp_host, config.smtp_port, timeout=15) as server:
        if config.smtp_port != 465:
            server.starttls(context=ssl.create_default_context())
        server.login(config.smtp_user, config.smtp_password)
        server.send_message(msg)
    return f"smtp-{mail_row['mail_id']}"


def process_pending_mail(
    conn: DbConnection,
    config: PortalConfig,
    *,
    limit: int = 50,
    transport_override: Callable[[Any], tuple[str, str]] | None = None,
) -> dict[str, int]:
    """Process pending (and retryable failed) mail jobs. Skips ambiguous jobs pending reconciliation."""
    if is_mail_paused(conn):
        return {"sent": 0, "failed": 0, "ambiguous": 0, "skipped_paused": 1}

    now_check = utc_now_iso()
    locking = " FOR UPDATE SKIP LOCKED" if conn.dialect == "postgres" else ""
    rows = conn.execute(
        """
        SELECT * FROM mail_events
        WHERE status = 'pending'
           OR (status = 'failed' AND attempts < ? AND next_retry_at <> '' AND next_retry_at <= ?)
        ORDER BY created_at ASC
        LIMIT ?
        """
        + locking,
        (MAX_MAIL_ATTEMPTS, now_check, limit),
    ).fetchall()

    stats = {"sent": 0, "failed": 0, "ambiguous": 0, "skipped_paused": 0}
    for row in rows:
        now = utc_now_iso()
        attempts = int(row["attempts"]) + 1
        try:
            if transport_override is not None:
                outcome_status, ref_or_err = transport_override(row)
                if outcome_status == "sent":
                    conn.execute(
                        """
                        UPDATE mail_events
                        SET status = 'sent', attempts = ?, provider_ref = ?, last_error = '', next_retry_at = '', sent_at = ?
                        WHERE mail_id = ?
                        """,
                        (attempts, ref_or_err, now, row["mail_id"]),
                    )
                    stats["sent"] += 1
                elif outcome_status == "ambiguous":
                    conn.execute(
                        """
                        UPDATE mail_events
                        SET status = 'ambiguous', attempts = ?, last_error = ?, next_retry_at = ''
                        WHERE mail_id = ?
                        """,
                        (attempts, ref_or_err, row["mail_id"]),
                    )
                    stats["ambiguous"] += 1
                else:
                    conn.execute(
                        """
                        UPDATE mail_events
                        SET status = 'failed', attempts = ?, last_error = ?, next_retry_at = ?
                        WHERE mail_id = ?
                        """,
                        (attempts, ref_or_err, _next_retry_iso(attempts), row["mail_id"]),
                    )
                    stats["failed"] += 1
                continue

            if config.mail_transport == "smtp":
                provider_ref = _send_via_smtp(config, row)
            else:
                provider_ref = _send_via_fixture_mailbox(config, row)

            conn.execute(
                """
                UPDATE mail_events
                SET status = 'sent', attempts = ?, provider_ref = ?, last_error = '', next_retry_at = '', sent_at = ?
                WHERE mail_id = ?
                """,
                (attempts, provider_ref, now, row["mail_id"]),
            )
            stats["sent"] += 1
        except Exception as exc:
            logging.warning(
                "Council notification delivery failed for job %s (%s).", row["mail_id"], type(exc).__name__
            )
            conn.execute(
                """
                UPDATE mail_events
                SET status = 'failed', attempts = ?, last_error = ?, next_retry_at = ?
                WHERE mail_id = ?
                """,
                (attempts, str(exc)[:500], _next_retry_iso(attempts), row["mail_id"]),
            )
            stats["failed"] += 1

    return stats


def retry_failed_mail(conn: DbConnection, mail_id: str) -> bool:
    """Re-queue a failed mail event (never blindly retries 'ambiguous' without reconciliation)."""
    cur = conn.execute(
        """
        UPDATE mail_events
        SET status = 'pending', next_retry_at = ''
        WHERE mail_id = ? AND status = 'failed'
        """,
        (mail_id,),
    )
    return cur.rowcount > 0


def reconcile_ambiguous_mail(
    conn: DbConnection,
    mail_id: str,
    resolution: str,
    provider_ref: str = "",
) -> bool:
    """Reconcile an ambiguous send result either as confirmed 'sent' or safe to 'pending' retry."""
    if resolution not in {"mark_sent", "requeue"}:
        raise ValueError("Invalid reconciliation resolution.")
    if resolution == "mark_sent":
        cur = conn.execute(
            """
            UPDATE mail_events
            SET status = 'sent', provider_ref = ?, sent_at = ?, last_error = 'Reconciled after ambiguous provider result'
            WHERE mail_id = ? AND status = 'ambiguous'
            """,
            (provider_ref or f"reconciled-{mail_id}", utc_now_iso(), mail_id),
        )
        return cur.rowcount > 0
    cur = conn.execute(
        """
        UPDATE mail_events
        SET status = 'pending', last_error = 'Verified unsent; re-queued'
        WHERE mail_id = ? AND status = 'ambiguous'
        """,
        (mail_id,),
    )
    return cur.rowcount > 0


def list_mail_events(conn: DbConnection, status_filter: str = "", limit: int = 100) -> list[dict[str, Any]]:
    if status_filter:
        rows = conn.execute(
            """
            SELECT m.*, p.full_name AS recipient_name
            FROM mail_events m
            LEFT JOIN persons p ON p.person_id = m.recipient_person_id
            WHERE m.status = ?
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (status_filter, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT m.*, p.full_name AS recipient_name
            FROM mail_events m
            LEFT JOIN persons p ON p.person_id = m.recipient_person_id
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
