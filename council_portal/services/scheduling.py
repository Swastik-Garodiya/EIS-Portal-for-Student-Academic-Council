from datetime import timedelta
from council_portal.config import ALL_GRADES
from council_portal.domain import validate_date_iso, week_monday


def candidates(conn, year, role, grade, day=""):
    if grade not in ALL_GRADES or role not in {"mentor", "curator", "analyst"}:
        raise ValueError("Choose a valid grade and post.")
    lower, upper = (grade + 1, 12) if role == "analyst" else (grade, min(12, grade + 2))
    params = []
    workload = "0"
    if role == "mentor":
        monday = week_monday(validate_date_iso(day))
        workload = """(SELECT count(*) FROM mentoring_meetings m WHERE m.assigned_mentor_id=p.person_id
                    AND m.meeting_date BETWEEN ? AND ? AND m.status <> 'cancelled')"""
        params = [monday.isoformat(), (monday + timedelta(days=6)).isoformat()]
    elif role == "curator":
        workload = "(SELECT count(*) FROM chapter_tasks t WHERE t.curator_person_id=p.person_id AND t.status<>'complete')"
    order = "workload,r.grade" if role == "mentor" else "r.grade,workload"
    rows = conn.execute(
        f"""SELECT p.person_id,p.full_name,r.grade,r.section,{workload} AS workload
        FROM persons p JOIN role_assignments r ON r.person_id=p.person_id
        WHERE r.academic_year=? AND r.role_code=? AND p.is_active=1 AND r.is_active=1
        AND r.grade BETWEEN ? AND ? ORDER BY {order},p.full_name,p.person_id""",
        (*params, year, role, lower, upper),
    ).fetchall()
    return [dict(r) for r in rows]


def require_candidate(req, role):
    grade = int(req.form_one("grade"))
    rows = candidates(req.conn, req.config.academic_year, role, grade, req.form_one("date"))
    if req.form_one(role) not in {r["person_id"] for r in rows}:
        raise ValueError("Choose an eligible member for this grade.")
    return grade
