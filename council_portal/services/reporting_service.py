"""Role-scoped events and the three review datasets."""

import json
from council_portal.config import ROLE_DEFINITIONS
from council_portal.services import storage

CELLS = {
    "student_support": ("Student Support", "mentor", "student_support_sec"),
    "academic_resources": ("Academic Resources", "curator", "resource_sec"),
    "research_and_insights": ("Research and Insights", "analyst", "research_sec"),
}
COMMON = [
    "Date",
    "Period",
    "SR Number",
    "Name",
    "Class & Section",
    "Post",
    "Venue",
    "Target Grade",
    "Subject",
    "Chapter",
    "Topic",
]
HEADERS = {
    "student_support": COMMON + ["Total Attendees", "Attendee Names", "Feedback"],
    "research_and_insights": COMMON + ["Observation Report"],
    "academic_resources": [
        "Grade",
        "Subject",
        "Chapter",
        "Subtopic",
        "SR Number",
        "Curator Name",
        "Class & Section",
        "Status",
        "Deadline",
        "Submitted Date",
    ],
}


def qa(raw):
    return "\n".join(f"{q}\n{a}" for q, a in json.loads(raw or "{}").items())


def feedback_answers(row):
    result = json.loads(row["answers_json"])
    if result:
        return result
    labels = {
        "q1_alone_count": "Could answer independently",
        "q1_little_help_count": "Needed a little help",
        "q1_showing_count": "Needed a demonstration",
        "q2_explanation_notes": "Explanation",
        "q3_qa_outcome": "Questions and answers",
        "q3_notes": "Discussion notes",
        "q4_activity_notes": "Activity",
        "q5_keep_change_notes": "What to keep or change",
    }
    return {label: row[key] for key, label in labels.items() if row[key] is not None and row[key] != ""}


def mentoring_status(status):
    return {"scheduled": "Pending", "clash_reported": "Pending", "cancelled": "Cancelled", "done": "Completed"}[status]


def events(req, cell, start="", end=""):
    _, role, secretary = CELLS[cell]
    if not req.ctx.is_senior and not req.ctx.has_role(secretary, role):
        return []
    if cell == "student_support":
        source = """mentoring_meetings m JOIN mentoring_series a ON a.series_id=m.series_id"""
        projection = """m.meeting_date AS day,m.slot,m.venue,a.chapter,a.topic,m.status,m.meeting_id AS id,
                        a.attendee_names_json AS attendees,a.planned_headcount AS total, m.version, a.sections_json"""
        owner, day = "m.assigned_mentor_id", "m.meeting_date"
    elif cell == "research_and_insights":
        source = "observation_visits a"
        projection = """a.visit_date AS day,a.slot,a.classroom AS venue,'' AS chapter,'' AS topic,a.status,
                        a.visit_id AS id,a.answers_json,a.section AS observed_section,a.prompt1_learning,a.prompt2_helped,a.prompt3_stuck_easy,a.prompt4_repeated_changed,a.prompt5_try_next"""
        owner, day = "a.analyst_person_id", "a.visit_date"
    else:
        source = """chapter_tasks t JOIN curriculum_assignments a ON a.assignment_id=t.assignment_id
                    JOIN curriculum_chapters c ON c.chapter_id=t.chapter_id"""
        projection = """a.deadline AS day,'Deadline' AS slot,'' AS venue,c.chapter_title AS chapter,'' AS topic,
                        t.status,t.chapter_task_id AS id,t.chapter_id,a.concept_ids_json"""
        owner, day = "t.curator_person_id", "a.deadline"
    sql = f"""SELECT {projection},p.full_name,p.sr_number,r.grade AS member_grade,r.section AS member_section,
              a.grade,a.subject FROM {source} JOIN persons p ON p.person_id={owner}
              LEFT JOIN role_assignments r ON r.assignment_id=(SELECT rr.assignment_id FROM role_assignments rr
              WHERE rr.person_id=p.person_id AND rr.academic_year=a.academic_year AND rr.role_code=?
              ORDER BY rr.is_active DESC,rr.assignment_id LIMIT 1) WHERE a.academic_year=?"""
    params = [role, req.config.academic_year]
    if start:
        sql += f" AND {day} BETWEEN ? AND ?"
        params.extend([start, end])
    if not req.ctx.is_senior and not req.ctx.has_role(secretary):
        sql += f" AND {owner}=?"
        params.append(req.ctx.person_id)
    rows = [dict(r) for r in req.conn.execute(sql + " ORDER BY day,slot,p.full_name,id", params).fetchall()]
    for row in rows:
        if cell == "research_and_insights" and not json.loads(row["answers_json"]):
            historical = dict(
                zip(
                    (
                        "What were students learning?",
                        "What helped?",
                        "What was difficult or easy?",
                        "What was repeated or changed?",
                        "What could be tried next?",
                    ),
                    (
                        row[k]
                        for k in (
                            "prompt1_learning",
                            "prompt2_helped",
                            "prompt3_stuck_easy",
                            "prompt4_repeated_changed",
                            "prompt5_try_next",
                        )
                    ),
                )
            )
            row["answers_json"] = json.dumps({k: v for k, v in historical.items() if v})
        row["post"] = ROLE_DEFINITIONS[role]["label"]
        row["class_section"] = f"{row['member_grade'] or ''} {row['member_section'] or ''}".strip()
    return rows


def review(req, cell):
    rows = []
    headers = HEADERS[cell].copy()
    for e in events(req, cell):
        if cell == "academic_resources":
            selected = json.loads(e["concept_ids_json"])
            resources = req.conn.execute(
                """SELECT i.concept_ids_json,v.external_url,v.stored_file_path,s.submitted_at
                FROM resource_items i JOIN resource_item_versions v ON v.item_id=i.item_id AND v.version_num=i.current_version_num
                JOIN resource_submissions s ON s.submission_id=v.submission_batch_id
                WHERE i.chapter_task_id=? AND i.status NOT IN ('declined','withdrawn') ORDER BY i.created_at,i.item_id""",
                (e["id"],),
            ).fetchall()
            concepts = req.conn.execute(
                "SELECT * FROM curriculum_concepts WHERE chapter_id=? ORDER BY concept_order",
                (e["chapter_id"],),
            ).fetchall()
            for concept in concepts or [dict(concept_id=None, concept_title="")]:
                cid = concept["concept_id"]
                if selected and cid not in selected:
                    continue
                links, dates = [], []
                for r in resources:
                    ids = json.loads(r["concept_ids_json"])
                    if ids and cid not in ids:
                        continue
                    url = r["external_url"] or (
                        storage.public_url(req.config, r["stored_file_path"]) if r["stored_file_path"] else ""
                    )
                    if url:
                        links.append(url)
                        dates.append(r["submitted_at"][:10])
                rows.append(
                    [
                        e["grade"],
                        e["subject"],
                        e["chapter"],
                        concept["concept_title"],
                        e["sr_number"],
                        e["full_name"],
                        e["class_section"],
                        e["status"],
                        e["day"],
                        max(dates, default=""),
                        *links,
                    ]
                )
        else:
            row = [
                e[k]
                for k in (
                    "day",
                    "slot",
                    "sr_number",
                    "full_name",
                    "class_section",
                    "post",
                    "venue",
                    "grade",
                    "subject",
                    "chapter",
                    "topic",
                )
            ]
            if cell == "research_and_insights":
                row.append(qa(e["answers_json"]))
            else:
                feedback = req.conn.execute(
                    "SELECT * FROM mentoring_feedback_tasks WHERE meeting_id=? AND status='submitted' ORDER BY section",
                    (e["id"],),
                ).fetchall()
                counts = [
                    f["actual_attended_count"] for f in feedback if f["actual_attended_count"] is not None
                ]
                row += [
                    sum(counts) if counts else e["total"],
                    ", ".join(json.loads(e["attendees"])),
                    "\n".join(qa(json.dumps(feedback_answers(f))) for f in feedback),
                ]
            rows.append(row)
    extra = max((len(r) - len(headers) for r in rows), default=0)
    headers.extend(f"Resource {i + 1}" for i in range(extra))
    return headers, [r + [""] * (len(headers) - len(r)) for r in rows]
