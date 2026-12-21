"""Basic Tutor Test: a short timed test on basic concepts from the grades below the student's own.

The computer test is scored automatically. The Student Support Secretary then holds a short
oral check (follow-up questions in person) and records the final result.
"""

import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone

from council_portal.tutor_test_bank import SUBJECTS, starter_questions

QUESTION_COUNT = 20
MINUTES = 25
GRACE_SECONDS = 120  # late saves from a slow lab network are still accepted
LOWEST_GRADE = 3
GRADES_BACK = 4
PASS_PERCENT = 60

SUBJECT_STYLE = {
    "Mathematics": ("grape", "M4 4h16v16H4zM8 8h3M9.5 6.5v3M13 9h3M8 15l3 3M11 15l-3 3M13 15h3M13 18h3"),
    "Science": ("teal", "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M7 15h10"),
    "English": ("coral", "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 19V5M8 7h7M8 11h5"),
    "Social Science": ("sun", "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"),
}

ORAL_CRITERIA = (
    ("explains", "Explains the concept clearly in their own words"),
    ("terms", "Uses correct terms and a good example"),
    ("follow_up", "Handles follow-up questions"),
)

DECISIONS = {"passed": "Passed", "retest": "Retest needed"}


def grade_window(grade):
    """The grades a student in `grade` is tested on: up to four grades below, never below Grade 3."""
    return list(range(max(LOWEST_GRADE, grade - GRADES_BACK), grade))


def member_grade(ctx):
    grades = [r.get("grade") for r in ctx.roles if r.get("grade") is not None]
    return max(int(g) for g in grades) if grades else None


def custom_questions(conn, subject=None):
    sql = "SELECT * FROM tutor_test_questions WHERE is_active=1"
    params = ()
    if subject:
        sql += " AND subject=?"
        params = (subject,)
    return [dict(question_id=r["question_id"], subject=r["subject"], grade=r["grade"], topic=r["topic"],
                 prompt=r["prompt"], options=json.loads(r["options_json"]), answer=r["answer_index"])
            for r in conn.execute(sql + " ORDER BY grade,created_at", params).fetchall()]


def question_pool(conn, subject, grades):
    pool = [q for q in starter_questions() if q["subject"] == subject] + custom_questions(conn, subject)
    return [q for q in pool if q["grade"] in grades]


def build_paper(pool, rng=random):
    """Pick up to QUESTION_COUNT questions, spread evenly over the grades, with options shuffled."""
    by_grade = {}
    for q in pool:
        by_grade.setdefault(q["grade"], []).append(q)
    for questions in by_grade.values():
        rng.shuffle(questions)
    picked = []
    while len(picked) < QUESTION_COUNT and any(by_grade.values()):
        for grade in sorted(by_grade):
            if by_grade[grade] and len(picked) < QUESTION_COUNT:
                picked.append(by_grade[grade].pop())
    paper = []
    for q in sorted(picked, key=lambda q: q["grade"]):
        order = list(range(len(q["options"])))
        rng.shuffle(order)
        paper.append(dict(id=q["question_id"], grade=q["grade"], topic=q["topic"], prompt=q["prompt"],
                          options=[q["options"][i] for i in order], answer=order.index(q["answer"])))
    return paper


def score_paper(paper, answers):
    """Score answers ({question id: chosen option index}); returns totals and a per-grade breakdown."""
    right, by_grade, missed = 0, {}, Counter()
    for q in paper:
        ok = answers.get(q["id"]) == q["answer"]
        right += ok
        row = by_grade.setdefault(q["grade"], [0, 0])
        row[0] += ok
        row[1] += 1
        if not ok:
            missed[q["topic"]] += 1
    return dict(score=right, total=len(paper), by_grade=[[g, *by_grade[g]] for g in sorted(by_grade)],
                revise=[topic for topic, _ in missed.most_common(5)])


def percent(score, total):
    return round(score * 100 / total) if total else 0


def band(pct):
    if pct >= 80:
        return "Strong", "done"
    if pct >= PASS_PERCENT:
        return "Ready for the oral check", "info"
    if pct >= 40:
        return "Needs revision", "progress"
    return "Not ready yet", "alert"


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deadline_for(started):
    return started + timedelta(minutes=MINUTES)


def parse_utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def clean_answers(paper, raw):
    """Keep only answers to questions on this paper with a valid option index."""
    sizes = {q["id"]: len(q["options"]) for q in paper}
    out = {}
    for key, value in (raw or {}).items():
        try:
            index = int(value)
        except (TypeError, ValueError):
            continue
        if key in sizes and 0 <= index < sizes[key]:
            out[key] = index
    return out

