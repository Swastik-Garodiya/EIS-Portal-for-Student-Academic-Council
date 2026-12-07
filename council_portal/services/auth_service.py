"""Authentication, RBAC, leadership inspection, senior account resets, audit log, and My Activity."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from council_portal.config import ROLE_DEFINITIONS, SENIOR_ROLES, PortalConfig
from council_portal.db import transaction, utc_now_iso
from council_portal.security import check_rate_limit, generate_token, hash_password, reset_rate_limit, verify_password


@dataclass
class UserContext:
    person_id: str
    sr_number: str
    council_id: str
    full_name: str
    email: str
    photo_url: str
    is_active: bool
    is_backend_operator: bool
    roles: list[dict[str, Any]]
    active_role_code: str
    csrf_token: str
    session_id: str
    # Leadership inspection: actor_person_id is always the real signed-in leader;
    # inspected_person is set when viewing another member's workspace in viewing/acting mode.
    inspected_person: dict[str, Any] | None = None

    @property
    def role_codes(self) -> set[str]:
        return {r["role_code"] for r in self.roles}

    @property
    def is_senior(self) -> bool:
        return bool(self.role_codes & SENIOR_ROLES)

    @property
    def is_leadership(self) -> bool:
        return self.is_senior

    @property
    def effective_person_id(self) -> str:
        return self.inspected_person["person_id"] if self.inspected_person else self.person_id

    @property
    def effective_roles(self) -> list[dict[str, Any]]:
        return self.inspected_person["roles"] if self.inspected_person else self.roles

    @property
    def effective_role_codes(self) -> set[str]:
        return {r["role_code"] for r in self.effective_roles}

    def has_role(self, *codes: str) -> bool:
        return bool(self.role_codes & set(codes))

    def has_effective_role(self, *codes: str) -> bool:
        return bool(self.effective_role_codes & set(codes))

    def section_scopes(self) -> list[tuple[int, str]]:
        scopes: list[tuple[int, str]] = []
        for r in self.effective_roles:
            if r["role_code"] in {"class_rep", "grade_rep"} and r["grade"] is not None and r["section"]:
                scopes.append((int(r["grade"]), str(r["section"])))
        return scopes

    def grade_scopes(self) -> list[int]:
        grades: list[int] = []
        for r in self.effective_roles:
            if r["role_code"] == "grade_rep" and r["grade"] is not None:
                grades.append(int(r["grade"]))
        return grades


def record_audit(
    conn: sqlite3.Connection,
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
    conn: sqlite3.Connection,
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
    conn: sqlite3.Connection,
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


def load_person_with_roles(conn: sqlite3.Connection, person_id: str, academic_year: str) -> dict[str, Any] | None:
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
    person_dict["roles"] = [dict(r) for r in roles]
    return person_dict


def authenticate_user(
    conn: sqlite3.Connection,
    config: PortalConfig,
    council_id: str,
    password: str,
    client_ip: str = "127.0.0.1",
) -> tuple[dict[str, Any] | None, str]:
    """Authenticate by council_id + password with rate limiting. Returns (session_info, error_msg)."""
    cid = (council_id or "").strip()
    allowed, retry_after = check_rate_limit(
        conn,
        f"login:{client_ip}:{cid.lower()}",
        config.login_rate_limit_attempts,
        config.login_rate_limit_window_seconds,
    )
    if not allowed:
        return None, f"Too many login attempts. Try again in {retry_after} seconds."

    person = conn.execute("SELECT * FROM persons WHERE council_id = ?", (cid,)).fetchone()
    if not person or not verify_password(password or "", person["password_hash"]):
        return None, "Invalid council ID or password."
    if not person["is_active"]:
        return None, "This council account has been deactivated. Contact a General Secretary or Academic Head."

    roles = conn.execute(
        """
        SELECT role_code FROM role_assignments
        WHERE person_id = ? AND academic_year = ? AND is_active = 1
        """,
        (person["person_id"], config.academic_year),
    ).fetchall()
    if not roles and not person["is_backend_operator"]:
        return None, "No active council post assigned for the current academic year."

    reset_rate_limit(conn, f"login:{client_ip}:{cid.lower()}")

    session_id = generate_token(24)
    csrf_token = generate_token(18)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=config.session_ttl_hours)

    with transaction(conn):
        conn.execute(
            """
            INSERT INTO sessions (session_id, person_id, csrf_token, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                session_id,
                person["person_id"],
                csrf_token,
                now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
        record_audit(
            conn,
            actor_person_id=person["person_id"],
            action="login",
            entity_type="session",
            entity_id=session_id,
            summary="Signed in with council credentials",
        )

    return {
        "session_id": session_id,
        "csrf_token": csrf_token,
        "person_id": person["person_id"],
    }, ""


def resolve_user_context(
    conn: sqlite3.Connection,
    config: PortalConfig,
    session_id: str | None,
    active_role_override: str | None = None,
    inspect_person_id: str | None = None,
) -> UserContext | None:
    if not session_id:
        return None
    sess = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    if not sess:
        return None

    now_iso = utc_now_iso()
    if sess["expires_at"] < now_iso:
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        return None

    person = load_person_with_roles(conn, sess["person_id"], config.academic_year)
    if not person or not person["is_active"]:
        return None
    if not person["roles"] and not person["is_backend_operator"]:
        return None

    role_codes = [r["role_code"] for r in person["roles"]]
    active_role = active_role_override if active_role_override in role_codes else (role_codes[0] if role_codes else "backend_operator")

    ctx = UserContext(
        person_id=person["person_id"],
        sr_number=person["sr_number"],
        council_id=person["council_id"],
        full_name=person["full_name"],
        email=person["email"],
        photo_url=person["photo_url"],
        is_active=bool(person["is_active"]),
        is_backend_operator=bool(person["is_backend_operator"]),
        roles=person["roles"],
        active_role_code=active_role,
        csrf_token=sess["csrf_token"],
        session_id=session_id,
    )

    if inspect_person_id and inspect_person_id != ctx.person_id:
        if not ctx.is_leadership:
            return ctx
        target = load_person_with_roles(conn, inspect_person_id, config.academic_year)
        if target:
            ctx.inspected_person = target
    return ctx


def logout_session(conn: sqlite3.Connection, session_id: str) -> None:
    if session_id:
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))


def search_accounts(
    conn: sqlite3.Connection,
    academic_year: str,
    *,
    query: str = "",
    role_code: str = "",
    access_level: str = "",
    active_filter: str = "",
) -> list[dict[str, Any]]:
    """Search account directory by SR number, name, council ID, post, or access level."""
    rows = conn.execute("SELECT * FROM persons ORDER BY full_name ASC").fetchall()
    results: list[dict[str, Any]] = []
    q = (query or "").strip().lower()

    for p in rows:
        roles = conn.execute(
            """
            SELECT assignment_id, role_code, cell, grade, section, is_active
            FROM role_assignments
            WHERE person_id = ? AND academic_year = ?
            ORDER BY assignment_id
            """,
            (p["person_id"], academic_year),
        ).fetchall()
        role_dicts = [dict(r) for r in roles]
        active_roles = [r for r in role_dicts if r["is_active"]]
        role_codes_set = {r["role_code"] for r in active_roles}
        is_senior = bool(role_codes_set & SENIOR_ROLES)

        if active_filter == "active" and not p["is_active"]:
            continue
        if active_filter == "inactive" and p["is_active"]:
            continue
        if role_code and role_code not in role_codes_set:
            continue
        if access_level == "senior" and not is_senior:
            continue
        if access_level == "secretary" and not any(rc.endswith("_sec") for rc in role_codes_set):
            continue
        if access_level == "member" and (is_senior or any(rc.endswith("_sec") for rc in role_codes_set)):
            continue

        if q:
            role_labels = " ".join(ROLE_DEFINITIONS.get(r["role_code"], {}).get("label", r["role_code"]) for r in active_roles).lower()
            haystack = f"{p['sr_number']} {p['full_name']} {p['council_id']} {p['email']} {role_labels}".lower()
            if q not in haystack:
                continue

        entry = dict(p)
        entry["roles"] = active_roles
        entry["is_senior"] = is_senior
        results.append(entry)
    return results


def reset_member_password(
    conn: sqlite3.Connection,
    config: PortalConfig,
    *,
    actor_person_id: str | None,
    target_person_id: str,
    new_password: str,
    via_backend_operator: bool = False,
    client_ip: str = "127.0.0.1",
) -> None:
    """Reset password enforcing: senior account reset requires another authorised senior or backend operator."""
    allowed, retry_after = check_rate_limit(
        conn,
        f"reset:{client_ip}:{actor_person_id or 'cli'}",
        10,
        300,
    )
    if not allowed:
        raise ValueError(f"Rate limit exceeded for password resets. Retry in {retry_after} seconds.")

    target = load_person_with_roles(conn, target_person_id, config.academic_year)
    if not target:
        raise ValueError("Target account not found.")

    target_is_senior = any(r["role_code"] in SENIOR_ROLES for r in target["roles"])

    if not via_backend_operator:
        if not actor_person_id:
            raise PermissionError("Authorised actor required.")
        actor = load_person_with_roles(conn, actor_person_id, config.academic_year)
        if not actor or not actor["is_active"]:
            raise PermissionError("Actor account is inactive.")
        actor_is_senior = any(r["role_code"] in SENIOR_ROLES for r in actor["roles"])
        actor_is_backend = bool(actor["is_backend_operator"])

        if not actor_is_senior and not actor_is_backend:
            raise PermissionError("Only General Secretaries, Academic Head, Presidents, or a backend operator can reset passwords.")

        if target_is_senior:
            # Rule: "A senior account reset requires another authorised senior or an authorised backend operator."
            if actor_person_id == target_person_id and not actor_is_backend:
                raise PermissionError("A senior account reset requires another authorised senior or an authorised backend operator.")
            if not (actor_is_senior and actor_person_id != target_person_id) and not actor_is_backend:
                raise PermissionError("A senior account reset requires another authorised senior or an authorised backend operator.")

    new_hash = hash_password(new_password)
    with transaction(conn):
        conn.execute(
            "UPDATE persons SET password_hash = ?, updated_at = ? WHERE person_id = ?",
            (new_hash, utc_now_iso(), target_person_id),
        )
        # Invalidate existing sessions for target on password reset
        conn.execute("DELETE FROM sessions WHERE person_id = ?", (target_person_id,))
        record_audit(
            conn,
            actor_person_id=actor_person_id,
            action="password_reset",
            entity_type="person",
            entity_id=target_person_id,
            changed_fields={"via_backend_operator": via_backend_operator, "target_is_senior": target_is_senior},
            summary=f"Password reset for {target['council_id']}",
        )


def set_account_active(
    conn: sqlite3.Connection,
    config: PortalConfig,
    *,
    actor_person_id: str,
    target_person_id: str,
    is_active: bool,
) -> None:
    actor = load_person_with_roles(conn, actor_person_id, config.academic_year)
    if not actor or not actor["is_active"]:
        raise PermissionError("Actor inactive.")
    if not any(r["role_code"] in SENIOR_ROLES for r in actor["roles"]) and not actor["is_backend_operator"]:
        raise PermissionError("Only leadership or backend operators can activate/deactivate accounts.")
    target = load_person_with_roles(conn, target_person_id, config.academic_year)
    if not target:
        raise ValueError("Target account not found.")
    target_is_senior = any(r["role_code"] in SENIOR_ROLES for r in target["roles"])
    if target_is_senior and actor_person_id == target_person_id and not is_active:
        raise PermissionError("Cannot deactivate your own senior account.")

    with transaction(conn):
        conn.execute(
            "UPDATE persons SET is_active = ?, updated_at = ? WHERE person_id = ?",
            (1 if is_active else 0, utc_now_iso(), target_person_id),
        )
        if not is_active:
            conn.execute("DELETE FROM sessions WHERE person_id = ?", (target_person_id,))
        record_audit(
            conn,
            actor_person_id=actor_person_id,
            action="account_status_change",
            entity_type="person",
            entity_id=target_person_id,
            changed_fields={"is_active": is_active},
            summary=f"{'Activated' if is_active else 'Deactivated'} account {target['council_id']}",
        )


def upsert_roster_member(
    conn: sqlite3.Connection,
    *,
    actor_person_id: str | None,
    sr_number: str,
    council_id: str,
    full_name: str,
    email: str,
    academic_year: str,
    roles: list[dict[str, Any]],
    password: str = "Council@2026",
) -> str:
    """Idempotently add or update a council member and their role assignments, preserving person_id across rollovers."""
    now = utc_now_iso()
    existing = conn.execute(
        "SELECT person_id FROM persons WHERE sr_number = ? OR council_id = ?",
        (sr_number.strip(), council_id.strip()),
    ).fetchone()
    if existing:
        person_id = existing["person_id"]
        conn.execute(
            "UPDATE persons SET full_name = ?, email = ?, updated_at = ? WHERE person_id = ?",
            (full_name.strip(), email.strip(), now, person_id),
        )
    else:
        person_id = f"PER-{uuid.uuid4().hex[:8].upper()}"
        conn.execute(
            """
            INSERT INTO persons (
                person_id, sr_number, council_id, full_name, email, photo_url,
                password_hash, is_active, is_backend_operator, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', ?, 1, 0, ?, ?)
            """,
            (person_id, sr_number.strip(), council_id.strip(), full_name.strip(), email.strip(), hash_password(password), now, now),
        )

    for r in roles:
        rc = r["role_code"]
        if rc not in ROLE_DEFINITIONS:
            raise ValueError(f"Unknown role code: {rc}")
        cell = ROLE_DEFINITIONS[rc]["cell"]
        grade_val = int(r["grade"]) if r.get("grade") not in (None, "") else None
        section_val = str(r["section"]).strip().upper() if r.get("section") not in (None, "") else None
        ex_role = conn.execute(
            """
            SELECT assignment_id FROM role_assignments
            WHERE person_id = ? AND academic_year = ? AND role_code = ?
              AND COALESCE(grade, -1) = COALESCE(?, -1)
              AND COALESCE(section, '') = COALESCE(?, '')
            """,
            (person_id, academic_year, rc, grade_val, section_val),
        ).fetchone()
        if not ex_role:
            conn.execute(
                """
                INSERT INTO role_assignments (
                    assignment_id, person_id, academic_year, role_code, cell,
                    grade, section, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (f"RA-{uuid.uuid4().hex[:10].upper()}", person_id, academic_year, rc, cell, grade_val, section_val, now, now),
            )
        else:
            conn.execute(
                "UPDATE role_assignments SET is_active = 1, updated_at = ? WHERE assignment_id = ?",
                (now, ex_role["assignment_id"]),
            )

    record_audit(
        conn,
        actor_person_id=actor_person_id,
        action="roster_upsert",
        entity_type="person",
        entity_id=person_id,
        changed_fields={"academic_year": academic_year, "roles": roles},
        summary=f"Roster updated for {full_name} ({sr_number})",
    )
    return person_id


def get_my_activity(conn: sqlite3.Connection, person_id: str, limit: int = 80) -> list[dict[str, Any]]:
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


def get_audit_logs(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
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
