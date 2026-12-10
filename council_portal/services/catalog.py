"""Four-column local curriculum import. Existing catalog records are immutable."""

import csv
import io
import json
from pathlib import Path
from uuid import uuid4
from council_portal.config import ALL_GRADES, MAX_UPLOAD_BYTES
from council_portal.db import transaction, utc_now_iso

HEADERS = ["Grade", "Subject", "Chapter Title", "Subtopic"]


def parse_file(filename, data):
    ext = Path(filename).suffix.lower()
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds the upload limit.")
    try:
        if ext == ".csv":
            records = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        elif ext == ".xlsx":
            from openpyxl import load_workbook

            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            try:
                records = list(book.active.values)
            finally:
                book.close()
        elif ext == ".xls":
            import xlrd

            book = xlrd.open_workbook(file_contents=data)
            sheet = book.sheet_by_index(0)
            records = [sheet.row_values(i) for i in range(sheet.nrows)]
        else:
            raise ValueError()
        headers = [str(x).strip().lower().replace("_", " ") for x in records[0]]
        headers = ["chapter title" if x in ("chapter", "chapter name") else x for x in headers]
        if sorted(headers) != sorted(x.lower() for x in HEADERS):
            raise ValueError()
        indices = [headers.index(x.lower()) for x in HEADERS]
    except Exception as exc:
        raise ValueError("Use the right columns.") from exc
    rows = []
    for i, values in enumerate(records[1:], 2):
        if not any(str(v or "").strip() for v in values):
            continue
        if len(values) != 4:
            raise ValueError("Use the right columns.")
        grade, subject, chapter, concept = [str(values[j] or "").strip() for j in indices]
        if grade.endswith(".0"):
            grade = grade[:-2]
        if not grade.isdigit() or int(grade) not in ALL_GRADES or not all((subject, chapter, concept)):
            raise ValueError(f"Row {i} needs a grade from 6 to 12, a subject, a chapter and a subtopic.")
        rows.append([int(grade), subject, chapter, concept])
    if not rows:
        raise ValueError("The file has no curriculum rows.")
    return rows


def commit_preview(req, token):
    conn = req.conn
    now = utc_now_iso()
    year = req.config.academic_year
    summary = dict(subjects_added=0, chapters_added=0, chapters_updated=0, subtopics_added=0)
    extended, created = set(), set()
    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute(
                "LOCK TABLE curriculum_books,curriculum_chapters,curriculum_concepts IN SHARE ROW EXCLUSIVE MODE"
            )
        preview = conn.execute(
            "SELECT rows_json FROM curriculum_previews WHERE token=? AND person_id=?",
            (token, req.ctx.person_id),
        ).fetchone()
        if not preview:
            raise ValueError("Preview the file again.")
        for grade, subject, chapter, concept in json.loads(preview["rows_json"]):
            books = conn.execute(
                "SELECT book_id FROM curriculum_books WHERE academic_year=? AND grade=? AND lower(subject)=lower(?) ORDER BY book_id",
                (year, grade, subject),
            ).fetchall()
            if not books:
                bid = uuid4().hex
                conn.execute(
                    "INSERT INTO curriculum_books(book_id,academic_year,grade,subject,book_or_part,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                    (bid, year, grade, subject, subject, now, now),
                )
                summary["subjects_added"] += 1
            else:
                bid = books[0]["book_id"]
            chapters = conn.execute(
                """SELECT c.chapter_id FROM curriculum_chapters c JOIN curriculum_books b ON b.book_id=c.book_id
                WHERE b.academic_year=? AND b.grade=? AND lower(b.subject)=lower(?) AND lower(c.chapter_title)=lower(?)""",
                (year, grade, subject, chapter),
            ).fetchall()
            if len(chapters) > 1:
                raise ValueError("This chapter title matches multiple books. Use a distinct chapter title.")
            if chapters:
                cid = chapters[0]["chapter_id"]
            else:
                cid = uuid4().hex
                conn.execute(
                    """INSERT INTO curriculum_chapters(chapter_id,book_id,chapter_order,chapter_title,created_at,updated_at)
                    SELECT ?,?,coalesce(max(chapter_order),0)+1,?,?,? FROM curriculum_chapters WHERE book_id=?""",
                    (cid, bid, chapter, now, now, bid),
                )
                created.add(cid)
                summary["chapters_added"] += 1
            if not conn.execute(
                "SELECT concept_id FROM curriculum_concepts WHERE chapter_id=? AND lower(concept_title)=lower(?)",
                (cid, concept),
            ).fetchone():
                conn.execute(
                    """INSERT INTO curriculum_concepts(concept_id,chapter_id,concept_order,concept_title,created_at,updated_at)
                    SELECT ?,?,coalesce(max(concept_order),0)+1,?,?,? FROM curriculum_concepts WHERE chapter_id=?""",
                    (uuid4().hex, cid, concept, now, now, cid),
                )
                summary["subtopics_added"] += 1
                if cid not in created:
                    extended.add(cid)
        summary["chapters_updated"] = len(extended)
        conn.execute(
            "INSERT INTO curriculum_import_runs VALUES (?,?,?,?,?,?)",
            (uuid4().hex, now, req.ctx.person_id, "Local upload", "{}", json.dumps(summary)),
        )
        conn.execute("DELETE FROM curriculum_previews WHERE token=?", (token,))
