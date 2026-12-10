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
from council_portal.web.templates import badge, esc, render_page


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
                    body_html="<div class='card'><h1>Chapter task not found</h1></div>",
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
        concept_checks = (
            "".join(
                f'<label class="checkbox-item"><input type="checkbox" name="concept_ids" value="{esc(c["concept_id"])}"> {esc(c["concept_title"])}</label>'
                for c in concepts
            )
            or "<span class='muted'>Chapter-level work (no sub-concepts listed in sheet).</span>"
        )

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

        item_cards = []
        submittable_ids = []
        for it in items:
            if is_sec_or_lead:
                from council_portal.web.templates import form

                item_cards.append(
                    form(
                        req, f"/council/curriculum/items/{it['item_id']}/delete", "", "Delete " + it["title"]
                    )
                )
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
            open_link = ""
            if latest_ver:
                if latest_ver["external_url"]:
                    open_link = f"<a href='{esc(latest_ver['external_url'])}' target='_blank' rel='noopener' class='btn btn-sm'>Open link</a>"
                elif latest_ver["stored_file_path"]:
                    signed_preview = sign_file_access_url(
                        req.config.secret_key, latest_ver["version_id"], req.ctx.person_id, download=False
                    )
                    signed_dl = sign_file_access_url(
                        req.config.secret_key, latest_ver["version_id"], req.ctx.person_id, download=True
                    )
                    open_link = (
                        f"<a href='{esc(signed_preview)}' target='_blank' rel='noopener' class='btn btn-sm'>Preview file</a> "
                        f"<a href='{esc(signed_dl)}' class='btn btn-sm'>Open original ({esc(latest_ver['original_filename'])})</a>"
                    )

            ver_hist = "".join(
                f"<li>v{v['version_num']} ({esc(v['created_at'][:16])}) — {esc(v['original_filename'] or v['external_url'])} {esc(v['notes'])}</li>"
                for v in vers
            )
            if is_sec_or_lead:
                ver_hist += "".join(
                    "<li>"
                    + form(
                        req,
                        f"/council/curriculum/versions/{v['version_id']}/delete",
                        "",
                        "Delete version " + str(v["version_num"]),
                    )
                    + "</li>"
                    for v in vers
                )
            dec_hist = "".join(
                f"<li>v{d['version_num']}: {badge(d['decision'])} by {esc(d['reviewer_name'])} "
                + (f"(Score: {d['internal_score']}/10) " if d["internal_score"] else "")
                + f"— {esc(d['comment'])}</li>"
                for d in decs
            )

            if it["status"] in {"draft", "changes_requested"}:
                submittable_ids.append(it["item_id"])

            rev_form = ""
            if is_sec_or_lead and it["status"] in {"submitted", "changes_requested", "approved"}:
                if it["status"] in {"submitted", "changes_requested"}:
                    score_field = (
                        f"<div class='form-group'><label for='sc-{esc(it['item_id'])}'>Optional 10-point score</label>"
                        f"<input id='sc-{esc(it['item_id'])}' name='internal_score' type='number' min='1' max='10' style='width:110px;'></div>"
                        if req.config.enable_optional_internal_score
                        else ""
                    )
                    rev_form = f"""
                    <form method="post" action="/council/curriculum/items/{esc(it["item_id"])}/review" class="card" style="background:var(--color-surface-muted);margin-top:10px;">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <div class="actions-inline">
                        <div>
                          <label for="dec-{esc(it["item_id"])}">Decision</label>
                          <select id="dec-{esc(it["item_id"])}" name="decision">
                            <option value="approved">Approve item</option>
                            <option value="changes_requested">Request specific changes</option>
                            <option value="declined">Reject with reason</option>
                          </select>
                        </div>
                        {score_field}
                      </div>
                      <div class="form-group"><label for="cmt-{esc(it["item_id"])}">Comments / required changes</label><textarea id="cmt-{esc(it["item_id"])}" name="comment"></textarea></div>
                      <button type="submit" class="btn btn-sm btn-primary">Save item decision</button>
                    </form>
                    """
            if (is_sec_or_lead and it["status"] == "approved") or (
                is_owner_curator and it["status"] not in {"withdrawn", "declined"}
            ):
                rev_form += f"""
                    <form method="post" action="/council/curriculum/items/{esc(it["item_id"])}/withdraw" class="actions-inline" style="margin-top:8px;">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <input name="reason" type="text" placeholder="Reason to withdraw resource" required style="min-height:36px;width:240px;">
                      <button type="submit" class="btn btn-sm btn-danger">Withdraw resource</button>
                    </form>
                    """

            revise_form = ""
            if is_owner_curator and it["status"] == "changes_requested":
                revise_form = f"""
                <form method="post" action="/council/curriculum/tasks/{esc(tid)}/draft" enctype="multipart/form-data" class="card" style="background:var(--color-warn-bg);margin-top:10px;">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <input type="hidden" name="existing_item_id" value="{esc(it["item_id"])}">
                  <strong>Revise returned item</strong>{concept_checks}
                  <div class="form-group"><label>Updated title</label><input name="title" type="text" value="{esc(it["title"])}" required></div>
                  <div class="grid-2">
                    <div class="form-group"><label>Upload revised file</label><input name="resource_file" type="file"></div>
                    <div class="form-group"><label>Or updated YouTube URL</label><input name="external_url" type="url"></div>
                  </div>
                  <div class="form-group"><label>Revision note</label><input name="notes" type="text"></div>
                  <button type="submit" class="btn btn-sm btn-primary">Save revision draft</button>
                </form>
                """

            item_cards.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h3 class="card-title">{esc(it["title"])} {badge(it["status"])}</h3>
                  <p class="muted">Kind: {esc(it["item_kind"])} &bull; Current v{it["current_version_num"]} &bull; Concepts: {esc(", ".join(c_names) or "General chapter coverage")}</p>
                </div>
                <div class="actions-inline">{open_link}</div>
              </div>
              {f"<p><strong>Latest feedback:</strong> {esc(it['latest_comment'])}</p>" if it["latest_comment"] else ""}
              <details><summary>Version &amp; review history ({len(vers)} version(s))</summary><ul>{ver_hist}</ul><ul>{dec_hist}</ul></details>
              {rev_form}
              {revise_form}
            </div>
            """)

        submit_box = ""
        if is_owner_curator and submittable_ids:
            chk_items = "".join(
                f'<label class="checkbox-item"><input type="checkbox" name="item_ids" value="{esc(it["item_id"])}" checked> {esc(it["title"])} ({esc(it["status"])})</label>'
                for it in items
                if it["status"] == "draft"
            )
            if chk_items:
                submit_box = f"""
                <form method="post" action="/council/curriculum/tasks/{esc(tid)}/submit" class="card banner-info">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <strong>Submit chapter's ready items for Academic Resources review</strong>
                  <div class="checkbox-row" style="margin:8px 0;">{chk_items}</div>
                  <button type="submit" class="btn btn-primary">Submit for review</button>
                </form>
                """

        curator_draft_form = ""
        if is_owner_curator:
            curator_draft_form = f"""
            <section class="card">
              <h2 class="card-title">Draft New Resource Item</h2>
              <form method="post" action="/council/curriculum/tasks/{esc(tid)}/draft" enctype="multipart/form-data">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <div class="form-group"><label for="ri-title">Resource title</label><input id="ri-title" name="title" type="text" required></div>
                <div class="form-group"><label>Relevant concepts</label><div class="checkbox-row">{concept_checks}</div></div>
                <div class="grid-2">
                  <div class="form-group"><label for="ri-file">Upload PDF, worksheet, image or video</label><input id="ri-file" name="resource_file" type="file"></div>
                  <div class="form-group"><label for="ri-url">Or YouTube video / Shorts URL</label><input id="ri-url" name="external_url" type="url"></div>
                </div>
                <div class="form-group"><label for="ri-notes">Curator notes</label><input id="ri-notes" name="notes" type="text"></div>
                <button type="submit" class="btn btn-primary">Save draft item</button>
              </form>
            </section>
            """

        sec_controls = ""
        if is_sec_or_lead:
            sub_btns = "".join(
                f"<div class='actions-inline' style='margin-bottom:6px;'>"
                f"<span>Submission #{s['submission_num']} ({esc(s['submitted_at'][:16])}) — Owner: {esc(s['owner_name'] or 'Unclaimed')}</span> "
                + (
                    f"<form method='post' action='/council/curriculum/submissions/{esc(s['submission_id'])}/claim' style='display:inline;'>"
                    f"<input type='hidden' name='csrf_token' value='{esc(req.ctx.csrf_token)}'>"
                    f"<button type='submit' class='btn btn-sm'>Claim review</button></form>"
                    if not s["claimed_by_person_id"]
                    else ""
                )
                + "</div>"
                for s in submissions
            )
            sec_controls = f"""
            <section class="card">
              <h2 class="card-title">Secretary Review &amp; Chapter Completion</h2>
              {sub_btns or "<p class='muted'>No submissions yet.</p>"}
              <form method="post" action="/council/curriculum/tasks/{esc(tid)}/accept">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <button type="submit" class="btn btn-primary">Accept chapter completion</button>
              </form>
            </section>
            """

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Grade {task["grade"]} {esc(task["subject"])} &bull; {esc(task["chapter_title"])}</h1>
              <p class="muted">{esc(task["book_or_part"])} &bull; Curator: {esc(task["curator_name"])} &bull; Review owner: {esc(task["review_owner_name"] or "Unclaimed")} &bull; {badge(task["status"])}</p>
            </div>
            <a href="/council/curriculum" class="btn">Academic Resources</a>
          </div>
          <p><strong>Brief:</strong> {esc(task["brief"] or "Standard chapter coverage")} &bull; <strong>Deadline:</strong> {esc(task["deadline"] or "Open")}</p>
          {f"<p><strong>Required coverage note:</strong> {esc(task['required_coverage_note'])}</p>" if task["required_coverage_note"] else ""}
        </div>
        {sec_controls}
        {submit_box}
        {"".join(item_cards) or "<div class='card'><p class='muted'>No resource items drafted yet.</p></div>"}
        {curator_draft_form}
        """
        return Response.html(
            render_page(
                title=task["chapter_title"],
                body_html=body,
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
            return Response.html("<h1>404 Not Found</h1>", status="404 Not Found")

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
