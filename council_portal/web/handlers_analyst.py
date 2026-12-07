"""Academic analyst induction (AA-01..AA-12), fieldwork observations, and multi-visit reports."""

from __future__ import annotations

import json
from urllib.parse import quote

from council_portal.config import DEFAULT_VENUES, TIMETABLE_SLOTS
from council_portal.domain import count_words
from council_portal.services.analyst_service import (
    CutoffError,
    assign_induction_case,
    auto_assign_all_induction_cases,
    can_view_induction_assignment,
    claim_observation_report,
    create_combined_report,
    escalate_observation_report,
    post_report_clarification,
    record_report_outcome_and_close,
    release_induction_mapping,
    reopen_induction_cutoff,
    save_induction_draft,
    save_observation_notes,
    schedule_observation_visit,
    submit_induction_response,
)
from council_portal.services.mentoring_service import ConflictError
from council_portal.web.router import Request, Response, Router
from council_portal.web.templates import badge, esc, render_page


def register_analyst_routes(router: Router) -> None:
    @router.get("/council/analyst")
    def analyst_hub(req: Request) -> Response:
        assert req.ctx is not None
        ctx = req.ctx
        pid = ctx.effective_person_id
        parts: list[str] = ["<h1>Research and Insights</h1>"]

        # Analyst Workspace
        if ctx.has_effective_role("analyst"):
            ind = req.conn.execute(
                "SELECT * FROM induction_assignments WHERE analyst_person_id = ? AND status IN ('released', 'submitted')",
                (pid,),
            ).fetchone()
            if ind:
                fc = json.loads(ind["frozen_case_json"])
                parts.append(f"""
                <section class="card">
                  <div class="card-row">
                    <div>
                      <h2 class="card-title">{esc(fc['batch_title'])} &bull; {esc(ind['case_id'])}</h2>
                      <p><strong>{esc(fc['title'])}</strong> &bull; Classroom Grade {fc['classroom_grade']} {esc(fc['subject'])}</p>
                      <p class="muted">Due {esc(fc['due_date'])} &bull; {badge(ind['status'])}</p>
                    </div>
                    <a href="/council/analyst/induction/{esc(ind['induction_assignment_id'])}" class="btn btn-primary">
                      {"View submission" if ind["status"] == "submitted" else "Open induction case"}
                    </a>
                  </div>
                </section>
                """)

            visits = req.conn.execute(
                "SELECT * FROM observation_visits WHERE analyst_person_id = ? ORDER BY visit_date DESC",
                (pid,),
            ).fetchall()
            v_rows = []
            visit_checks = []
            for v in visits:
                lbl = "Finish observation notes" if v["status"] == "done_unfinished" else v["status"].replace("_", " ").title()
                v_rows.append(
                    f"<tr><td>{esc(v['visit_date'])} ({esc(v['slot'])})</td>"
                    f"<td>Grade {v['grade']}-{esc(v['section'])} {esc(v['subject'])}<br><span class='muted'>{esc(v['classroom'])}</span></td>"
                    f"<td>{badge(v['status'], lbl)}</td>"
                    f"<td><a href='/council/analyst/observations/{esc(v['visit_id'])}' class='btn btn-sm'>Open observation</a></td></tr>"
                )
                visit_checks.append(
                    f'<label class="checkbox-item"><input type="checkbox" name="cited_visit_ids" value="{esc(v["visit_id"])}"> '
                    f'{esc(v["visit_date"])} G{v["grade"]}-{esc(v["section"])} {esc(v["subject"])}</label>'
                )

            my_reports = req.conn.execute(
                "SELECT * FROM observation_reports WHERE analyst_person_id = ? ORDER BY created_at DESC",
                (pid,),
            ).fetchall()
            rep_rows = "".join(
                f"<tr><td><a href='/council/analyst/reports/{esc(r['report_id'])}'>{esc(r['report_id'])}</a></td>"
                f"<td>Grade {r['grade']} {esc(r['subject'])} ({esc(r['change_category'])})</td>"
                f"<td>{badge(r['status'])}</td>"
                f"<td>{esc(r['outcome_summary'] or '—')}</td></tr>"
                for r in my_reports
            ) or "<tr><td colspan='4' class='muted'>No multi-visit reports submitted yet.</td></tr>"

            parts.append(f"""
            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Classroom Observations</h2>
                <div class="banner banner-info">Observe quietly during the scheduled lesson. Avoid student names in free-text observations.</div>
                <div class="table-scroll">
                  <table><thead><tr><th>Date &amp; Slot</th><th>Class</th><th>Status</th><th>Action</th></tr></thead>
                  <tbody>{"".join(v_rows) or "<tr><td colspan='4' class='muted'>No visits scheduled yet.</td></tr>"}</tbody></table>
                </div>
              </section>
              <section class="card">
                <h2 class="card-title">My Multi-Visit Reports &amp; Outcomes</h2>
                <div class="table-scroll">
                  <table><thead><tr><th>Report</th><th>Area</th><th>Status</th><th>Outcome</th></tr></thead><tbody>{rep_rows}</tbody></table>
                </div>
              </section>
            </div>

            <section class="card">
              <h2 class="card-title">Create Combined Multi-Visit Report</h2>
              <form method="post" action="/council/analyst/reports/create">
                <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                <div class="grid-3">
                  <div class="form-group"><label for="cr-grade">Grade</label><input id="cr-grade" name="grade" type="number" min="1" max="12" value="5" required></div>
                  <div class="form-group"><label for="cr-subj">Subject</label><input id="cr-subj" name="subject" type="text" required></div>
                  <div class="form-group"><label for="cr-cat">Change category</label>
                    <select id="cr-cat" name="change_category">
                      <option value="teaching">Teaching change</option>
                      <option value="curriculum">Curriculum change</option>
                      <option value="study">Study change</option>
                    </select>
                  </div>
                </div>
                <div class="form-group"><label>Cite visits for this grade &amp; subject</label><div class="checkbox-row">{"".join(visit_checks) or "<span class='muted'>Complete an observation visit first.</span>"}</div></div>
                <div class="form-group"><label for="cr-pat">Repeated pattern or exception</label><textarea id="cr-pat" name="pattern_or_exception" required></textarea></div>
                <div class="grid-2">
                  <div class="form-group"><label for="cr-obs">Observation (what happened, distinct from interpretation)</label><textarea id="cr-obs" name="observation_summary" required></textarea></div>
                  <div class="form-group"><label for="cr-int">Interpretation (why it matters)</label><textarea id="cr-int" name="interpretation" required></textarea></div>
                </div>
                <div class="grid-2">
                  <div class="form-group"><label for="cr-prop">Suggested change</label><textarea id="cr-prop" name="proposed_change" required></textarea></div>
                  <div class="form-group"><label for="cr-eff">How to check its effect</label><textarea id="cr-eff" name="effect_check_method" required></textarea></div>
                </div>
                <button type="submit" class="btn btn-primary">Submit combined report</button>
              </form>
            </section>
            """)

        # Research & Insights Secretary Desk
        if ctx.has_effective_role("research_sec") or ctx.is_leadership:
            cases = req.conn.execute("SELECT * FROM induction_cases ORDER BY case_id ASC").fetchall()
            analysts = req.conn.execute(
                """
                SELECT p.person_id, p.full_name, ra.grade
                FROM persons p
                JOIN role_assignments ra ON ra.person_id = p.person_id
                WHERE ra.academic_year = ? AND ra.role_code = 'analyst' AND ra.is_active = 1 AND p.is_active = 1
                ORDER BY ra.grade, p.full_name
                """,
                (req.config.academic_year,),
            ).fetchall()
            asg_rows_db = req.conn.execute(
                """
                SELECT ia.*, p.full_name AS analyst_name, s.submitted_at_ist
                FROM induction_assignments ia
                JOIN persons p ON p.person_id = ia.analyst_person_id
                LEFT JOIN induction_submissions s ON s.induction_assignment_id = ia.induction_assignment_id
                """
            ).fetchall()
            asg_by_case = {r["case_id"]: dict(r) for r in asg_rows_db}

            ind_table_rows = []
            for c in cases:
                asg = asg_by_case.get(c["case_id"])
                if asg:
                    link = f"<a href='/council/analyst/induction/{esc(asg['induction_assignment_id'])}' class='btn btn-sm'>Open</a>"
                    assigned_col = esc(asg["analyst_name"])
                    state_col = f"{badge(asg['status'])} {esc(asg['submitted_at_ist'] or '')}"
                else:
                    matching_analysts = "".join(
                        f'<option value="{esc(a["person_id"])}">{esc(a["full_name"])} (G{a["grade"]})</option>'
                        for a in analysts
                        if a["grade"] == c["analyst_grade"]
                    )
                    assigned_col = f"""
                    <form method="post" action="/council/analyst/induction/assign" class="actions-inline">
                      <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                      <input type="hidden" name="case_id" value="{esc(c['case_id'])}">
                      <select name="analyst_person_id" style="min-height:36px;width:190px;">{matching_analysts}</select>
                      <button type="submit" class="btn btn-sm">Assign</button>
                    </form>
                    """
                    state_col = badge("assigned", "Unassigned")
                    link = ""
                ind_table_rows.append(
                    f"<tr><td><strong>{esc(c['case_id'])}</strong> (G{c['analyst_grade']})<br><span class='muted'>{esc(c['title'])}</span></td>"
                    f"<td>{assigned_col}</td><td>{state_col}</td><td>{link}</td></tr>"
                )

            unreleased_cnt = sum(1 for a in asg_by_case.values() if a["status"] == "assigned")
            reports = req.conn.execute(
                """
                SELECT r.*, ap.full_name AS analyst_name, cp.full_name AS claimer_name
                FROM observation_reports r
                JOIN persons ap ON ap.person_id = r.analyst_person_id
                LEFT JOIN persons cp ON cp.person_id = r.claimed_by_person_id
                ORDER BY r.created_at DESC
                """
            ).fetchall()
            r_rows = "".join(
                f"<tr><td><a href='/council/analyst/reports/{esc(r['report_id'])}'>{esc(r['report_id'])}</a></td>"
                f"<td>Grade {r['grade']} {esc(r['subject'])}</td>"
                f"<td>{esc(r['analyst_name'])}</td>"
                f"<td>{badge(r['status'])} {esc(r['claimer_name'] or '')}</td></tr>"
                for r in reports
            ) or "<tr><td colspan='4' class='muted'>No observation reports submitted yet.</td></tr>"

            analyst_opts = "".join(f'<option value="{esc(a["person_id"])}">{esc(a["full_name"])} (G{a["grade"]})</option>' for a in analysts)
            slot_opts = "".join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in TIMETABLE_SLOTS)

            parts.append(f"""
            <section class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">December 2026 Induction — Cases &amp; Receipts</h2>
                  <p class="muted">12 cases (G6x2, G7x6, G8, G9, G11, G12). Private assignment before release; repeated release never duplicates assignments.</p>
                </div>
                <div class="actions-inline">
                  <form method="post" action="/council/analyst/induction/auto-assign" style="display:inline;">
                    <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                    <button type="submit" class="btn btn-sm">Match remaining by grade</button>
                  </form>
                  <form method="post" action="/council/analyst/induction/release" style="display:inline;">
                    <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                    <button type="submit" class="btn btn-primary">Release assigned ({unreleased_cnt} ready)</button>
                  </form>
                </div>
              </div>
              <div class="table-scroll" style="margin-top:12px;">
                <table><thead><tr><th>Case</th><th>Assigned Analyst</th><th>State &amp; Receipt (IST)</th><th>Open</th></tr></thead>
                <tbody>{"".join(ind_table_rows)}</tbody></table>
              </div>
            </section>

            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Schedule Classroom Observation</h2>
                <form method="post" action="/council/analyst/observations/schedule">
                  <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                  <div class="form-group"><label for="obs-ana">Academic Analyst</label><select id="obs-ana" name="analyst_person_id">{analyst_opts}</select></div>
                  <div class="grid-2">
                    <div class="form-group"><label for="obs-date">Date (Mon-Sat)</label><input id="obs-date" name="visit_date" type="date" required></div>
                    <div class="form-group"><label for="obs-slot">Slot</label><select id="obs-slot" name="slot">{slot_opts}</select></div>
                  </div>
                  <div class="grid-3">
                    <div class="form-group"><label for="obs-g">Junior Grade</label><input id="obs-g" name="grade" type="number" min="1" max="8" value="5" required></div>
                    <div class="form-group"><label for="obs-sec">Section</label><input id="obs-sec" name="section" type="text" value="A" required></div>
                    <div class="form-group"><label for="obs-room">Classroom</label><input id="obs-room" name="classroom" type="text" value="Room 05" required></div>
                  </div>
                  <div class="form-group"><label for="obs-subj">Subject</label><input id="obs-subj" name="subject" type="text" required></div>
                  <button type="submit" class="btn btn-primary">Schedule observation</button>
                </form>
              </section>

              <section class="card">
                <h2 class="card-title">Shared Observation Report Inbox</h2>
                <div class="table-scroll">
                  <table><thead><tr><th>Report</th><th>Area</th><th>Analyst</th><th>Status &amp; Owner</th></tr></thead><tbody>{r_rows}</tbody></table>
                </div>
              </section>
            </div>
            """)

        return Response.html(
            render_page(
                title="Research & Insights",
                body_html="".join(parts),
                ctx=ctx,
                active_nav="analyst",
                flash_success=req.query_one("msg"),
                flash_error=req.query_one("err"),
            )
        )

    @router.post("/council/analyst/induction/assign")
    def post_ind_assign(req: Request) -> Response:
        assert req.ctx is not None
        try:
            assign_induction_case(req.conn, req.config, req.ctx, case_id=req.form_one("case_id"), analyst_person_id=req.form_one("analyst_person_id"))
            return Response.redirect("/council/analyst?msg=" + quote("Case assigned privately (not yet released)."))
        except (ConflictError, ValueError) as exc:
            return Response.redirect("/council/analyst?err=" + quote(str(exc)))

    @router.post("/council/analyst/induction/auto-assign")
    def post_ind_auto_assign(req: Request) -> Response:
        assert req.ctx is not None
        created = auto_assign_all_induction_cases(req.conn, req.config, req.ctx)
        return Response.redirect("/council/analyst?msg=" + quote(f"Matched {len(created)} case(s) privately by grade. Preview and release when ready."))

    @router.post("/council/analyst/induction/release")
    def post_ind_release(req: Request) -> Response:
        assert req.ctx is not None
        released = release_induction_mapping(req.conn, req.config, req.ctx)
        return Response.redirect("/council/analyst?msg=" + quote(f"Released {len(released)} induction case(s)."))

    @router.get("/council/analyst/induction/{assignment_id}")
    def view_induction_case(req: Request) -> Response:
        assert req.ctx is not None
        aid = req.path_params["assignment_id"]
        asg = req.conn.execute(
            """
            SELECT ia.*, p.full_name AS analyst_name
            FROM induction_assignments ia
            JOIN persons p ON p.person_id = ia.analyst_person_id
            WHERE ia.induction_assignment_id = ?
            """,
            (aid,),
        ).fetchone()
        if not asg:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Induction assignment not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        asg_d = dict(asg)
        if not can_view_induction_assignment(req.ctx, asg_d):
            raise PermissionError("Private induction case: you cannot view another analyst's case or an unreleased assignment.")

        fc = json.loads(asg_d["frozen_case_json"])
        draft = req.conn.execute("SELECT * FROM induction_drafts WHERE induction_assignment_id = ?", (aid,)).fetchone()
        sub = req.conn.execute("SELECT * FROM induction_submissions WHERE induction_assignment_id = ?", (aid,)).fetchone()

        visits_html = "".join(
            f"<div class='card'><strong>Visit {idx}</strong><p>{esc(v)}</p></div>"
            for idx, v in enumerate(fc["visits"], start=1)
        )

        if sub:
            ans = json.loads(sub["answers_json"])
            wc = json.loads(sub["word_counts_json"])
            qa_html = "".join(
                f"<div class='card'><strong>{esc(q['id'].upper())}: {esc(q['prompt'])}</strong>"
                f"<p>{esc(ans.get(q['id'], ''))}</p>"
                f"<p class='muted'>{wc.get(q['id'], 0)} words</p></div>"
                for q in fc["questions"]
            )
            reopen_html = ""
            if req.ctx.has_effective_role("research_sec") or req.ctx.is_leadership:
                reopen_html = f"""
                <section class="card">
                  <h2 class="card-title">Secretary Notes</h2>
                  <p class="muted">Frozen case version v{fc.get('case_version', 1)} paired above with original prompts.</p>
                </section>
                """
            body = f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h1>{esc(fc['title'])} ({esc(asg_d['case_id'])})</h1>
                  <p class="muted">Analyst: {esc(asg_d['analyst_name'])} (Grade {fc['analyst_grade']}) &bull; Fictional Grade {fc['classroom_grade']} {esc(fc['subject'])}</p>
                  <p><strong>Receipt:</strong> {esc(sub['submission_id'])} &bull; Submitted at {esc(sub['submitted_at_ist'])} (IST)</p>
                </div>
                <a href="/council/analyst" class="btn">Back to Research</a>
              </div>
            </div>
            <div class="grid-2">
              <section><h2>Classroom Visits</h2>{visits_html}</section>
              <section><h2>Submitted Answers (Paired with Frozen Prompts)</h2>{qa_html}{reopen_html}</section>
            </div>
            """
            return Response.html(render_page(title=fc["title"], body_html=body, ctx=req.ctx, active_nav="analyst", flash_success=req.query_one("msg")))

        draft_ans = json.loads(draft["answers_json"]) if draft else {}
        max_w = int(fc.get("max_words_per_answer", 100))
        boxes_html = "".join(
            f"<div class='form-group'>"
            f"<label for='ans-{esc(q['id'])}'>{esc(q['id'].upper())}. {esc(q['prompt'])}</label>"
            f"<textarea id='ans-{esc(q['id'])}' name='{esc(q['id'])}' data-question-id='{esc(q['id'])}' rows='4'>{esc(draft_ans.get(q['id'], ''))}</textarea>"
            f"<div id='wc-{esc(q['id'])}' class='word-counter'>{count_words(draft_ans.get(q['id'], ''))} / {max_w} words</div>"
            f"</div>"
            for q in fc["questions"]
        )

        sec_reopen = ""
        if req.ctx.has_effective_role("research_sec") or req.ctx.is_leadership:
            sec_reopen = f"""
            <section class="card">
              <h2 class="card-title">Exceptional Cutoff Extension (Research Secretary)</h2>
              <form method="post" action="/council/analyst/induction/{esc(aid)}/reopen" class="actions-inline">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <input name="new_cutoff_iso" type="text" value="{esc(asg_d['reopened_until_iso'] or '2026-12-27T23:59:59+05:30')}" style="width:260px;">
                <input name="reason" type="text" placeholder="Reason for reopening" required style="width:240px;">
                <button type="submit" class="btn btn-sm">Extend cutoff</button>
              </form>
            </section>
            """

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>{esc(fc['title'])} ({esc(asg_d['case_id'])})</h1>
              <p class="muted">Fictional Classroom Grade {fc['classroom_grade']} {esc(fc['subject'])} &bull; Due {esc(fc['due_date'])} &bull; Cutoff: {esc(asg_d['reopened_until_iso'] or fc['cutoff_iso'])}</p>
            </div>
            <a href="/council/analyst" class="btn">Back to Research</a>
          </div>
          <p>{esc(fc['instructions'])}</p>
        </div>
        {sec_reopen}
        <div class="grid-2">
          <section>
            <h2>Four Ordered Visits</h2>
            {visits_html}
          </section>
          <section class="card">
            <div class="card-row">
              <h2 class="card-title" style="margin:0;">Your Five Answers (Max {max_w} words each)</h2>
              <span id="autosave-status" class="badge">{'Saved' if draft else 'Draft ready'}</span>
            </div>
            <form id="induction-form" method="post" action="/council/analyst/induction/{esc(aid)}/submit"
                  data-autosave-url="/council/analyst/induction/{esc(aid)}/draft"
                  data-assignment-id="{esc(aid)}"
                  data-max-words="{max_w}" style="margin-top:12px;">
              <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
              {boxes_html}
              <button type="submit" class="btn btn-primary">Confirm and Submit Final Response</button>
            </form>
          </section>
        </div>
        """
        return Response.html(render_page(title=fc["title"], body_html=body, ctx=req.ctx, active_nav="analyst", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/analyst/induction/{assignment_id}/draft")
    def post_ind_draft(req: Request) -> Response:
        assert req.ctx is not None
        aid = req.path_params["assignment_id"]
        payload = req.json_body()
        answers = payload.get("answers", {})
        res = save_induction_draft(req.conn, req.ctx, assignment_id=aid, answers=answers)
        return Response.json(res)

    @router.post("/council/analyst/induction/{assignment_id}/submit")
    def post_ind_submit(req: Request) -> Response:
        assert req.ctx is not None
        aid = req.path_params["assignment_id"]
        answers = {f"q{i}": req.form_one(f"q{i}") for i in range(1, 6)}
        try:
            submit_induction_response(req.conn, req.config, req.ctx, assignment_id=aid, answers=answers)
            return Response.redirect(f"/council/analyst/induction/{aid}?msg=" + quote("Final induction submission saved with timestamped receipt."))
        except (CutoffError, ValueError) as exc:
            return Response.redirect(f"/council/analyst/induction/{aid}?err=" + quote(str(exc)))

    @router.post("/council/analyst/induction/{assignment_id}/reopen")
    def post_ind_reopen(req: Request) -> Response:
        assert req.ctx is not None
        aid = req.path_params["assignment_id"]
        reopen_induction_cutoff(req.conn, req.ctx, assignment_id=aid, new_cutoff_iso=req.form_one("new_cutoff_iso"), reason=req.form_one("reason"))
        return Response.redirect(f"/council/analyst/induction/{aid}?msg=" + quote("Cutoff extended and logged."))

    @router.post("/council/analyst/observations/schedule")
    def post_obs_schedule(req: Request) -> Response:
        assert req.ctx is not None
        try:
            vid = schedule_observation_visit(
                req.conn,
                req.config,
                req.ctx,
                analyst_person_id=req.form_one("analyst_person_id"),
                visit_date=req.form_one("visit_date"),
                slot=req.form_one("slot"),
                classroom=req.form_one("classroom"),
                grade=int(req.form_one("grade")),
                section=req.form_one("section"),
                subject=req.form_one("subject"),
            )
            return Response.redirect(f"/council/analyst/observations/{vid}?msg=" + quote("Observation scheduled."))
        except (ConflictError, ValueError) as exc:
            return Response.redirect("/council/analyst?err=" + quote(str(exc)))

    @router.get("/council/analyst/observations/{visit_id}")
    def view_observation(req: Request) -> Response:
        assert req.ctx is not None
        vid = req.path_params["visit_id"]
        v = req.conn.execute(
            """
            SELECT o.*, p.full_name AS analyst_name
            FROM observation_visits o
            JOIN persons p ON p.person_id = o.analyst_person_id
            WHERE o.visit_id = ?
            """,
            (vid,),
        ).fetchone()
        if not v:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Observation not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        if not (req.ctx.is_leadership or req.ctx.has_effective_role("research_sec") or v["analyst_person_id"] == req.ctx.effective_person_id):
            raise PermissionError("You are not authorised to view another analyst's observation visit.")

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Observation — Grade {v['grade']}-{esc(v['section'])} {esc(v['subject'])}</h1>
              <p class="muted">{esc(v['visit_date'])} &bull; {esc(v['slot'])} ({esc(v['time_label'])}) &bull; {esc(v['classroom'])} &bull; Analyst: {esc(v['analyst_name'])} &bull; {badge(v['status'])}</p>
            </div>
            <a href="/council/analyst" class="btn">Back to Research</a>
          </div>
          <div class="banner banner-info">
            <strong>Quiet observation guidance:</strong> During the lesson, observe quietly. Afterwards, select <em>Mark observation done</em> and fill in all five prompts. Avoid student names in free-text observations.
          </div>
          <form method="post" action="/council/analyst/observations/{esc(vid)}/notes">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            <div class="form-group"><label for="p1">1. What was the class learning? Describe one task the teacher gave.</label><textarea id="p1" name="prompt1_learning">{esc(v['prompt1_learning'])}</textarea></div>
            <div class="form-group"><label for="p2">2. What helped students understand? Give one thing a student said, did or wrote.</label><textarea id="p2" name="prompt2_helped">{esc(v['prompt2_helped'])}</textarea></div>
            <div class="form-group"><label for="p3">3. Where did students get stuck, or what looked easy? What did you see that supports this?</label><textarea id="p3" name="prompt3_stuck_easy">{esc(v['prompt3_stuck_easy'])}</textarea></div>
            <div class="form-group"><label for="p4">4. What repeated or changed since the last visit? For a first visit, what will you watch next time?</label><textarea id="p4" name="prompt4_repeated_changed">{esc(v['prompt4_repeated_changed'])}</textarea></div>
            <div class="form-group"><label for="p5">5. What could the teacher or students try next, and how would you tell if it helped?</label><textarea id="p5" name="prompt5_try_next">{esc(v['prompt5_try_next'])}</textarea></div>
            <button type="submit" class="btn btn-primary">Mark observation done &amp; save notes</button>
          </form>
        </div>
        """
        return Response.html(render_page(title=f"Observation {vid}", body_html=body, ctx=req.ctx, active_nav="analyst", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/analyst/observations/{visit_id}/notes")
    def post_obs_notes(req: Request) -> Response:
        assert req.ctx is not None
        vid = req.path_params["visit_id"]
        status = save_observation_notes(
            req.conn,
            req.config,
            req.ctx,
            visit_id=vid,
            prompt1_learning=req.form_one("prompt1_learning"),
            prompt2_helped=req.form_one("prompt2_helped"),
            prompt3_stuck_easy=req.form_one("prompt3_stuck_easy"),
            prompt4_repeated_changed=req.form_one("prompt4_repeated_changed"),
            prompt5_try_next=req.form_one("prompt5_try_next"),
        )
        msg = "Observation notes completed and Research Secretary notified." if status == "notes_complete" else "Visit marked done — Finish observation notes remains visible until all 5 prompts are saved."
        return Response.redirect(f"/council/analyst/observations/{vid}?msg=" + quote(msg))

    @router.post("/council/analyst/reports/create")
    def post_create_report(req: Request) -> Response:
        assert req.ctx is not None
        rid = create_combined_report(
            req.conn,
            req.config,
            req.ctx,
            grade=int(req.form_one("grade")),
            subject=req.form_one("subject"),
            cited_visit_ids=req.form_list("cited_visit_ids"),
            pattern_or_exception=req.form_one("pattern_or_exception"),
            observation_summary=req.form_one("observation_summary"),
            interpretation=req.form_one("interpretation"),
            change_category=req.form_one("change_category"),
            proposed_change=req.form_one("proposed_change"),
            effect_check_method=req.form_one("effect_check_method"),
        )
        return Response.redirect(f"/council/analyst/reports/{rid}?msg=" + quote("Combined report submitted to Research Secretaries."))

    @router.get("/council/analyst/reports/{report_id}")
    def view_report(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["report_id"]
        r = req.conn.execute(
            """
            SELECT r.*, ap.full_name AS analyst_name, cp.full_name AS claimer_name
            FROM observation_reports r
            JOIN persons ap ON ap.person_id = r.analyst_person_id
            LEFT JOIN persons cp ON cp.person_id = r.claimed_by_person_id
            WHERE r.report_id = ?
            """,
            (rid,),
        ).fetchone()
        if not r:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Report not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        if not (req.ctx.is_leadership or req.ctx.has_effective_role("research_sec") or r["analyst_person_id"] == req.ctx.effective_person_id):
            raise PermissionError("You are not authorised to view this observation report.")

        comments = req.conn.execute(
            """
            SELECT c.*, p.full_name FROM observation_report_comments c
            JOIN persons p ON p.person_id = c.author_person_id
            WHERE c.report_id = ? ORDER BY c.comment_id ASC
            """,
            (rid,),
        ).fetchall()
        cmt_html = "".join(
            f"<div class='card'><strong>{esc(c['full_name'])}</strong> ({esc(c['author_role'])}, {esc(c['created_at'][:16])})<p>{esc(c['message'])}</p></div>"
            for c in comments
        ) or "<p class='muted'>No clarification messages yet.</p>"

        is_sec_or_lead = req.ctx.is_leadership or req.ctx.has_effective_role("research_sec")
        sec_actions = ""
        if is_sec_or_lead:
            claim_html = (
                f"<p><strong>Claimed by:</strong> {esc(r['claimer_name'])}</p>"
                if r["claimed_by_person_id"]
                else f"""
                <form method="post" action="/council/analyst/reports/{esc(rid)}/claim" style="margin-bottom:12px;">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <button type="submit" class="btn btn-primary">Claim report</button>
                </form>
                """
            )
            sec_actions = f"""
            <section class="card">
              <h2 class="card-title">Secretary / Leadership Actions</h2>
              {claim_html}
              <form method="post" action="/council/analyst/reports/{esc(rid)}/escalate" class="card" style="background:var(--color-surface-muted);">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <div class="form-group"><label for="esc-note">Escalate to General Secretaries (written note)</label><textarea id="esc-note" name="escalation_note" required></textarea></div>
                <button type="submit" class="btn btn-sm">Escalate report</button>
              </form>
              <form method="post" action="/council/analyst/reports/{esc(rid)}/outcome" class="card" style="background:var(--color-surface-muted);">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <strong>Record Outcome &amp; Close (retained for monthly review)</strong>
                <div class="checkbox-row" style="margin:8px 0;">
                  <label class="checkbox-item"><input type="checkbox" name="suggestion_shared" value="1" {"checked" if r["suggestion_shared"] else ""}> Shared</label>
                  <label class="checkbox-item"><input type="checkbox" name="suggestion_agreed" value="1" {"checked" if r["suggestion_agreed"] else ""}> Agreed</label>
                  <label class="checkbox-item"><input type="checkbox" name="suggestion_tried" value="1" {"checked" if r["suggestion_tried"] else ""}> Tried</label>
                </div>
                <div class="form-group"><label for="out-sum">What happened / outcome</label><textarea id="out-sum" name="outcome_summary">{esc(r['outcome_summary'])}</textarea></div>
                <div class="form-group"><label for="cls-rsn">Closure reason</label><input id="cls-rsn" name="closure_reason" type="text" value="{esc(r['closure_reason'])}"></div>
                <button type="submit" class="btn btn-primary">Save outcome &amp; close</button>
              </form>
            </section>
            """

        clar_check = (
            '<label class="checkbox-item"><input type="checkbox" name="request_clarification" value="1"> Mark as clarification requested (emails analyst)</label>'
            if is_sec_or_lead
            else ""
        )

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Observation Report {esc(rid)}</h1>
              <p class="muted">Grade {r['grade']} {esc(r['subject'])} &bull; Analyst: {esc(r['analyst_name'])} &bull; Category: {esc(r['change_category'])} &bull; {badge(r['status'])}</p>
            </div>
            <a href="/council/analyst" class="btn">Back to Research</a>
          </div>
          <p><strong>Cited visits:</strong> {esc(', '.join(json.loads(r['cited_visit_ids_json'])))}</p>
          <p><strong>Pattern or exception:</strong> {esc(r['pattern_or_exception'])}</p>
          <p><strong>Observation (factual):</strong> {esc(r['observation_summary'])}</p>
          <p><strong>Interpretation:</strong> {esc(r['interpretation'])}</p>
          <p><strong>Suggested change:</strong> {esc(r['proposed_change'])}</p>
          <p><strong>How to check effect:</strong> {esc(r['effect_check_method'])}</p>
          {f"<p><strong>Escalation note:</strong> {esc(r['escalation_note'])}</p>" if r['escalation_note'] else ""}
          {f"<p><strong>Recorded outcome:</strong> {esc(r['outcome_summary'])} (Shared: {'Yes' if r['suggestion_shared'] else 'No'}, Agreed: {'Yes' if r['suggestion_agreed'] else 'No'}, Tried: {'Yes' if r['suggestion_tried'] else 'No'})</p>" if r['outcome_summary'] else ""}
        </div>

        {sec_actions}

        <section class="card">
          <h2 class="card-title">Clarification &amp; Discussion on This Record</h2>
          {cmt_html}
          <form method="post" action="/council/analyst/reports/{esc(rid)}/comment">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            {clar_check}
            <div class="form-group"><label for="rep-msg">Message</label><textarea id="rep-msg" name="message" required></textarea></div>
            <button type="submit" class="btn btn-primary">Post message</button>
          </form>
        </section>
        """
        return Response.html(render_page(title=f"Report {rid}", body_html=body, ctx=req.ctx, active_nav="analyst", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/analyst/reports/{report_id}/claim")
    def post_claim_report(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["report_id"]
        try:
            claim_observation_report(req.conn, req.ctx, rid)
            return Response.redirect(f"/council/analyst/reports/{rid}?msg=" + quote("Report claimed."))
        except ConflictError as exc:
            return Response.redirect(f"/council/analyst/reports/{rid}?err=" + quote(str(exc)))

    @router.post("/council/analyst/reports/{report_id}/comment")
    def post_report_comment(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["report_id"]
        post_report_clarification(
            req.conn,
            req.config,
            req.ctx,
            report_id=rid,
            message=req.form_one("message"),
            request_clarification=req.form_one("request_clarification") == "1",
        )
        return Response.redirect(f"/council/analyst/reports/{rid}?msg=" + quote("Message posted."))

    @router.post("/council/analyst/reports/{report_id}/escalate")
    def post_escalate_report(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["report_id"]
        escalate_observation_report(req.conn, req.config, req.ctx, report_id=rid, escalation_note=req.form_one("escalation_note"))
        return Response.redirect(f"/council/analyst/reports/{rid}?msg=" + quote("Report escalated to General Secretaries."))

    @router.post("/council/analyst/reports/{report_id}/outcome")
    def post_report_outcome(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["report_id"]
        record_report_outcome_and_close(
            req.conn,
            req.config,
            req.ctx,
            report_id=rid,
            suggestion_shared=req.form_one("suggestion_shared") == "1",
            suggestion_agreed=req.form_one("suggestion_agreed") == "1",
            suggestion_tried=req.form_one("suggestion_tried") == "1",
            outcome_summary=req.form_one("outcome_summary"),
            closure_reason=req.form_one("closure_reason"),
        )
        return Response.redirect(f"/council/analyst/reports/{rid}?msg=" + quote("Outcome recorded and analyst notified."))
