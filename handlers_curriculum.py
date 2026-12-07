"""Curriculum import preview, assignments, curator workspace, review queue, and private file access."""

from __future__ import annotations

import json
from urllib.parse import quote

from council_portal.db import transaction
from council_portal.security import sign_file_access_url, verify_file_access_signature
from council_portal.services.curriculum_service import (
    accept_chapter_task,
    apply_curriculum_rows,
    can_access_resource_version,
    claim_submission_review,
    create_curriculum_assignment,
    draft_resource_item,
    get_curator_progress_summary,
    parse_curriculum_csv,
    preview_curriculum_rows,
    reassign_curriculum_assignment,
    review_resource_item,
    submit_chapter_items,
    update_chapter_coverage_note,
    withdraw_item_approval,
)
from council_portal.services.mentoring_service import ConflictError
from council_portal.web.router import Request, Response, Router
from council_portal.web.templates import badge, esc, render_page


def register_curriculum_routes(router: Router) -> None:
    @router.get("/council/curriculum")
    def curriculum_home(req: Request) -> Response:
        assert req.ctx is not None
        ctx = req.ctx
        pid = ctx.effective_person_id
        parts: list[str] = ["<h1>Academic Resource Cell &amp; Curriculum</h1>"]

        # Curator view
        if ctx.has_effective_role("curator"):
            groups = get_curator_progress_summary(req.conn, pid, req.config.academic_year)
            if not groups:
                parts.append("<div class='card'><p class='muted'>No curriculum chapters assigned yet.</p></div>")
            for g in groups:
                c = g["counts"]
                next_btn = (
                    f"<a href='/council/curriculum/tasks/{esc(g['next_chapter']['chapter_task_id'])}' class='btn btn-primary'>Continue: {esc(g['next_chapter']['chapter_title'])}</a>"
                    if g["next_chapter"]
                    else "<span class='badge badge-complete'>All chapters complete</span>"
                )
                task_rows = "".join(
                    f"<tr><td>Ch {t['chapter_order']}: {esc(t['chapter_title'])}</td>"
                    f"<td>{badge(t['status'])}</td>"
                    f"<td><a href='/council/curriculum/tasks/{esc(t['chapter_task_id'])}' class='btn btn-sm'>Open chapter</a></td></tr>"
                    for t in g["tasks"]
                )
                parts.append(f"""
                <section class="card">
                  <div class="card-row">
                    <div>
                      <h2 class="card-title">Grade {g['grade']} {esc(g['subject'])} &bull; {esc(g['book_or_part'])}</h2>
                      <p class="muted">
                        <strong>{c['complete']} of {c['total']} complete</strong> &bull;
                        {c['awaiting_review']} awaiting review &bull;
                        {c['returned']} returned &bull;
                        {c['in_progress']} in progress &bull;
                        {c['assigned']} assigned
                        {f" &bull; Deadline: {esc(g['deadline'])}" if g['deadline'] else ""}
                      </p>
                    </div>
                    {next_btn}
                  </div>
                  <div class="table-scroll" style="margin-top:12px;">
                    <table><thead><tr><th>Chapter</th><th>Status</th><th>Action</th></tr></thead><tbody>{task_rows}</tbody></table>
                  </div>
                </section>
                """)

        # Resource Secretary & Leadership view
        if ctx.has_effective_role("resource_sec") or ctx.is_leadership:
            queue = req.conn.execute(
                """
                SELECT s.*, t.chapter_task_id, a.grade, a.subject, c.chapter_title,
                       cp.full_name AS curator_name, op.full_name AS owner_name
                FROM resource_submissions s
                JOIN chapter_tasks t ON t.chapter_task_id = s.chapter_task_id
                JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
                JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
                JOIN persons cp ON cp.person_id = t.curator_person_id
                LEFT JOIN persons op ON op.person_id = s.claimed_by_person_id
                ORDER BY CASE s.status WHEN 'pending' THEN 0 WHEN 'in_review' THEN 1 ELSE 2 END, s.submitted_at DESC
                """
            ).fetchall()
            q_rows = []
            for s in queue:
                claim_btn = (
                    f"<span class='muted'>Owner: {esc(s['owner_name'])}</span>"
                    if s["claimed_by_person_id"]
                    else f"""
                    <form method="post" action="/council/curriculum/submissions/{esc(s['submission_id'])}/claim" style="display:inline;">
                      <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                      <button type="submit" class="btn btn-sm">Claim review</button>
                    </form>
                    """
                )
                q_rows.append(
                    f"<tr><td>{esc(s['submission_id'])} (v{s['submission_num']})</td>"
                    f"<td>Grade {s['grade']} {esc(s['subject'])}: {esc(s['chapter_title'])}</td>"
                    f"<td>{esc(s['curator_name'])}</td>"
                    f"<td>{badge(s['status'])} &bull; {claim_btn}</td>"
                    f"<td><a href='/council/curriculum/tasks/{esc(s['chapter_task_id'])}' class='btn btn-sm btn-primary'>Review chapter</a></td></tr>"
                )

            curators = req.conn.execute(
                """
                SELECT p.person_id, p.full_name FROM persons p
                JOIN role_assignments ra ON ra.person_id = p.person_id
                WHERE ra.academic_year = ? AND ra.role_code = 'curator' AND ra.is_active = 1 AND p.is_active = 1
                ORDER BY p.full_name
                """,
                (req.config.academic_year,),
            ).fetchall()
            cur_opts = "".join(f'<option value="{esc(c["person_id"])}">{esc(c["full_name"])}</option>' for c in curators)

            books = req.conn.execute("SELECT * FROM curriculum_books ORDER BY grade, subject, book_or_part").fetchall()
            book_opts = "".join(
                f'<option value="{esc(b["book_id"])}">Grade {b["grade"]} {esc(b["subject"])} — {esc(b["book_or_part"])}</option>'
                for b in books
            )
            chapters = req.conn.execute(
                """
                SELECT c.*, b.grade, b.subject, b.book_or_part
                FROM curriculum_chapters c
                JOIN curriculum_books b ON b.book_id = c.book_id
                ORDER BY b.grade, b.subject, b.book_or_part, c.chapter_order
                """
            ).fetchall()
            ch_opts = "".join(
                f'<option value="{esc(c["chapter_id"])}">Grade {c["grade"]} {esc(c["book_or_part"])} — Ch {c["chapter_order"]}: {esc(c["chapter_title"])}</option>'
                for c in chapters
            )

            cov_rows = req.conn.execute(
                """
                SELECT b.grade, b.subject, b.book_or_part,
                       COUNT(DISTINCT c.chapter_id) AS total_chapters,
                       COUNT(DISTINCT CASE WHEN t.status = 'complete' THEN t.chapter_id END) AS accepted_chapters,
                       COUNT(DISTINCT CASE WHEN t.status = 'awaiting_review' THEN t.chapter_id END) AS awaiting_chapters,
                       COUNT(DISTINCT CASE WHEN t.status = 'returned' THEN t.chapter_id END) AS returned_chapters
                FROM curriculum_books b
                LEFT JOIN curriculum_chapters c ON c.book_id = b.book_id
                LEFT JOIN chapter_tasks t ON t.chapter_id = c.chapter_id
                GROUP BY b.book_id
                ORDER BY b.grade, b.subject, b.book_or_part
                """
            ).fetchall()
            cov_html = "".join(
                f"<tr><td>Grade {r['grade']}</td><td>{esc(r['subject'])}</td><td>{esc(r['book_or_part'])}</td>"
                f"<td>{r['accepted_chapters']} / {r['total_chapters']}</td><td>{r['awaiting_chapters']}</td><td>{r['returned_chapters']}</td></tr>"
                for r in cov_rows
            )

            all_asgs = req.conn.execute(
                """
                SELECT a.*, b.book_or_part, p.full_name AS curator_name,
                       (SELECT COUNT(*) FROM chapter_tasks t WHERE t.assignment_id = a.assignment_id) AS total_t,
                       (SELECT COUNT(*) FROM chapter_tasks t WHERE t.assignment_id = a.assignment_id AND t.status = 'complete') AS done_t,
                       (SELECT chapter_task_id FROM chapter_tasks t WHERE t.assignment_id = a.assignment_id ORDER BY t.chapter_order LIMIT 1) AS first_tid
                FROM curriculum_assignments a
                JOIN curriculum_books b ON b.book_id = a.book_id
                JOIN persons p ON p.person_id = a.curator_person_id
                ORDER BY a.created_at DESC LIMIT 20
                """
            ).fetchall()
            asg_rows = "".join(
                f"<tr><td><a href='/council/curriculum/tasks/{esc(a['first_tid'] or '')}'>{esc(a['assignment_id'])}</a></td>"
                f"<td>Grade {a['grade']} {esc(a['subject'])} ({esc(a['book_or_part'])})</td>"
                f"<td>{esc(a['curator_name'])}</td>"
                f"<td>{a['done_t']} / {a['total_t']} complete</td>"
                f"<td>{badge(a['status'])}</td></tr>"
                for a in all_asgs
            ) or "<tr><td colspan='5' class='muted'>No assignments yet.</td></tr>"

            parts.append(f"""
            <section class="card">
              <div class="card-row">
                <h2 class="card-title" style="margin:0;">Shared Review Inbox</h2>
                <div class="actions-inline">
                  <a href="/council/curriculum/import" class="btn">Curriculum Import Preview</a>
                  <a href="/council/curriculum/approved" class="btn">Approved Collection</a>
                </div>
              </div>
              <div class="table-scroll" style="margin-top:12px;">
                <table>
                  <thead><tr><th>Submission</th><th>Chapter</th><th>Curator</th><th>Owner &amp; Status</th><th>Open</th></tr></thead>
                  <tbody>{"".join(q_rows) or "<tr><td colspan='5' class='muted'>No submissions yet.</td></tr>"}</tbody>
                </table>
              </div>
            </section>

            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Assign Chapter or Whole Subject</h2>
                <form method="post" action="/council/curriculum/assign">
                  <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                  <div class="form-group"><label for="asg-cur">Content Curator</label><select id="asg-cur" name="curator_person_id">{cur_opts}</select></div>
                  <div class="form-group"><label for="asg-book">Book / Part</label><select id="asg-book" name="book_id">{book_opts}</select></div>
                  <div class="grid-2">
                    <div class="form-group"><label for="asg-scope">Assignment scope</label>
                      <select id="asg-scope" name="scope_type">
                        <option value="chapter">Single chapter</option>
                        <option value="subject">Whole subject / book (expands in chapter order)</option>
                      </select>
                    </div>
                    <div class="form-group"><label for="asg-dead">Deadline</label><input id="asg-dead" name="deadline" type="date"></div>
                  </div>
                  <div class="form-group"><label for="asg-ch">Chapter (for single-chapter scope)</label><select id="asg-ch" name="chapter_id">{ch_opts}</select></div>
                  <div class="form-group"><label for="asg-brief">Assignment brief</label><textarea id="asg-brief" name="brief" placeholder="Specify required worksheets, examples, and practice questions"></textarea></div>
                  <button type="submit" class="btn btn-primary">Assign to curator</button>
                </form>
              </section>

              <section class="card">
                <h2 class="card-title">Curriculum Coverage by Grade, Subject &amp; Book</h2>
                <div class="table-scroll">
                  <table><thead><tr><th>Grade</th><th>Subject</th><th>Book</th><th>Accepted</th><th>Awaiting</th><th>Returned</th></tr></thead><tbody>{cov_html}</tbody></table>
                </div>
              </section>
            </div>

            <section class="card">
              <h2 class="card-title">Assignments by Curator</h2>
              <div class="table-scroll">
                <table><thead><tr><th>ID</th><th>Book</th><th>Curator</th><th>Progress</th><th>Status</th></tr></thead><tbody>{asg_rows}</tbody></table>
              </div>
            </section>
            """)

        return Response.html(
            render_page(
                title="Curriculum & Resources",
                body_html="".join(parts),
                ctx=ctx,
                active_nav="curriculum",
                flash_success=req.query_one("msg"),
                flash_error=req.query_one("err"),
            )
        )

    @router.get("/council/curriculum/import")
    def import_get(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.has_effective_role("resource_sec") or req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Curriculum import is restricted to Resource Secretaries, Leadership, and Backend Operators.")
        runs = req.conn.execute(
            """
            SELECT r.*, p.full_name FROM curriculum_import_runs r
            JOIN persons p ON p.person_id = r.imported_by_person_id
            ORDER BY r.imported_at DESC LIMIT 10
            """
        ).fetchall()
        run_rows = "".join(
            f"<tr><td>{esc(r['imported_at'][:16])}</td><td>{esc(r['source_name'])}</td><td>{esc(r['full_name'])}</td><td>{esc(r['summary_json'])}</td></tr>"
            for r in runs
        ) or "<tr><td colspan='4' class='muted'>No manual imports logged yet.</td></tr>"

        sample_csv = "row_id,year,grade,subject,book,chapter_order,chapter_title,concept,views\nCUR-7M-4-1,2026-27,7,Mathematics,Mathematics Part 1,4,Lines and Angles,Complementary and supplementary angles,4"
        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Curriculum Catalogue Import Preview</h1>
              <p class="muted">Map columns and preview additions, title corrections, duplicates, and missing identifiers before applying. Internal IDs remain stable.</p>
            </div>
            <a href="/council/curriculum" class="btn">Back to Resources</a>
          </div>
          <form method="post" action="/council/curriculum/import">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            <input type="hidden" name="mode" value="preview">
            <div class="form-group">
              <label for="imp-src">Source sheet / tab name</label>
              <input id="imp-src" name="source_name" type="text" value="school_curriculum_sheet.csv" required>
            </div>
            <div class="grid-4">
              <div class="form-group"><label for="m-year">Year column</label><input id="m-year" name="col_year" type="text" value="year"></div>
              <div class="form-group"><label for="m-grade">Grade column</label><input id="m-grade" name="col_grade" type="text" value="grade"></div>
              <div class="form-group"><label for="m-subj">Subject column</label><input id="m-subj" name="col_subject" type="text" value="subject"></div>
              <div class="form-group"><label for="m-book">Book/Part column</label><input id="m-book" name="col_book" type="text" value="book"></div>
              <div class="form-group"><label for="m-ord">Chapter order column</label><input id="m-ord" name="col_chapter_order" type="text" value="chapter_order"></div>
              <div class="form-group"><label for="m-title">Chapter title column</label><input id="m-title" name="col_chapter_title" type="text" value="chapter_title"></div>
              <div class="form-group"><label for="m-con">Concept column</label><input id="m-con" name="col_concept" type="text" value="concept"></div>
              <div class="form-group"><label for="m-id">Row ID column</label><input id="m-id" name="col_row_id" type="text" value="row_id"></div>
            </div>
            <div class="form-group">
              <label for="imp-csv">Paste CSV rows</label>
              <textarea id="imp-csv" name="csv_text" rows="8" required>{esc(sample_csv)}</textarea>
            </div>
            <button type="submit" class="btn btn-primary">Preview import</button>
          </form>
        </div>
        <section class="card">
          <h2 class="card-title">Import History</h2>
          <div class="table-scroll"><table><thead><tr><th>Time</th><th>Source</th><th>Actor</th><th>Summary</th></tr></thead><tbody>{run_rows}</tbody></table></div>
        </section>
        """
        return Response.html(render_page(title="Curriculum Import", body_html=body, ctx=req.ctx, active_nav="curriculum"))

    @router.post("/council/curriculum/import")
    def import_post(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.has_effective_role("resource_sec") or req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Curriculum import is restricted.")
        mode = req.form_one("mode", "preview")
        csv_text = req.form_one("csv_text")
        source_name = req.form_one("source_name", "import.csv")
        mapping = {
            "year": req.form_one("col_year", "year"),
            "grade": req.form_one("col_grade", "grade"),
            "subject": req.form_one("col_subject", "subject"),
            "book": req.form_one("col_book", "book"),
            "chapter_order": req.form_one("col_chapter_order", "chapter_order"),
            "chapter_title": req.form_one("col_chapter_title", "chapter_title"),
            "concept": req.form_one("col_concept", "concept"),
            "row_id": req.form_one("col_row_id", "row_id"),
            "views": req.form_one("col_views", "views"),
        }
        _, rows = parse_curriculum_csv(csv_text)

        if mode == "apply":
            with transaction(req.conn):
                summary = apply_curriculum_rows(
                    req.conn,
                    rows=rows,
                    actor_person_id=req.ctx.person_id,
                    source_name=source_name,
                    mapping=mapping,
                    default_year=req.config.academic_year,
                )
            return Response.redirect("/council/curriculum?msg=" + quote(f"Import applied: {json.dumps(summary)}"))

        preview = preview_curriculum_rows(req.conn, rows, mapping, req.config.academic_year)
        hidden_mapping = "".join(f'<input type="hidden" name="col_{esc(k)}" value="{esc(v)}">' for k, v in mapping.items())
        body = f"""
        <div class="card">
          <h1>Import Preview — {esc(source_name)}</h1>
          <ul>
            <li><strong>Total rows parsed:</strong> {preview['total_rows']}</li>
            <li><strong>Additions:</strong> {len(preview['additions'])}</li>
            <li><strong>Title updates (preserving internal IDs):</strong> {len(preview['updates'])}</li>
            <li><strong>Duplicate rows skipped:</strong> {len(preview['duplicate_rows'])}</li>
            <li><strong>Missing identifiers:</strong> {len(preview['missing_identifiers'])}</li>
            <li><strong>Unmatched records:</strong> {len(preview['unmatched_records'])}</li>
            <li><strong>Unchanged:</strong> {preview['unchanged']}</li>
          </ul>
          <form method="post" action="/council/curriculum/import" class="actions-inline">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            <input type="hidden" name="mode" value="apply">
            <input type="hidden" name="source_name" value="{esc(source_name)}">
            <input type="hidden" name="csv_text" value="{esc(csv_text)}">
            {hidden_mapping}
            <button type="submit" class="btn btn-primary">Confirm and Apply Import</button>
            <a href="/council/curriculum/import" class="btn">Cancel</a>
          </form>
        </div>
        """
        return Response.html(render_page(title="Import Preview", body_html=body, ctx=req.ctx, active_nav="curriculum"))

    @router.post("/council/curriculum/assign")
    def post_assign(req: Request) -> Response:
        assert req.ctx is not None
        create_curriculum_assignment(
            req.conn,
            req.config,
            req.ctx,
            curator_person_id=req.form_one("curator_person_id"),
            book_id=req.form_one("book_id"),
            scope_type=req.form_one("scope_type"),
            chapter_id=req.form_one("chapter_id") or None,
            brief=req.form_one("brief"),
            deadline=req.form_one("deadline"),
        )
        return Response.redirect("/council/curriculum?msg=" + quote("Curriculum assignment created."))

    @router.get("/council/curriculum/tasks/{chapter_task_id}")
    def view_chapter_task(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        task = req.conn.execute(
            """
            SELECT t.*, a.grade, a.subject, a.brief, a.deadline, b.book_or_part,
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
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Chapter task not found</h1></div>", ctx=req.ctx), status="404 Not Found")

        is_sec_or_lead = req.ctx.has_effective_role("resource_sec") or req.ctx.is_leadership
        is_owner_curator = task["curator_person_id"] == req.ctx.effective_person_id
        if not (is_sec_or_lead or is_owner_curator):
            raise PermissionError("Private chapter workspace: restricted to assigned curator, Resource Secretaries, and Leadership.")

        concepts = req.conn.execute(
            "SELECT * FROM curriculum_concepts WHERE chapter_id = ? ORDER BY concept_order ASC",
            (task["chapter_id"],),
        ).fetchall()
        concept_map = {c["concept_id"]: c["concept_title"] for c in concepts}
        concept_checks = "".join(
            f'<label class="checkbox-item"><input type="checkbox" name="concept_ids" value="{esc(c["concept_id"])}"> {esc(c["concept_title"])}</label>'
            for c in concepts
        ) or "<span class='muted'>Chapter-level work (no sub-concepts listed in sheet).</span>"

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
                    signed_preview = sign_file_access_url(req.config.secret_key, latest_ver["version_id"], req.ctx.person_id, download=False)
                    signed_dl = sign_file_access_url(req.config.secret_key, latest_ver["version_id"], req.ctx.person_id, download=True)
                    open_link = (
                        f"<a href='{esc(signed_preview)}' target='_blank' rel='noopener' class='btn btn-sm'>Preview file</a> "
                        f"<a href='{esc(signed_dl)}' class='btn btn-sm'>Open original ({esc(latest_ver['original_filename'])})</a>"
                    )

            ver_hist = "".join(
                f"<li>v{v['version_num']} ({esc(v['created_at'][:16])}) — {esc(v['original_filename'] or v['external_url'])} {esc(v['notes'])}</li>"
                for v in vers
            )
            dec_hist = "".join(
                f"<li>v{d['version_num']}: {badge(d['decision'])} by {esc(d['reviewer_name'])} "
                + (f"(Score: {d['internal_score']}/10) " if d['internal_score'] else "")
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
                    <form method="post" action="/council/curriculum/items/{esc(it['item_id'])}/review" class="card" style="background:var(--color-surface-muted);margin-top:10px;">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <div class="actions-inline">
                        <div>
                          <label for="dec-{esc(it['item_id'])}">Decision</label>
                          <select id="dec-{esc(it['item_id'])}" name="decision">
                            <option value="approved">Approve item</option>
                            <option value="changes_requested">Request specific changes</option>
                            <option value="declined">Decline with reason</option>
                          </select>
                        </div>
                        {score_field}
                      </div>
                      <div class="form-group"><label for="cmt-{esc(it['item_id'])}">Comments / required changes</label><textarea id="cmt-{esc(it['item_id'])}" name="comment"></textarea></div>
                      <button type="submit" class="btn btn-sm btn-primary">Save item decision</button>
                    </form>
                    """
                elif it["status"] == "approved":
                    rev_form = f"""
                    <form method="post" action="/council/curriculum/items/{esc(it['item_id'])}/withdraw" class="actions-inline" style="margin-top:8px;">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <input name="reason" type="text" placeholder="Reason to withdraw approval" required style="min-height:36px;width:240px;">
                      <button type="submit" class="btn btn-sm btn-danger">Withdraw approval</button>
                    </form>
                    """

            revise_form = ""
            if is_owner_curator and it["status"] == "changes_requested":
                revise_form = f"""
                <form method="post" action="/council/curriculum/tasks/{esc(tid)}/draft" enctype="multipart/form-data" class="card" style="background:var(--color-warn-bg);margin-top:10px;">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <input type="hidden" name="existing_item_id" value="{esc(it['item_id'])}">
                  <strong>Revise returned item (preserves earlier versions)</strong>
                  <div class="form-group"><label>Updated title</label><input name="title" type="text" value="{esc(it['title'])}" required></div>
                  <div class="grid-2">
                    <div class="form-group"><label>Upload revised file</label><input name="resource_file" type="file"></div>
                    <div class="form-group"><label>Or updated link</label><input name="external_url" type="url"></div>
                  </div>
                  <div class="form-group"><label>Revision note</label><input name="notes" type="text"></div>
                  <button type="submit" class="btn btn-sm btn-primary">Save revision draft</button>
                </form>
                """

            item_cards.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h3 class="card-title">{esc(it['title'])} {badge(it['status'])}</h3>
                  <p class="muted">Kind: {esc(it['item_kind'])} &bull; Current v{it['current_version_num']} &bull; Concepts: {esc(', '.join(c_names) or 'General chapter coverage')}</p>
                </div>
                <div class="actions-inline">{open_link}</div>
              </div>
              {f"<p><strong>Latest feedback:</strong> {esc(it['latest_comment'])}</p>" if it['latest_comment'] else ""}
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
                  <strong>Submit chapter's ready items for Academic Resource Cell review</strong>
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
                  <div class="form-group"><label for="ri-file">Upload private PDF, worksheet, or image</label><input id="ri-file" name="resource_file" type="file"></div>
                  <div class="form-group"><label for="ri-url">Or supported video/file link (https://...)</label><input id="ri-url" name="external_url" type="url"></div>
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
              <form method="post" action="/council/curriculum/tasks/{esc(tid)}/coverage-note" class="actions-inline" style="margin:12px 0;">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <label for="cov-note" class="sr-only">Required coverage clarification</label>
                <input id="cov-note" name="required_coverage_note" type="text" value="{esc(task['required_coverage_note'])}" placeholder="Clarify required coverage (e.g. worksheet + examples + practice)" style="flex:1;">
                <button type="submit" class="btn btn-sm">Save coverage note</button>
              </form>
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
              <h1>Grade {task['grade']} {esc(task['subject'])} &bull; {esc(task['chapter_title'])}</h1>
              <p class="muted">{esc(task['book_or_part'])} &bull; Curator: {esc(task['curator_name'])} &bull; Review owner: {esc(task['review_owner_name'] or 'Unclaimed')} &bull; {badge(task['status'])}</p>
            </div>
            <a href="/council/curriculum" class="btn">Back to Resources</a>
          </div>
          <p><strong>Brief:</strong> {esc(task['brief'] or 'Standard chapter coverage')} &bull; <strong>Deadline:</strong> {esc(task['deadline'] or 'Open')}</p>
          {f"<p><strong>Required coverage note:</strong> {esc(task['required_coverage_note'])}</p>" if task['required_coverage_note'] else ""}
        </div>
        {sec_controls}
        {submit_box}
        {"".join(item_cards) or "<div class='card'><p class='muted'>No resource items drafted yet.</p></div>"}
        {curator_draft_form}
        """
        return Response.html(render_page(title=task["chapter_title"], body_html=body, ctx=req.ctx, active_nav="curriculum", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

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
            submit_chapter_items(req.conn, req.config, req.ctx, chapter_task_id=tid, item_ids=req.form_list("item_ids"))
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Submitted to Academic Resource Cell Secretaries."))
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/submissions/{submission_id}/claim")
    def post_claim_submission(req: Request) -> Response:
        assert req.ctx is not None
        sid = req.path_params["submission_id"]
        sub = req.conn.execute("SELECT chapter_task_id FROM resource_submissions WHERE submission_id = ?", (sid,)).fetchone()
        tid = sub["chapter_task_id"] if sub else ""
        try:
            claim_submission_review(req.conn, req.ctx, sid)
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Review claimed."))
        except ConflictError as exc:
            return Response.redirect(f"/council/curriculum?err=" + quote(str(exc)))

    @router.post("/council/curriculum/items/{item_id}/review")
    def post_review_item(req: Request) -> Response:
        assert req.ctx is not None
        iid = req.path_params["item_id"]
        it = req.conn.execute("SELECT chapter_task_id FROM resource_items WHERE item_id = ?", (iid,)).fetchone()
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
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Item decision recorded."))
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.post("/council/curriculum/items/{item_id}/withdraw")
    def post_withdraw_item(req: Request) -> Response:
        assert req.ctx is not None
        iid = req.path_params["item_id"]
        it = req.conn.execute("SELECT chapter_task_id FROM resource_items WHERE item_id = ?", (iid,)).fetchone()
        tid = it["chapter_task_id"] if it else ""
        withdraw_item_approval(req.conn, req.config, req.ctx, item_id=iid, reason=req.form_one("reason"))
        return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Approval withdrawn and logged."))

    @router.post("/council/curriculum/tasks/{chapter_task_id}/coverage-note")
    def post_cov_note(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        row = req.conn.execute("SELECT chapter_id FROM chapter_tasks WHERE chapter_task_id = ?", (tid,)).fetchone()
        if row:
            update_chapter_coverage_note(req.conn, req.ctx, row["chapter_id"], req.form_one("required_coverage_note"))
        return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Coverage requirement updated."))

    @router.post("/council/curriculum/tasks/{chapter_task_id}/accept")
    def post_accept_chapter(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["chapter_task_id"]
        try:
            accept_chapter_task(req.conn, req.config, req.ctx, tid)
            return Response.redirect(f"/council/curriculum/tasks/{tid}?msg=" + quote("Chapter accepted and added to internal approved collection."))
        except ValueError as exc:
            return Response.redirect(f"/council/curriculum/tasks/{tid}?err=" + quote(str(exc)))

    @router.get("/council/curriculum/approved")
    def approved_collection(req: Request) -> Response:
        assert req.ctx is not None
        rows = req.conn.execute(
            """
            SELECT i.*, a.grade, a.subject, b.book_or_part, c.chapter_order, c.chapter_title,
                   v.version_id, v.external_url, v.original_filename
            FROM resource_items i
            JOIN chapter_tasks t ON t.chapter_task_id = i.chapter_task_id
            JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
            JOIN curriculum_books b ON b.book_id = a.book_id
            JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
            JOIN resource_item_versions v ON v.item_id = i.item_id AND v.version_num = i.current_version_num
            WHERE i.is_public_to_approved_collection = 1 AND i.status = 'approved'
            ORDER BY a.grade, a.subject, b.book_or_part, c.chapter_order
            """
        ).fetchall()
        list_rows = []
        for r in rows:
            if r["external_url"]:
                link_html = f"<a href='{esc(r['external_url'])}' target='_blank' rel='noopener' class='btn btn-sm'>Open link</a>"
            else:
                url = sign_file_access_url(req.config.secret_key, r["version_id"], req.ctx.person_id)
                link_html = f"<a href='{esc(url)}' target='_blank' rel='noopener' class='btn btn-sm'>Open resource</a>"
            list_rows.append(
                f"<tr><td>Grade {r['grade']} {esc(r['subject'])}</td><td>{esc(r['book_or_part'])} &bull; Ch {r['chapter_order']}: {esc(r['chapter_title'])}</td>"
                f"<td>{esc(r['title'])}</td><td>{link_html}</td></tr>"
            )
        body = f"""
        <div class="card">
          <h1>Internal Approved Resource Collection</h1>
          <p class="muted">Provisional destination for council-approved resources indexed by grade, subject, book, and chapter. Board-page release remains pending school approval.</p>
          <div class="table-scroll">
            <table><thead><tr><th>Grade &amp; Subject</th><th>Book &amp; Chapter</th><th>Resource</th><th>Access</th></tr></thead>
            <tbody>{"".join(list_rows) or "<tr><td colspan='4' class='muted'>No chapters accepted into the internal collection yet.</td></tr>"}</tbody></table>
          </div>
        </div>
        """
        return Response.html(render_page(title="Approved Collection", body_html=body, ctx=req.ctx, active_nav="collection"))

    @router.get("/council/files/{version_id}")
    def download_private_file(req: Request) -> Response:
        assert req.ctx is not None
        vid = req.path_params["version_id"]
        ver = can_access_resource_version(req.conn, req.ctx, vid)
        if not ver or not ver["stored_file_path"]:
            return Response.html("<h1>404 Not Found</h1>", status="404 Not Found")

        dl = req.query_one("download") == "1"
        if "sig" in req.query or "expires" in req.query:
            if not verify_file_access_signature(req.config.secret_key, vid, req.ctx.person_id, req.query_one("expires"), req.query_one("sig"), download=dl):
                raise PermissionError("Time-limited file access link expired or invalid.")

        file_path = req.config.upload_dir / ver["stored_file_path"]
        if not file_path.is_file():
            return Response.html("<h1>404 Not Found</h1>", status="404 Not Found")
        data = file_path.read_bytes()
        disp = "attachment" if dl else "inline"
        safe_name = ver["original_filename"].replace('"', "") or "resource"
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
