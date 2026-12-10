import re
from uuid import uuid4

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, ROLE_DEFINITIONS, SENIOR_ROLES
from council_portal.db import transaction, utc_now_iso
from council_portal.security import hash_password
from council_portal.services.auth_service import load_person_with_roles, record_audit


def save_member(
    conn, config, *, role, sr_no, user_id, name, grade, section, password, person_id=None, assignment_id=None
):
    labels = {info["label"].lower(): code for code, info in ROLE_DEFINITIONS.items()}
    role = labels.get(role.strip().lower(), role)
    user_id, name, sr_no, section = (
        user_id.strip().lower(),
        name.strip(),
        sr_no.strip(),
        section.strip().upper(),
    )
    if role not in ROLE_DEFINITIONS or int(grade) not in ALL_GRADES or section not in DEFAULT_SECTIONS:
        raise ValueError("Choose a council post, grade and section.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.]*@gmail\.com", user_id) or not name or not sr_no:
        raise ValueError("Enter an SR Number, full name and registered Gmail address.")
    encoded = hash_password(password) if password or not person_id else None
    now = utc_now_iso()
    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute("LOCK TABLE persons IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute(
            "SELECT 1 FROM persons WHERE (lower(email)=? OR council_id=? OR sr_number=?) AND person_id<>?",
            (user_id, user_id, sr_no, person_id or ""),
        ).fetchone():
            raise ValueError("This User ID or SR Number is already registered.")
        if person_id:
            old = conn.execute(
                "SELECT role_code FROM role_assignments WHERE assignment_id=? AND person_id=? AND academic_year=? AND is_active=1",
                (assignment_id, person_id, config.academic_year),
            ).fetchone()
            if not old:
                raise ValueError("Member post no longer exists.")
            conn.execute(
                "UPDATE persons SET sr_number=?,council_id=?,email=?,full_name=?,updated_at=? WHERE person_id=?",
                (sr_no, user_id, user_id, name, now, person_id),
            )
            conn.execute(
                "UPDATE role_assignments SET role_code=?, cell=?,grade=?,section=?,updated_at=? WHERE assignment_id=?",
                (role, ROLE_DEFINITIONS[role]["cell"], grade, section, now, assignment_id),
            )
            conn.execute("DELETE FROM password_reset_otps WHERE user_id=?", (person_id,))
            conn.execute("DELETE FROM sessions WHERE person_id=?", (person_id,))
            if encoded:
                conn.execute(
                    "UPDATE persons SET password_hash=?, must_change_password=TRUE WHERE person_id=?",
                    (encoded, person_id),
                )
        else:
            person_id = uuid4().hex
            conn.execute(
                "INSERT INTO persons(person_id,sr_number,council_id,email,full_name,password_hash,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (person_id, sr_no, user_id, user_id, name, encoded, now, now),
            )
            conn.execute(
                "INSERT INTO role_assignments(assignment_id,person_id,academic_year,role_code,cell,grade,section,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    uuid4().hex,
                    person_id,
                    config.academic_year,
                    role,
                    ROLE_DEFINITIONS[role]["cell"],
                    grade,
                    section,
                    now,
                    now,
                ),
            )
    return person_id


def deactivate_member(conn, config, actor, person_id):
    if person_id == actor.person_id:
        raise ValueError("Another council admin must remove your account.")
    now = utc_now_iso()
    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute("LOCK TABLE persons IN SHARE ROW EXCLUSIVE MODE")
        current_actor = load_person_with_roles(conn, actor.person_id, config.academic_year)
        if not current_actor or not current_actor["is_active"] or not (
            SENIOR_ROLES & {r["role_code"] for r in current_actor["roles"]}
        ):
            raise PermissionError("Only a council admin may remove a member.")
        member = load_person_with_roles(conn, person_id, config.academic_year)
        if not member or not member["is_active"] or not member["roles"]:
            raise ValueError("Member is no longer on the council.")
        conn.execute("UPDATE persons SET is_active=0,updated_at=? WHERE person_id=?", (now, person_id))
        conn.execute("UPDATE role_assignments SET is_active=0,updated_at=? WHERE person_id=? AND is_active=1",
                     (now, person_id))
        conn.execute("DELETE FROM sessions WHERE person_id=?", (person_id,))
        conn.execute("DELETE FROM password_reset_otps WHERE user_id=?", (person_id,))
        record_audit(conn, actor_person_id=actor.person_id, action="member_removed", entity_type="person",
                     entity_id=person_id, effective_owner_person_id=person_id)
