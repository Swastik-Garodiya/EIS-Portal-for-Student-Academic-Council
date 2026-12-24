from uuid import uuid4

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, ROLE_DEFINITIONS, SENIOR_ROLES, STAFF_ROLES
from council_portal.db import transaction, utc_now_iso
from council_portal.security import normalize_email
from council_portal.services.auth_service import load_person_with_roles, record_audit
from council_portal.services.mail_service import enqueue_mail_events


def save_member(
    conn, config, *, role, email, sr_no="", name="", grade="", section="",
    person_id=None, assignment_id=None,
):
    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute("LOCK TABLE persons IN SHARE ROW EXCLUSIVE MODE")
        return write_member(conn, config, role=role, email=email, sr_no=sr_no,
                            name=name, grade=grade, section=section, person_id=person_id,
                            assignment_id=assignment_id)


def write_member(
    conn, config, *, role, email, sr_no="", name="", grade="", section="",
    person_id=None, assignment_id=None, send_welcome: bool = True,
):
    """Create or update an account within the caller's transaction."""
    labels = {info["label"].lower(): code for code, info in ROLE_DEFINITIONS.items()}
    role = labels.get(role.strip().lower(), role)
    if role not in ROLE_DEFINITIONS:
        raise ValueError("Choose a council post.")
    email, name = normalize_email(email), name.strip()
    new = not person_id
    person_id = person_id or uuid4().hex
    if not new:
        old = conn.execute(
            """SELECT p.full_name FROM role_assignments r JOIN persons p ON p.person_id=r.person_id
               WHERE r.assignment_id=? AND r.person_id=? AND r.academic_year=? AND r.is_active=1""",
            (assignment_id, person_id, config.academic_year),
        ).fetchone()
        if not old:
            raise ValueError("Member post no longer exists.")
    staff = role in STAFF_ROLES
    if staff:
        sr_no, grade, section = "staff:" + person_id, None, None
        name = name or (email if new else old["full_name"])
    else:
        sr_no, section = sr_no.strip(), section.strip().upper()
        if (not str(grade).isdigit() or int(grade) not in ALL_GRADES or section not in DEFAULT_SECTIONS
                or not sr_no or sr_no.lower().startswith("staff:") or not name):
            raise ValueError("Enter the student's name, SR Number, grade and section.")
        grade = int(grade)
    if conn.execute(
        "SELECT 1 FROM persons WHERE (lower(trim(email))=? OR sr_number=?) AND person_id<>?",
        (email, sr_no, person_id),
    ).fetchone():
        raise ValueError("This email address or SR Number is already registered.")
    now = utc_now_iso()
    if new:
        conn.execute(
            "INSERT INTO persons(person_id,sr_number,email,full_name,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (person_id, sr_no, email, name, now, now),
        )
        conn.execute(
            """INSERT INTO role_assignments
               (assignment_id,person_id,academic_year,role_code,cell,grade,section,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (uuid4().hex, person_id, config.academic_year, role, ROLE_DEFINITIONS[role]["cell"],
             grade, section, now, now),
        )
        if send_welcome:
            enqueue_mail_events(
                conn, config,
                event_type="member_welcome",
                event_key=f"welcome:{person_id}:{config.academic_year}",
                recipient_person_ids=[person_id],
                subject=f"Welcome to the Student Academic Council ({ROLE_DEFINITIONS[role]['label']})",
                next_action="Sign in with your registered Google account to view your dashboard and initial task.",
                deep_link="/activity",
                details_lines=[f"Post: {ROLE_DEFINITIONS[role]['label']} ({ROLE_DEFINITIONS[role]['cell']})"],
            )
    else:
        conn.execute(
            "UPDATE persons SET sr_number=?,email=?,full_name=?,updated_at=? WHERE person_id=?",
            (sr_no, email, name, now, person_id),
        )
        conn.execute(
            "UPDATE role_assignments SET role_code=?,cell=?,grade=?,section=?,updated_at=? WHERE assignment_id=?",
            (role, ROLE_DEFINITIONS[role]["cell"], grade, section, now, assignment_id),
        )
        conn.execute("DELETE FROM sessions WHERE person_id=?", (person_id,))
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
        record_audit(conn, actor_person_id=actor.person_id, action="member_removed", entity_type="person",
                     entity_id=person_id, effective_owner_person_id=person_id)
