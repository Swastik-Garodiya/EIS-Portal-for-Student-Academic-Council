"""Curriculum import preview, assignments, curator workspace, review queue, and private file access."""

from __future__ import annotations

import json
from urllib.parse import quote

from council_portal.services import storage
from council_portal.services.curriculum_service import delete_resource_version
from council_portal.security import sign_file_access_url, verify_file_access_signature
from council_portal.services.curriculum_service import (
    accept_chapter_task,
    can_access_resource_version,
    claim_submission_review,
    draft_resource_item,
    review_resource_item,
    submit_chapter_items,
    withdraw_item_approval,
)
from council_portal.services.mentoring_service import ConflictError
from council_portal.web.router import Request, Response, Router
<<<<<<< HEAD
from council_portal.web.templates import component, render_page, error_page
=======
from council_portal.web.templates import component, element, render_page
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577


def register_curriculum_routes(router: Router) -> None:
    from council_portal.web.resource_home import register_resource_home

    register_resource_home(router)

    @router.get("/council/curriculum/tasks/{chapter_task_id}")
    def view_chapter_task(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        task = req.conn.execute(
            """
            SELECT t.*, a.concept_ids_json AS assigned_concepts, a.grade, a.subject, a.brief, a.deadline, b.book_or_part,
                   c.chapter_title, c.required_coverage_note, p.full_name AS curator_name,
                   op.full_name AS review_owner_name
            FROM chapter_tasks t
            JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
            JOIN curriculum_books b ON b.book_id = a.book_id
            JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
            JOIN persons p ON p.person_id = t.curator_person_id
            LEFT JOIN persons op ON op.person_id = t.review_owner_person_id
            WHERE t.chapter_task_id = ?
            """,
            (tid,),
        ).fetchone()
        if not task:
            return Response.html(
                render_page(
                    title="Not Found",
<<<<<<< HEAD
                    body=component("heading", dict(text="Chapter task not found")),
=======
                    body=element("div", element("h1", "Chapter task not found"), className="card"),
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
                    ctx=req.ctx,
                ),
                status="404 Not Found",
            )

        is_sec_or_lead = req.ctx.has_role("resource_sec") or req.ctx.is_senior
        is_owner_curator = task["curator_person_id"] == req.ctx.person_id
        if not (is_sec_or_lead or is_owner_curator):
            raise PermissionError(
                "Private chapter task: restricted to assigned curator, Resource Secretaries, and Admins."
            )

        concepts = req.conn.execute(
            "SELECT * FROM curriculum_concepts WHERE chapter_id = ? ORDER BY concept_order ASC",
            (task["chapter_id"],),
        ).fetchall()
        allowed = json.loads(task["assigned_concepts"])
        concepts = [r for r in concepts if not allowed or r["concept_id"] in allowed]
        concept_map = {c["concept_id"]: c["concept_title"] for c in concepts}
        items = req.conn.execute(
            "SELECT * FROM resource_items WHERE chapter_task_id = ? ORDER BY created_at ASC",
            (tid,),
        ).fetchall()
        submissions = req.conn.execute(
            """
            SELECT s.*, p.full_name AS owner_name FROM resource_submissions s
            LEFT JOIN persons p ON p.person_id = s.claimed_by_person_id
            WHERE s.chapter_task_id = ?
            ORDER BY s.submission_num DESC
            """,
            (tid,),
        ).fetchall()

<<<<<<< HEAD
        item_cards = []
=======
        cards = []
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
        for it in items:
            vers = req.conn.execute(
                "SELECT * FROM resource_item_versions WHERE item_id = ? ORDER BY version_num DESC",
                (it["item_id"],),
            ).fetchall()
            decs = req.conn.execute(
                """
                SELECT d.*, p.full_name AS reviewer_name FROM resource_review_decisions d
                JOIN persons p ON p.person_id = d.reviewer_person_id
                WHERE d.item_id = ? ORDER BY d.decision_id DESC
                """,
                (it["item_id"],),
            ).fetchall()

            cids = json.loads(it["concept_ids_json"] or "[]")
            c_names = [concept_map.get(cid, cid) for cid in cids]
            latest_ver = vers[0] if vers else None
            links = []
<<<<<<< HEAD
            if latest_ver and latest_ver["external_url"]:
                links.append(("Open link", latest_ver["external_url"]))
            elif latest_ver and latest_ver["stored_file_path"]:
                for download, label in [(False, "Preview file"), (True, "Open original (" + latest_ver["original_filename"] + ")")]:
                    links.append((label, sign_file_access_url(req.config.secret_key, latest_ver["version_id"], req.ctx.person_id, download=download)))
            item_cards.append(dict(id=it["item_id"], title=it["title"], status=it["status"], kind=it["item_kind"],
                current=it["current_version_num"], comment=it["latest_comment"], concepts=c_names, links=links,
                versions=[dict(id=v["version_id"], number=v["version_num"], created=str(v["created_at"])[:16],
                               file=v["original_filename"] or v["external_url"], notes=v["notes"]) for v in vers],
                decisions=[{k: d[k] for k in ("decision_id","version_num","decision","reviewer_name","internal_score","comment")} for d in decs]))
        body = component("chapter", dict(task={k: task[k] for k in ("chapter_task_id","grade","subject","chapter_title","book_or_part","curator_name","review_owner_name","status","brief","deadline","required_coverage_note")}, concepts=list(concept_map.items()), items=item_cards,
                         submissions=[{k: r[k] for k in ("submission_id","submission_num","submitted_at","owner_name","claimed_by_person_id")} for r in submissions] if is_sec_or_lead else [], owner=is_owner_curator, reviewer=is_sec_or_lead,
                         scoring=req.config.enable_optional_internal_score))
=======
            if latest_ver:
                if latest_ver["external_url"]:
                    links.append(dict(label="Open link", path=latest_ver["external_url"], newTab=True))
                elif latest_ver["stored_file_path"]:
                    for label, download in (
                        ("Preview file", False), (f"Open original ({latest_ver['original_filename']})", True),
                    ):
                        path = sign_file_access_url(req.config.secret_key, latest_ver["version_id"],
                                                    req.ctx.person_id, download=download)
                        links.append(dict(label=label, path=path, newTab=not download))

            cards.append(dict(
                id=it["item_id"], title=it["title"], status=it["status"], kind=it["item_kind"],
                version=it["current_version_num"], concepts=c_names, feedback=it["latest_comment"],
                links=links,
                versions=[dict(id=v["version_id"], number=v["version_num"], created=v["created_at"][:16],
                               source=v["original_filename"] or v["external_url"], notes=v["notes"])
                          for v in vers],
                decisions=[dict(id=d["decision_id"], version=d["version_num"], decision=d["decision"],
                                reviewer=d["reviewer_name"], score=d["internal_score"], comment=d["comment"])
                           for d in decs],
                canReview=is_sec_or_lead and it["status"] in {"submitted", "changes_requested"},
                canWithdraw=(is_sec_or_lead and it["status"] == "approved") or (
                    is_owner_curator and it["status"] not in {"withdrawn", "declined"}),
                canRevise=is_owner_curator and it["status"] == "changes_requested",
            ))

        body = component("chapter", dict(
            id=tid, token=req.ctx.csrf_token, canManage=is_sec_or_lead, isCurator=is_owner_curator,
            showScore=req.config.enable_optional_internal_score, items=cards,
            concepts=[(c["concept_id"], c["concept_title"]) for c in concepts],
            task=dict(grade=task["grade"], subject=task["subject"], title=task["chapter_title"],
                      book=task["book_or_part"], curator=task["curator_name"], owner=task["review_owner_name"],
                      status=task["status"], brief=task["brief"], deadline=task["deadline"],
                      coverage=task["required_coverage_note"]),
            submissions=[
                dict(id=s["submission_id"], number=s["submission_num"], submitted=s["submitted_at"][:16],
                     owner=s["owner_name"], claimed=bool(s["claimed_by_person_id"]))
                for s in submissions
            ] if is_sec_or_lead else [],
        ))
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
        return Response.html(
            render_page(
                title=task["chapter_title"],
                body=body,
                ctx=req.ctx,
                active_nav="curriculum",
                flash_success=req.query_one("msg"),
                flash_error=req.query_one("err"),
            )
        )

    @router.post("/council/curriculum/tasks/{chapter_task_id}/draft")
    def post_draft_item(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        up = req.file("resource_file")
        fname, fbytes = (up[0], up[1]) if up else ("", None)
        try:
            draft_resource_item(
                req.conn,
                req.config,
                req.ctx,
                chapter_task_id=tid,
                title=req.form_one("title"),
                concept_ids=req.form_list("concept_ids"),
                external_url=req.form_one("external_url"),
                upload_filename=fname,
                upload_bytes=fbytes,
                notes=req.form_one("notes"),
                existing_item_id=req.form_one("existing_item_id"),
            )
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Resource draft saved."))
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/tasks/{chapter_task_id}/submit")
    def post_submit_items(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        try:
            submit_chapter_items(
                req.conn, req.config, req.ctx, chapter_task_id=tid, item_ids=req.form_list("item_ids")
            )
            return Response.redirect(
                f"/council/curriculum/tasks/{tid}?msg="
                + quote("Submitted to Academic Resources Secretaries.")
            )
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/submissions/{submission_id}/claim")
    def post_claim_submission(req: Request) -> Response:
        assert req.ctx is not None
        sid = req.path_params["submission_id"]
        sub = req.conn.execute(
            "SELECT chapter_task_id FROM resource_submissions WHERE submission_id = ?", (sid,)
        ).fetchone()
        tid = sub["chapter_task_id"] if sub else ""
        try:
            claim_submission_review(req.conn, req.ctx, sid)
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Review claimed."))
        except ConflictError as exc:
            return Response.redirect("/council/curriculum?err=" + quote(str(exc)))

    @router.post("/council/curriculum/items/{item_id}/review")
    def post_review_item(req: Request) -> Response:
        assert req.ctx is not None
        iid = req.path_params["item_id"]
        it = req.conn.execute(
            "SELECT chapter_task_id FROM resource_items WHERE item_id = ?", (iid,)
        ).fetchone()
        tid = it["chapter_task_id"] if it else ""
        score_raw = req.form_one("internal_score").strip()
        score = int(score_raw) if score_raw.isdigit() else None
        try:
            review_resource_item(
                req.conn,
                req.config,
                req.ctx,
                item_id=iid,
                decision=req.form_one("decision"),
                comment=req.form_one("comment"),
                internal_score=score,
            )
            return Response.redirect(
                f"/council/curriculum/tasks/{tid}?msg=" + quote("Item decision recorded.")
            )
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/items/{item_id}/withdraw")
    def post_withdraw_item(req: Request) -> Response:
        assert req.ctx is not None
        iid = req.path_params["item_id"]
        it = req.conn.execute(
            "SELECT chapter_task_id FROM resource_items WHERE item_id = ?", (iid,)
        ).fetchone()
        tid = it["chapter_task_id"] if it else ""
        withdraw_item_approval(req.conn, req.config, req.ctx, item_id=iid, reason=req.form_one("reason"))
        return Response.redirect(
            f"/council/curriculum/tasks/{tid}?msg=" + quote("Approval withdrawn and logged.")
        )

    @router.post("/council/curriculum/tasks/{chapter_task_id}/accept")
    def post_accept_chapter(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        try:
            accept_chapter_task(req.conn, req.config, req.ctx, tid)
            return Response.redirect(
                f"/council/curriculum/tasks/{tid}?msg="
                + quote("Chapter accepted and added to internal approved collection.")
            )
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/versions/{id}/delete")
    def remove_version(req):
        if not (req.ctx.is_senior or req.ctx.has_role("resource_sec")):
            raise PermissionError("Only resource reviewers may delete versions.")
        delete_resource_version(req.conn, req.config, req.path_params["id"])
        return Response.redirect("/council/curriculum")

    @router.get("/council/files/{version_id}")
    def download_private_file(req: Request) -> Response:
        assert req.ctx is not None
        vid = req.path_params["version_id"]
        ver = can_access_resource_version(req.conn, req.ctx, vid)
        if not ver or not ver["stored_file_path"]:
<<<<<<< HEAD
            return Response.html(error_page("404 Not Found", "File not found."), status="404 Not Found")
=======
            return Response.html(render_page(title="404 Not Found", ctx=req.ctx,
                                             body=element("h1", "404 Not Found")),
                                 status="404 Not Found")
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577

        dl = req.query_one("download") == "1"
        if "sig" in req.query or "expires" in req.query:
            if not verify_file_access_signature(
                req.config.secret_key,
                vid,
                req.ctx.person_id,
                req.query_one("expires"),
                req.query_one("sig"),
                download=dl,
            ):
                raise PermissionError("Time-limited file access link expired or invalid.")

        data = storage.download(req.config, ver["stored_file_path"])
        disp = "attachment" if dl else "inline"
        safe_name = storage.safe_segment(ver["original_filename"])
        return Response(
            status="200 OK",
            body=data,
            content_type=ver["mime_type"] or "application/octet-stream",
            headers=[
                ("Content-Disposition", f'{disp}; filename="{safe_name}"'),
                ("X-Content-Type-Options", "nosniff"),
                ("Cache-Control", "private, no-store"),
            ],
        )
