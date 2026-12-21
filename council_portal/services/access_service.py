"""Initial-tasks-first access and member login activity.

While the council-wide switch is on, members with a starter task (mentors, curators, analysts,
class and grade reps) see only that task until a President or General Secretary unlocks their
full dashboard. Secretaries and admins always see everything, because they run the initial tasks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from council_portal.config import SECRETARY_ROLES
from council_portal.db import DbConnection, get_setting, utc_now_iso

MODE_KEY = "access.initial_tasks_first"
LOCKABLE_ROLES = ("mentor", "analyst", "curator", "class_rep", "grade_rep")
# Who runs the portal: President first, then the two General Secretaries (and the Academic Head as staff).
ACCESS_ADMIN_ROLES = {"president", "general_sec", "academic_head"}
ONLINE_MINUTES = 15
SEEN_EVERY_SECONDS = 60

# Pages a locked member still needs for their own initial task.
ALWAYS_OPEN = ("/", "/activity", "/logout", "/change-password", "/council/initial-tasks")
TASK_PAGES = {
    "mentor": ("/council/tutor-test",),
    "curator": ("/council/curriculum/tasks/", "/council/curriculum/items/", "/council/curriculum/versions/",
                "/council/files/"),
}


def initial_first_on(conn: DbConnection) -> bool:
    return get_setting(conn, MODE_KEY, "on") != "off"


def is_unlocked(conn: DbConnection, year: str, person_id: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM member_unlocks WHERE academic_year=? AND person_id=?", (year, person_id)).fetchone())


def is_locked(conn: DbConnection, year: str, ctx) -> bool:
    """True when this member should see only their initial task."""
    codes = ctx.role_codes
    if ctx.is_senior or codes & SECRETARY_ROLES or not codes & set(LOCKABLE_ROLES):
        return False
    return initial_first_on(conn) and not is_unlocked(conn, year, ctx.person_id)


def path_allowed_when_locked(path: str, role_codes: set[str]) -> bool:
    if path in ALWAYS_OPEN or path.startswith("/council/initial-tasks/"):
        return True
    for role in role_codes:
        for prefix in TASK_PAGES.get(role, ()):
            if path == prefix.rstrip("/") or path.startswith(prefix.rstrip("/") + "/"):
                return True
    return False


def can_manage_access(ctx) -> bool:
    return bool(ctx.role_codes & ACCESS_ADMIN_ROLES)


def touch_session(conn: DbConnection, session_id: str, last_seen: str) -> None:
    """Record that the member is using the portal, at most once a minute per session."""
    now = datetime.now(timezone.utc)
    if last_seen:
        try:
            seen = datetime.strptime(last_seen, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if (now - seen).total_seconds() < SEEN_EVERY_SECONDS:
                return
        except ValueError:
            pass
    conn.execute("UPDATE sessions SET last_seen_at=? WHERE session_id=?",
                 (now.strftime("%Y-%m-%dT%H:%M:%SZ"), session_id))


def login_activity(conn: DbConnection, year: str, roles=None) -> list[dict]:
    """One row per member and post: first login, last login, last seen and whether they are online now."""
    online_after = (datetime.now(timezone.utc) - timedelta(minutes=ONLINE_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    where, params = "", [year]
    if roles is not None:
        if not roles:
            return []
        where = f" AND ra.role_code IN ({','.join('?' for _ in roles)})"
        params += list(roles)
    rows = conn.execute(
        f"""SELECT p.person_id,p.full_name,p.email,ra.role_code,ra.cell,ra.grade,ra.section,
        (SELECT MIN(a.created_at) FROM audit_logs a WHERE a.actor_person_id=p.person_id AND a.action='login') AS first_login,
        (SELECT MAX(a.created_at) FROM audit_logs a WHERE a.actor_person_id=p.person_id AND a.action='login') AS last_login,
        (SELECT COUNT(*) FROM audit_logs a WHERE a.actor_person_id=p.person_id AND a.action='login') AS logins,
        (SELECT MAX(s.last_seen_at) FROM sessions s WHERE s.person_id=p.person_id AND s.expires_at>=?) AS last_seen,
        (SELECT u.unlocked_at FROM member_unlocks u WHERE u.academic_year=ra.academic_year AND u.person_id=p.person_id) AS unlocked_at
        FROM role_assignments ra JOIN persons p ON p.person_id=ra.person_id
        WHERE ra.academic_year=? AND ra.is_active=1 AND p.is_active=1{where}
        ORDER BY p.full_name,ra.role_code""",
        [utc_now_iso()] + params,
    ).fetchall()
    out = []
    for r in rows:
        row = dict(r)
        row["online"] = bool(row["last_seen"] and row["last_seen"] >= online_after)
        out.append(row)
    return out
