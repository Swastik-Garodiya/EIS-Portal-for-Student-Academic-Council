import json
from datetime import datetime
from uuid import uuid4
from council_portal.config import ALL_GRADES, IST
from council_portal.db import utc_now_iso
from council_portal.services.catalog import HEADERS, commit_preview, parse_file
from council_portal.services.curriculum_service import (
    create_curriculum_assignment,
    delete_resource_item_completely,
)
from council_portal.services.scheduling import require_candidate
from council_portal.web.handlers_ops import page, require
from council_portal.web.router import Response
<<<<<<< HEAD
from council_portal.web.templates import component, error_page, field, form, panels, table
=======
from council_portal.web.templates import assignment, component, element, form, hidden, panels, render_page, table
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577

BASE = "/council/curriculum"


def register_resource_home(router):
    @router.get(BASE)
    def home(req):
        require(req, "resource_sec", "curator")
        manager = req.ctx.is_senior or req.ctx.has_role("resource_sec")
        tasks = req.conn.execute(
            """SELECT t.chapter_task_id,c.chapter_title,a.subject,a.deadline,t.status FROM chapter_tasks t
            JOIN curriculum_assignments a ON a.assignment_id=t.assignment_id JOIN curriculum_chapters c ON c.chapter_id=t.chapter_id
            WHERE a.academic_year=? AND (t.curator_person_id=? OR ?=1) ORDER BY a.deadline,c.chapter_title""",
            (req.config.academic_year, req.ctx.person_id, int(manager)),
        ).fetchall()
<<<<<<< HEAD
        links = component("tasks", dict(items=[dict(row) for row in tasks]))
        if not manager:
            return page(req, "Academic Resources", panels([("Assigned Tasks", links)]))
        assign = field("Grade", "grade", choices=ALL_GRADES) + field("Subject", "subject", choices=[]) + field("Chapter", "chapter", choices=[])
        assign += component("concepts", {}) + field("Content Curator", "curator", choices=[]) + field("Deadline", "deadline", "date")
        upload = component("importHelp", {}) + form(req, BASE + "/preview", component("upload", {}), "Preview Import")
=======
        links = [
            element("p", element("a", f"{r['subject']} · {r['chapter_title']}",
                                 href=f"{BASE}/tasks/{r['chapter_task_id']}"),
                    f" · {r['deadline']} · {r['status']}")
            for r in tasks
        ]
        if not manager:
            return page(req, "Academic Resources", panels([
                ("Assigned Tasks", links or element("p", "No tasks assigned.")),
            ]))
        assign = assignment(req, BASE + "/assign", "curator", ALL_GRADES, "Assign Curator")
        upload = (
            element("p", "Import the file with the given mandatory columns:")
            + element("p", element("strong", "Grade　|　Subject　|　Chapter Title　|　Subtopic"))
            + form(req, BASE + "/preview", component("dropFile", {}), "Preview Import")
        )
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
        history = []
        for r in req.conn.execute(
            """SELECT h.imported_at,p.full_name,h.summary_json FROM curriculum_import_runs h JOIN persons p ON p.person_id=h.imported_by_person_id ORDER BY h.imported_at DESC"""
        ).fetchall():
            stats = json.loads(r["summary_json"])
            lines = []
            for k in ["subjects_added", "chapters_added", "chapters_updated", "subtopics_added"]:
                n = stats.get(k, stats.get("concepts_added", 0) if k == "subtopics_added" else 0)
                if n or k != "chapters_updated":
                    lines.append(f"{k.replace('_', ' ').capitalize()}  {n}")
            history.append(
                [
                    datetime.fromisoformat(r["imported_at"].replace("Z", "+00:00"))
                    .astimezone(IST)
                    .strftime("%H:%M, %d %b %Y"),
                    r["full_name"],
                    "\n".join(lines),
                ]
            )
        upload += table(["Time", "User", "Summary"], history)
        return page(
            req,
            "Academic Resources",
            panels(
                [
                    ("Assign Curator", assign),
                    ("Import Curriculum", upload),
<<<<<<< HEAD
                    ("Curated Submissions", links),
=======
                    ("Curated Submissions", links or element("p", "No submissions yet.")),
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
                ],
                req.query_one("panel"),
            ),
        )

    @router.get(BASE + "/options")
    def options(req):
        require(req, "resource_sec")
        grade = int(req.query_one("grade"))
        if grade not in ALL_GRADES:
            raise ValueError("Select a grade from 6 to 12.")
        rows = req.conn.execute(
            """SELECT b.subject,c.chapter_title,c.chapter_id,k.concept_id,k.concept_title FROM curriculum_books b JOIN curriculum_chapters c ON c.book_id=b.book_id
            LEFT JOIN curriculum_concepts k ON k.chapter_id=c.chapter_id WHERE b.grade=? AND b.academic_year=? ORDER BY b.subject,c.chapter_order,k.concept_order""",
            (grade, req.config.academic_year),
        ).fetchall()
        return Response.json([dict(r) for r in rows])

    @router.post(BASE + "/assign")
    def assign(req):
        require(req, "resource_sec")
        f = req.form_one
        grade = require_candidate(req, "curator")
        book = req.conn.execute(
            """SELECT b.book_id FROM curriculum_books b JOIN curriculum_chapters c ON c.book_id=b.book_id
            WHERE c.chapter_id=? AND b.grade=? AND b.subject=? AND b.academic_year=?""",
            (f("chapter"), grade, f("subject"), req.config.academic_year),
        ).fetchone()
        if not book:
            raise ValueError("Select a matching chapter.")
        create_curriculum_assignment(
            req.conn,
            req.config,
            req.ctx,
            curator_person_id=f("curator"),
            book_id=book["book_id"],
            scope_type="chapter",
            chapter_id=f("chapter"),
            brief="",
            deadline=f("deadline"),
            concept_ids=req.form_list("concept_ids"),
        )
        return Response.redirect(BASE)

    @router.post(BASE + "/preview")
    def preview(req):
        require(req, "resource_sec")
        upload = req.file("file")
        if not upload:
            raise ValueError("Select a file.")
        try:
            rows = parse_file(*upload)
        except ValueError as exc:
<<<<<<< HEAD
            return Response.html(error_page("Import Curriculum", str(exc)), status="400 Bad Request")
=======
            return Response.html(render_page(title="Import Curriculum", ctx=req.ctx,
                                             body=component("error", dict(title="Import Curriculum",
                                                                          message=str(exc), back=True))),
                                 status="400 Bad Request")
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
        token = uuid4().hex
        req.conn.execute(
            "INSERT INTO curriculum_previews VALUES (?,?,?,?)",
            (token, req.ctx.person_id, json.dumps(rows), utc_now_iso()),
        )
        return page(
            req,
            "Import Curriculum",
            table(HEADERS, rows)
<<<<<<< HEAD
            + form(req, BASE + "/import", component("hidden", dict(name="token", value=token)), "Import"),
=======
            + form(req, BASE + "/import", hidden("token", token), "Import"),
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
        )

    @router.post(BASE + "/import")
    def commit(req):
        require(req, "resource_sec")
        commit_preview(req, req.form_one("token"))
        return Response.redirect(BASE + "?panel=Import+Curriculum")

    @router.post(BASE + "/items/{id}/delete")
    def delete(req):
        require(req, "resource_sec")
        delete_resource_item_completely(req.conn, req.config, req.path_params["id"])
        return Response.redirect(BASE)
