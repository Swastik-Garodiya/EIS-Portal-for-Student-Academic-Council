"""Authentication, council roles, audit records and personal activity."""

from __future__ import annotations

import json
from council_portal.config import ROLE_DEFINITIONS, SENIOR_ROLES, PortalConfig
from council_portal.db import DbConnection, transaction, utc_now_iso
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from council_portal.services.access_service import is_locked, touch_session
from council_portal.security import (
    check_rate_limit,
    generate_token,
    normalize_email,
    reset_rate_limit,
)


@dataclass
class UserContext:
    person_id: str
    sr_number: str
    full_name: str
    email: str
    photo_url: str
    is_active: bool
    is_backend_operator: bool
    roles: list[dict[str, Any]]
    active_role_code: str
    csrf_token: str
    session_id: str
    locked: bool = False

    @property
    def role_codes(self) -> set[str]:
        return {r["role_code"] for r in self.roles}

    @property
    def is_senior(self) -> bool:
        return bool(self.role_codes & SENIOR_ROLES)

    def has_role(self, *codes: str) -> bool:
        return bool(self.role_codes & set(codes))

    def section_scopes(self) -> list[tuple[int, str]]:
        scopes: list[tuple[int, str]] = []
        for r in self.roles:
            if r["role_code"] in {"class_rep", "grade_rep"} and r["grade"] is not None and r["section"]:
                scopes.append((int(r["grade"]), str(r["section"])))
        return scopes

    def grade_scopes(self) -> list[int]:
        grades: list[int] = []
        for r in self.roles:
            if r["role_code"] == "grade_rep" and r["grade"] is not None:
                grades.append(int(r["grade"]))
        return grades


def record_audit(
    conn: DbConnection,
    *,
    actor_person_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    changed_fields: dict[str, Any] | None = None,
    summary: str = "",
    effective_owner_person_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (
            created_at, actor_person_id, effective_owner_person_id,
            action, entity_type, entity_id, changed_fields_json, summary
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            utc_now_iso(),
            actor_person_id,
            effective_owner_person_id or actor_person_id,
            action,
            entity_type,
            entity_id,
            json.dumps(changed_fields or {}, ensure_ascii=False),
            summary,
        ),
    )


def record_activity(
    conn: DbConnection,
    *,
    person_id: str,
    action_label: str,
    entity_type: str,
    entity_id: str,
    link_url: str,
    current_state: str,
    outcome: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO activity_entries (
            person_id, created_at, action_label, entity_type, entity_id,
            link_url, current_state, outcome
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (person_id, utc_now_iso(), action_label, entity_type, entity_id, link_url, current_state, outcome),
    )


def update_activity_state(
    conn: DbConnection,
    *,
    entity_type: str,
    entity_id: str,
    current_state: str,
    outcome: str | None = None,
) -> None:
    if outcome is not None:
        conn.execute(
            """
            UPDATE activity_entries
            SET current_state = ?, outcome = ?
            WHERE entity_type = ? AND entity_id = ?
            """,
            (current_state, outcome, entity_type, entity_id),
        )
    else:
        conn.execute(
            """
            UPDATE activity_entries
            SET current_state = ?
            WHERE entity_type = ? AND entity_id = ?
            """,
            (current_state, entity_type, entity_id),
        )


def load_person_with_roles(conn: DbConnection, person_id: str, academic_year: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM persons WHERE person_id = ?", (person_id,)).fetchone()
    if not row:
        return None
    roles = conn.execute(
        """
        SELECT assignment_id, academic_year, role_code, cell, grade, section, is_active
        FROM role_assignments
        WHERE person_id = ? AND academic_year = ? AND is_active = 1
        ORDER BY assignment_id
        """,
        (person_id, academic_year),
    ).fetchall()
    person_dict = dict(row)
    person_dict["roles"] = [dict(r) for r in roles if r["role_code"] in ROLE_DEFINITIONS]
    return person_dict


def _has_active_role(conn: DbConnection, person_id: str, academic_year: str) -> bool:
    roles = conn.execute(
        """
        SELECT role_code FROM role_assignments
        WHERE person_id = ? AND academic_year = ? AND is_active = 1
        """,
        (person_id, academic_year),
    ).fetchall()
    return any(r["role_code"] in ROLE_DEFINITIONS for r in roles)


def _create_user_session(
    conn: DbConnection,
    config: PortalConfig,
    person: Any,
) -> dict[str, Any]:
    session_id = generate_token(24)
    csrf_token = generate_token(18)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=config.session_ttl_hours)

    conn.execute(
        """
        INSERT INTO sessions (session_id, person_id, csrf_token, created_at, expires_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            person["person_id"],
            csrf_token,
            now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )
    record_audit(
        conn,
        actor_person_id=person["person_id"],
        action="login",
        entity_type="session",
        entity_id=session_id,
        changed_fields={"method": "google"},
        summary="Signed in with Google",
    )

    return {
        "session_id": session_id,
        "csrf_token": csrf_token,
        "person_id": person["person_id"],
    }


def authenticate_google_user(
    conn: DbConnection,
    config: PortalConfig,
    verified_email: str,
    client_ip: str = "127.0.0.1",
) -> tuple[dict[str, Any] | None, str]:
    """Authenticate a verified Google email if registered, active, with a current council post."""
    try:
        email = normalize_email(verified_email or "")
    except ValueError:
        return None, "not_registered"

    bucket = f"google-login:{client_ip}:{email}"
    allowed, _ = check_rate_limit(
        conn,
        bucket,
        config.login_rate_limit_attempts,
        config.login_rate_limit_window_seconds,
    )
    if not allowed:
        return None, "rate_limited"

    with transaction(conn):
        lock = " FOR UPDATE" if conn.dialect == "postgres" else ""
        matches = conn.execute(
            "SELECT person_id, is_active FROM persons WHERE lower(trim(email)) = ?" + lock, (email,)
        ).fetchall()
        if len(matches) != 1:
            return None, "not_registered"
        person = matches[0]
        if not person["is_active"]:
            return None, "inactive"
        if not _has_active_role(conn, person["person_id"], config.academic_year):
            return None, "no_role"

        reset_rate_limit(conn, bucket)
        return _create_user_session(conn, config, person), ""


def resolve_user_context(
    conn: DbConnection,
    config: PortalConfig,
    session_id: str | None,
    active_role_override: str | None = None,
) -> UserContext | None:
    if not session_id:
        return None
    rows = conn.execute(
        """SELECT s.expires_at, s.last_seen_at, s.csrf_token, p.person_id, p.sr_number,
                  p.full_name, p.email, p.photo_url, p.is_active, p.is_backend_operator,
                  r.assignment_id, r.academic_year, r.role_code, r.cell, r.grade, r.section
           FROM sessions s JOIN persons p ON p.person_id=s.person_id
           LEFT JOIN role_assignments r ON r.person_id=p.person_id AND r.academic_year=? AND r.is_active=1
           WHERE s.session_id=? ORDER BY r.assignment_id""",
        (config.academic_year, session_id),
    ).fetchall()
    if not rows:
        return None
    person = rows[0]
    if person["expires_at"] < utc_now_iso():
        logout_session(conn, session_id)
        return None
    if not person["is_active"]:
        return None

    role_fields = ("assignment_id", "academic_year", "role_code", "cell", "grade", "section", "is_active")
    roles = [{key: row[key] for key in role_fields} for row in rows if row["role_code"] in ROLE_DEFINITIONS]
    if not roles:
        return None
    role_codes = [role["role_code"] for role in roles]
    ctx = UserContext(
        person_id=person["person_id"],
        sr_number=person["sr_number"],
        full_name=person["full_name"],
        email=person["email"],
        photo_url=person["photo_url"],
        is_active=bool(person["is_active"]),
        is_backend_operator=bool(person["is_backend_operator"]),
        roles=roles,
        active_role_code=active_role_override if active_role_override in role_codes else role_codes[0],
        csrf_token=person["csrf_token"],
        session_id=session_id,
    )
    touch_session(conn, session_id, person["last_seen_at"])
    ctx.locked = is_locked(conn, config.academic_year, ctx)
    return ctx


def logout_session(conn: DbConnection, session_id: str) -> None:
    if session_id:
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))


def get_my_activity(conn: DbConnection, person_id: str, limit: int = 80) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM activity_entries
        WHERE person_id = ?
        ORDER BY created_at DESC, activity_id DESC
        LIMIT ?
        """,
        (person_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_audit_logs(conn: DbConnection, limit: int = 100) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT a.*, ap.full_name AS actor_name, op.full_name AS owner_name
        FROM audit_logs a
        LEFT JOIN persons ap ON ap.person_id = a.actor_person_id
        LEFT JOIN persons op ON op.person_id = a.effective_owner_person_id
        ORDER BY a.audit_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]
