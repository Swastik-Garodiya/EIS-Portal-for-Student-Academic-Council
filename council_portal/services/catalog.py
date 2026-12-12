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

        rows = json.loads(preview["rows_json"])

        book_map: dict[tuple[int, str], str] = {}
        for r in conn.execute(
            "SELECT book_id, grade, subject FROM curriculum_books WHERE academic_year=? ORDER BY book_id",
            (year,),
        ).fetchall():
            book_map.setdefault((int(r["grade"]), r["subject"].lower()), r["book_id"])

        chapter_lookup: dict[tuple[int, str, str], list[str]] = {}
        max_chapter_order: dict[str, int] = {}
        for r in conn.execute(
            """SELECT c.chapter_id, c.book_id, b.grade, b.subject, c.chapter_title, c.chapter_order
            FROM curriculum_chapters c JOIN curriculum_books b ON b.book_id=c.book_id
            WHERE b.academic_year=?""",
            (year,),
        ).fetchall():
            chapter_lookup.setdefault(
                (int(r["grade"]), r["subject"].lower(), r["chapter_title"].lower()), []
            ).append(r["chapter_id"])
            bid_existing = r["book_id"]
            order_val = int(r["chapter_order"])
            if order_val > max_chapter_order.get(bid_existing, 0):
                max_chapter_order[bid_existing] = order_val

        existing_concepts: set[tuple[str, str]] = set()
        max_concept_order: dict[str, int] = {}
        for r in conn.execute(
            """SELECT k.chapter_id, k.concept_title, k.concept_order
            FROM curriculum_concepts k
            JOIN curriculum_chapters c ON c.chapter_id=k.chapter_id
            JOIN curriculum_books b ON b.book_id=c.book_id
            WHERE b.academic_year=?""",
            (year,),
        ).fetchall():
            cid_existing = r["chapter_id"]
            existing_concepts.add((cid_existing, r["concept_title"].lower()))
            order_val = int(r["concept_order"])
            if order_val > max_concept_order.get(cid_existing, 0):
                max_concept_order[cid_existing] = order_val

        new_books: list[tuple[str, str, int, str, str, str, str]] = []
        new_chapters: list[tuple[str, str, int, str, str, str]] = []
        new_concepts: list[tuple[str, str, int, str, str, str]] = []

        for grade, subject, chapter, concept in rows:
            grade_int = int(grade)
            bkey = (grade_int, subject.lower())
            bid = book_map.get(bkey)
            if bid is None:
                bid = uuid4().hex
                book_map[bkey] = bid
                new_books.append((bid, year, grade_int, subject, subject, now, now))
                summary["subjects_added"] += 1

            ckey = (grade_int, subject.lower(), chapter.lower())
            cids = chapter_lookup.get(ckey, [])
            if len(cids) > 1:
                raise ValueError("This chapter title matches multiple books. Use a distinct chapter title.")
            if cids:
                cid = cids[0]
            else:
                cid = uuid4().hex
                c_order = max_chapter_order.get(bid, 0) + 1
                max_chapter_order[bid] = c_order
                chapter_lookup[ckey] = [cid]
                new_chapters.append((cid, bid, c_order, chapter, now, now))
                created.add(cid)
                summary["chapters_added"] += 1

            kkey = (cid, concept.lower())
            if kkey not in existing_concepts:
                existing_concepts.add(kkey)
                k_order = max_concept_order.get(cid, 0) + 1
                max_concept_order[cid] = k_order
                new_concepts.append((uuid4().hex, cid, k_order, concept, now, now))
                summary["subtopics_added"] += 1
                if cid not in created:
                    extended.add(cid)

        conn.executemany(
            "INSERT INTO curriculum_books(book_id,academic_year,grade,subject,book_or_part,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            new_books,
        )
        conn.executemany(
            "INSERT INTO curriculum_chapters(chapter_id,book_id,chapter_order,chapter_title,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            new_chapters,
        )
        conn.executemany(
            "INSERT INTO curriculum_concepts(concept_id,chapter_id,concept_order,concept_title,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            new_concepts,
        )

        summary["chapters_updated"] = len(extended)
        conn.execute(
            "INSERT INTO curriculum_import_runs VALUES (?,?,?,?,?,?)",
            (uuid4().hex, now, req.ctx.person_id, "Local upload", "{}", json.dumps(summary)),
        )
        conn.execute("DELETE FROM curriculum_previews WHERE token=?", (token,))
