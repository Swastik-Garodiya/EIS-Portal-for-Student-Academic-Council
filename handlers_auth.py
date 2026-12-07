"""Authentication, board resource fixtures, workspace home, My Activity, and leadership directory."""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import quote

from council_portal.config import ROLE_DEFINITIONS
from council_portal.domain import now_ist, week_dates, week_monday
from council_portal.seeds import FIXTURE_BOARD_RESOURCES
from council_portal.services.auth_service import (
    authenticate_user,
    get_my_activity,
    logout_session,
    reset_member_password,
    search_accounts,
    set_account_active,
    upsert_roster_member,
)
from council_portal.services.mentoring_service import list_mentor_weekly_meetings
from council_portal.web.router import Request, Response, Router
from council_portal.web.templates import badge, esc, render_page, role_label


def _safe_next(raw_next: str) -> str:
    val = (raw_next or "").strip()
    if val.startswith("/") and not val.startswith("//"):
        return val
    return "/council"


def register_auth_routes(router: Router) -> None:
    @router.get("/", require_auth=False)
    def home(req: Request) -> Response:
        body = """
        <section class="card">
          <h1>Eurotools &bull; Euro International School, Sikar</h1>
          <p class="muted">Academic Year 2026-27 &bull; Existing Board Resources &amp; Academics Vertical Council Portal</p>
          <div class="banner banner-info">
            <strong>Integration Fixture Notice:</strong> Existing Grade 10 and Grade 12 board pages below are clearly labelled test fixtures pending connection to the authoritative Eurotools repository.
          </div>
          <div class="grid-3">
            <div class="card">
              <h2 class="card-title">Grade 10 Board Resources</h2>
              <p class="muted">Existing Eurotools board exam sample papers, marking schemes and question banks.</p>
              <a href="/boards/grade-10" class="btn">Open Grade 10 boards</a>
            </div>
            <div class="card">
              <h2 class="card-title">Grade 12 Board Resources</h2>
              <p class="muted">Existing Eurotools board derivations, numericals and past paper archive.</p>
              <a href="/boards/grade-12" class="btn">Open Grade 12 boards</a>
            </div>
            <div class="card">
              <h2 class="card-title">Academics Council Portal</h2>
              <p class="muted">Council sign-in for representatives, mentors, curators, analysts, secretaries and leadership.</p>
              <a href="/council" class="btn btn-primary">Enter Council Portal</a>
            </div>
          </div>
        </section>
        """
        return Response.html(render_page(title="Home", body_html=body, ctx=req.ctx))

    @router.get("/boards/grade-{grade}", require_auth=False)
    def board_grade(req: Request) -> Response:
        grade_str = req.path_params.get("grade", "")
        if grade_str not in {"10", "12"}:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Board page not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        grade_num = int(grade_str)
        items = FIXTURE_BOARD_RESOURCES[grade_num]
        cards = "".join(
            f"<div class='card'><h2 class='card-title'>{esc(it['title'])}</h2><p class='muted'>{esc(it['category'])} &bull; {esc(it['note'])}</p></div>"
            for it in items
        )
        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Grade {grade_num} Board Resources</h1>
              <p class="muted">Existing Eurotools board resources route (verified alongside /council).</p>
            </div>
            <a href="/council" class="btn btn-primary">Council Portal</a>
          </div>
        </div>
        {cards}
        """
        return Response.html(render_page(title=f"Grade {grade_num} Boards", body_html=body, ctx=req.ctx))

    @router.get("/council/login", require_auth=False)
    def login_get(req: Request) -> Response:
        next_url = _safe_next(req.query_one("next", "/council"))
        if req.ctx is not None:
            return Response.redirect(next_url)
        body = f"""
        <div class="card" style="max-width:520px;margin:0 auto;">
          <h1>Council Portal Sign-In</h1>
          <p class="muted">Enter your school-issued council ID and password. Gmail deep links open the target record after sign-in.</p>
          <form method="post" action="/council/login">
            <input type="hidden" name="next" value="{esc(next_url)}">
            <div class="form-group">
              <label for="council_id">Council ID</label>
              <input id="council_id" name="council_id" type="text" required autocomplete="username" placeholder="e.g. ss.sec1 or rep.g7">
            </div>
            <div class="form-group">
              <label for="password">Password</label>
              <input id="password" name="password" type="password" required autocomplete="current-password">
            </div>
            <button type="submit" class="btn btn-primary">Sign in to Council Portal</button>
          </form>
          <hr style="margin:20px 0;border:0;border-top:1px solid var(--color-border);">
          <p class="muted"><strong>Development Test Fixture Accounts</strong> (password: <code>Council@2026</code>):<br>
          <code>sumit.kumar</code> (Academic Head), <code>gs.ananya</code> (General Secretary), <code>ss.sec1</code> / <code>ss.sec2</code> (Student Support), <code>res.sec1</code> / <code>res.sec2</code> (Resource Sec), <code>ri.sec1</code> (Research Sec), <code>rep.g7</code> (Grade 7 Rep + 7-A Class Rep), <code>mentor.1</code> (Mentor + Curator), <code>curator.1</code>, <code>analyst.01</code>..<code>analyst.12</code>.</p>
        </div>
        """
        return Response.html(render_page(title="Council Sign-In", body_html=body))

    @router.post("/council/login", require_auth=False, check_csrf=False)
    def login_post(req: Request) -> Response:
        council_id = req.form_one("council_id")
        password = req.form_one("password")
        next_url = _safe_next(req.form_one("next", "/council"))
        session_info, err = authenticate_user(req.conn, req.config, council_id, password, req.client_ip)
        if not session_info:
            body = f"""
            <div class="card" style="max-width:520px;margin:0 auto;">
              <h1>Council Portal Sign-In</h1>
              <form method="post" action="/council/login">
                <input type="hidden" name="next" value="{esc(next_url)}">
                <div class="form-group">
                  <label for="council_id">Council ID</label>
                  <input id="council_id" name="council_id" type="text" required value="{esc(council_id)}">
                </div>
                <div class="form-group">
                  <label for="password">Password</label>
                  <input id="password" name="password" type="password" required>
                </div>
                <button type="submit" class="btn btn-primary">Sign in to Council Portal</button>
              </form>
            </div>
            """
            return Response.html(render_page(title="Council Sign-In", body_html=body, flash_error=err), status="401 Unauthorized")

        resp = Response.redirect(next_url)
        resp.set_cookie("eurotools_session", session_info["session_id"], http_only=True, max_age=req.config.session_ttl_hours * 3600, secure=req.config.cookie_secure)
        return resp

    @router.post("/council/logout")
    def logout_post(req: Request) -> Response:
        if req.ctx:
            logout_session(req.conn, req.ctx.session_id)
        resp = Response.redirect("/council/login")
        resp.set_cookie("eurotools_session", "", max_age=0)
        resp.set_cookie("eurotools_role", "", max_age=0)
        resp.set_cookie("eurotools_inspect", "", max_age=0)
        return resp

    @router.post("/council/switch-role")
    def switch_role(req: Request) -> Response:
        assert req.ctx is not None
        rc = req.form_one("role_code")
        resp = Response.redirect("/council")
        if rc in req.ctx.role_codes:
            resp.set_cookie("eurotools_role", rc, http_only=True, max_age=3600 * 24)
        return resp

    @router.get("/council")
    def workspace_home(req: Request) -> Response:
        assert req.ctx is not None
        ctx = req.ctx
        pid = ctx.effective_person_id
        blocks: list[str] = []

        # Interface example: My chapter card for Curators
        if ctx.has_effective_role("curator"):
            task_row = req.conn.execute(
                """
                SELECT t.*, a.grade, a.subject, c.chapter_title,
                       (SELECT COUNT(*) FROM curriculum_concepts cc WHERE cc.chapter_id = t.chapter_id) AS total_concepts,
                       (SELECT COUNT(*) FROM resource_items ri WHERE ri.chapter_task_id = t.chapter_task_id AND ri.status IN ('approved', 'submitted')) AS covered_items
                FROM chapter_tasks t
                JOIN curriculum_assignments a ON a.assignment_id = t.assignment_id
                JOIN curriculum_chapters c ON c.chapter_id = t.chapter_id
                WHERE t.curator_person_id = ? AND t.status != 'complete'
                ORDER BY CASE t.status WHEN 'returned' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, t.chapter_order ASC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()
            if task_row:
                subtitle = (
                    f"{task_row['covered_items']} of {task_row['total_concepts']} concepts covered"
                    if task_row["total_concepts"] > 0
                    else f"Status: {task_row['status'].replace('_', ' ').title()}"
                )
                blocks.append(f"""
                <div class="card">
                  <div class="card-row">
                    <div>
                      <h2 class="card-title">My chapter</h2>
                      <p>Grade {task_row['grade']} {esc(task_row['subject'])} / {esc(task_row['chapter_title'])}</p>
                      <p class="muted">{esc(subtitle)}</p>
                    </div>
                    <a href="/council/curriculum/tasks/{esc(task_row['chapter_task_id'])}" class="btn btn-primary">Continue chapter</a>
                  </div>
                </div>
                """)

        # Interface example: My observation + Induction card for Analysts
        if ctx.has_effective_role("analyst"):
            obs_row = req.conn.execute(
                """
                SELECT * FROM observation_visits
                WHERE analyst_person_id = ? AND status IN ('scheduled', 'done_unfinished')
                ORDER BY visit_date ASC LIMIT 1
                """,
                (pid,),
            ).fetchone()
            if obs_row:
                blocks.append(f"""
                <div class="card">
                  <div class="card-row">
                    <div>
                      <h2 class="card-title">My observation</h2>
                      <p>Grade {obs_row['grade']}-{esc(obs_row['section'])} {esc(obs_row['subject'])} / {esc(obs_row['visit_date'])}, {esc(obs_row['slot'])}</p>
                      <p class="muted">{esc(obs_row['status'].replace('_', ' ').title())} &bull; {esc(obs_row['classroom'])}</p>
                    </div>
                    <a href="/council/analyst/observations/{esc(obs_row['visit_id'])}" class="btn btn-primary">Open observation</a>
                  </div>
                </div>
                """)
            ind_row = req.conn.execute(
                "SELECT * FROM induction_assignments WHERE analyst_person_id = ? AND status IN ('released', 'submitted')",
                (pid,),
            ).fetchone()
            if ind_row:
                fc = json.loads(ind_row["frozen_case_json"])
                blocks.append(f"""
                <div class="card">
                  <div class="card-row">
                    <div>
                      <h2 class="card-title">December Induction Case ({esc(ind_row['case_id'])})</h2>
                      <p>{esc(fc['title'])} &bull; Classroom Grade {fc['classroom_grade']} {esc(fc['subject'])}</p>
                      <p class="muted">Due {esc(fc['due_date'])} &bull; {badge(ind_row['status'])}</p>
                    </div>
                    <a href="/council/analyst/induction/{esc(ind_row['induction_assignment_id'])}" class="btn btn-primary">{"View submission" if ind_row["status"] == "submitted" else "Open induction case"}</a>
                  </div>
                </div>
                """)

        # Mentor current week summary
        if ctx.has_effective_role("mentor"):
            mon = week_monday(now_ist().date())
            mtgs = list_mentor_weekly_meetings(req.conn, mentor_person_id=pid, week_start=mon, week_end=week_dates(mon)[-1])
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Mentor workspace — Current week</h2>
                  <p>{len(mtgs)} scheduled session(s) this week ({mon.isoformat()} to {week_dates(mon)[-1].isoformat()}).</p>
                </div>
                <div class="actions-inline">
                  <a href="/council/mentoring" class="btn btn-primary">Open timetable &amp; proposals</a>
                </div>
              </div>
            </div>
            """)

        # Representative quick card
        if ctx.has_effective_role("class_rep", "grade_rep"):
            pending_fbk = req.conn.execute(
                "SELECT COUNT(*) AS c FROM mentoring_feedback_tasks WHERE rep_person_id = ? AND status = 'pending'",
                (pid,),
            ).fetchone()["c"]
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Representative workspace</h2>
                  <p>Submit mentoring requests, raise grade concerns, and complete section feedback ({pending_fbk} pending feedback task(s)).</p>
                </div>
                <a href="/council/mentoring" class="btn btn-primary">Open requests &amp; feedback</a>
              </div>
            </div>
            """)

        # Secretary dashboards
        if ctx.has_effective_role("student_support_sec"):
            open_cnt = req.conn.execute("SELECT COUNT(*) AS c FROM mentoring_requests WHERE routed_cell = 'student_support' AND status IN ('open', 'claimed', 'referred')").fetchone()["c"]
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Student Support Secretary Inbox</h2>
                  <p>{open_cnt} open/claimed request(s) awaiting scheduling or series booking.</p>
                </div>
                <a href="/council/mentoring" class="btn btn-primary">Manage mentoring inbox</a>
              </div>
            </div>
            """)
        if ctx.has_effective_role("resource_sec"):
            rev_cnt = req.conn.execute("SELECT COUNT(*) AS c FROM resource_submissions WHERE status IN ('pending', 'in_review')").fetchone()["c"]
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Academic Resource Secretary Queue</h2>
                  <p>{rev_cnt} resource submission(s) awaiting review.</p>
                </div>
                <a href="/council/curriculum" class="btn btn-primary">Open curriculum &amp; reviews</a>
              </div>
            </div>
            """)
        if ctx.has_effective_role("research_sec"):
            rep_cnt = req.conn.execute("SELECT COUNT(*) AS c FROM observation_reports WHERE status IN ('submitted', 'claimed', 'clarification_requested')").fetchone()["c"]
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Research and Insights Secretary Desk</h2>
                  <p>{rep_cnt} active observation report(s); manage December induction cases and classroom visits.</p>
                </div>
                <a href="/council/analyst" class="btn btn-primary">Open research desk</a>
              </div>
            </div>
            """)

        if ctx.is_leadership:
            esc_cnt = req.conn.execute("SELECT COUNT(*) AS c FROM observation_reports WHERE status = 'escalated'").fetchone()["c"]
            gen_cnt = req.conn.execute("SELECT COUNT(*) AS c FROM mentoring_requests WHERE routed_cell = 'leadership' AND status = 'open'").fetchone()["c"]
            blocks.append(f"""
            <div class="card">
              <div class="card-row">
                <div>
                  <h2 class="card-title">Leadership &amp; General Secretary Oversight</h2>
                  <p>{gen_cnt} general concern(s) needing action &bull; {esc_cnt} escalated analyst report(s).</p>
                </div>
                <div class="actions-inline">
                  <a href="/council/leadership" class="btn btn-primary">Leadership desk &amp; accounts</a>
                  <a href="/council/leadership/monthly" class="btn">Monthly review</a>
                  <a href="/council/leadership/calendar" class="btn">Consolidated calendar</a>
                </div>
              </div>
            </div>
            """)

        recent_act = get_my_activity(req.conn, pid, limit=5)
        act_rows = "".join(
            f"<tr><td>{esc(a['created_at'][:16])}</td><td><a href='{esc(a['link_url'])}'>{esc(a['action_label'])}</a></td><td>{esc(a['current_state'])}</td><td>{esc(a['outcome'])}</td></tr>"
            for a in recent_act
        ) or "<tr><td colspan='4' class='muted'>No activity recorded yet.</td></tr>"

        body = f"""
        <h1>Council Workspace</h1>
        {"".join(blocks)}
        <section class="card">
          <div class="card-row">
            <h2 class="card-title">Recent My Activity</h2>
            <a href="/council/activity" class="btn btn-sm">View all activity</a>
          </div>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Date</th><th>Action &amp; Record</th><th>Current State</th><th>Outcome</th></tr></thead>
              <tbody>{act_rows}</tbody>
            </table>
          </div>
        </section>
        """
        return Response.html(render_page(title="Workspace", body_html=body, ctx=ctx, active_nav="home"))

    @router.get("/council/activity")
    def my_activity(req: Request) -> Response:
        assert req.ctx is not None
        entries = get_my_activity(req.conn, req.ctx.effective_person_id, limit=200)
        rows = "".join(
            f"<tr><td>{esc(e['created_at'][:19].replace('T', ' '))}</td>"
            f"<td>{esc(e['action_label'])}</td>"
            f"<td><a href='{esc(e['link_url'])}'>{esc(e['entity_id'])}</a></td>"
            f"<td>{esc(e['current_state'])}</td>"
            f"<td>{esc(e['outcome'])}</td></tr>"
            for e in entries
        ) or "<tr><td colspan='5' class='muted'>No activity entries yet.</td></tr>"
        body = f"""
        <div class="card">
          <h1>My Activity</h1>
          <p class="muted">Persistent record of actions, linked items, current states, and outcomes. Gmail notifications link directly to each record.</p>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Date (UTC)</th><th>Action</th><th>Linked Record</th><th>Current State</th><th>Outcome</th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </div>
        """
        return Response.html(render_page(title="My Activity", body_html=body, ctx=req.ctx, active_nav="activity"))

    @router.get("/council/leadership")
    def leadership_home(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Leadership workspace is restricted to General Secretaries, Academic Head, and Presidents.")

        q = req.query_one("q")
        role_f = req.query_one("role")
        access_f = req.query_one("access")
        accounts = search_accounts(req.conn, req.config.academic_year, query=q, role_code=role_f, access_level=access_f)

        concerns = req.conn.execute(
            """
            SELECT r.*, p.full_name AS originator_name
            FROM mentoring_requests r
            JOIN persons p ON p.person_id = r.originating_person_id
            WHERE r.concern_kind = 'other_academic'
            ORDER BY r.created_at DESC LIMIT 20
            """
        ).fetchall()
        concern_rows = "".join(
            f"<tr><td><a href='/council/mentoring/requests/{esc(c['request_id'])}'>{esc(c['request_id'])}</a></td>"
            f"<td>Grade {c['grade']} ({esc(', '.join(json.loads(c['sections_json'])))}): {esc(c['subject'])}</td>"
            f"<td>{esc(c['originator_name'])}</td><td>{badge(c['status'])}</td></tr>"
            for c in concerns
        ) or "<tr><td colspan='4' class='muted'>No general concerns logged.</td></tr>"

        escalations = req.conn.execute(
            """
            SELECT r.*, p.full_name AS analyst_name
            FROM observation_reports r
            JOIN persons p ON p.person_id = r.analyst_person_id
            WHERE r.status = 'escalated'
            ORDER BY r.escalated_at DESC
            """
        ).fetchall()
        esc_rows = "".join(
            f"<tr><td><a href='/council/analyst/reports/{esc(e['report_id'])}'>{esc(e['report_id'])}</a></td>"
            f"<td>Grade {e['grade']} {esc(e['subject'])}</td>"
            f"<td>{esc(e['analyst_name'])}</td><td>{esc(e['escalation_note'])}</td></tr>"
            for e in escalations
        ) or "<tr><td colspan='4' class='muted'>No open escalations.</td></tr>"

        acc_rows = []
        for a in accounts:
            roles_str = ", ".join(
                f"{role_label(r['role_code'])}" + (f" (G{r['grade']}{'-'+r['section'] if r['section'] else ''})" if r["grade"] else "")
                for r in a["roles"]
            ) or "No active post"
            inspect_btn = f"""
            <form method="post" action="/council/leadership/inspect" style="display:inline;">
              <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
              <input type="hidden" name="person_id" value="{esc(a['person_id'])}">
              <button type="submit" class="btn btn-sm">Inspect</button>
            </form>
            """
            toggle_label = "Deactivate" if a["is_active"] else "Activate"
            toggle_btn = f"""
            <form method="post" action="/council/leadership/accounts/toggle" style="display:inline;">
              <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
              <input type="hidden" name="person_id" value="{esc(a['person_id'])}">
              <input type="hidden" name="active" value="{0 if a['is_active'] else 1}">
              <button type="submit" class="btn btn-sm">{toggle_label}</button>
            </form>
            """
            reset_form = f"""
            <form method="post" action="/council/leadership/accounts/reset" class="actions-inline" style="margin-top:6px;">
              <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
              <input type="hidden" name="person_id" value="{esc(a['person_id'])}">
              <label for="pw-{esc(a['person_id'])}" class="sr-only">New password for {esc(a['full_name'])}</label>
              <input id="pw-{esc(a['person_id'])}" type="password" name="new_password" placeholder="New password (min 6)" style="min-height:36px;width:170px;">
              <button type="submit" class="btn btn-sm">Reset PW</button>
            </form>
            """
            acc_rows.append(
                f"<tr><td><strong>{esc(a['full_name'])}</strong><br><span class='muted'>{esc(a['sr_number'])} &bull; {esc(a['council_id'])}</span></td>"
                f"<td>{esc(roles_str)}</td>"
                f"<td>{badge('done' if a['is_active'] else 'cancelled', 'Active' if a['is_active'] else 'Deactivated')}</td>"
                f"<td><div class='actions-inline'>{inspect_btn}{toggle_btn}</div>{reset_form}</td></tr>"
            )

        role_opts = "".join(
            f'<option value="{esc(k)}" {"selected" if role_f == k else ""}>{esc(v["label"])}</option>'
            for k, v in ROLE_DEFINITIONS.items()
        )

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Leadership Desk</h1>
              <p class="muted">General concerns, escalations, consolidated calendar, monthly review, and account directory.</p>
            </div>
            <div class="actions-inline">
              <a href="/council/leadership/calendar" class="btn">Consolidated Calendar</a>
              <a href="/council/leadership/monthly" class="btn btn-primary">Monthly Review</a>
            </div>
          </div>
        </div>

        <div class="grid-2">
          <section class="card">
            <h2 class="card-title">General Academic Concerns</h2>
            <div class="table-scroll">
              <table><thead><tr><th>ID</th><th>Concern</th><th>From</th><th>Status</th></tr></thead><tbody>{concern_rows}</tbody></table>
            </div>
          </section>
          <section class="card">
            <h2 class="card-title">Escalated Analyst Reports</h2>
            <div class="table-scroll">
              <table><thead><tr><th>ID</th><th>Area</th><th>Analyst</th><th>Escalation Note</th></tr></thead><tbody>{esc_rows}</tbody></table>
            </div>
          </section>
        </div>

        <section class="card">
          <h2 class="card-title">Account Directory &amp; Authorised Inspection</h2>
          <form method="get" action="/council/leadership" class="grid-4" style="margin-bottom:16px;">
            <div>
              <label for="dir-q">Search (SR number, name, ID)</label>
              <input id="dir-q" name="q" type="text" value="{esc(q)}">
            </div>
            <div>
              <label for="dir-role">Post</label>
              <select id="dir-role" name="role"><option value="">All posts</option>{role_opts}</select>
            </div>
            <div>
              <label for="dir-access">Access level</label>
              <select id="dir-access" name="access">
                <option value="">All levels</option>
                <option value="senior" {"selected" if access_f == "senior" else ""}>Senior Leadership</option>
                <option value="secretary" {"selected" if access_f == "secretary" else ""}>Secretaries</option>
                <option value="member" {"selected" if access_f == "member" else ""}>Cell Members &amp; Reps</option>
              </select>
            </div>
            <div style="display:flex;align-items:flex-end;">
              <button type="submit" class="btn btn-primary">Filter directory</button>
            </div>
          </form>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Member &amp; SR Number</th><th>Posts ({esc(req.config.academic_year)})</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{"".join(acc_rows)}</tbody>
            </table>
          </div>
        </section>

        <section class="card">
          <h2 class="card-title">Add or Update Roster Member</h2>
          <form method="post" action="/council/leadership/accounts/upsert" class="grid-3">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            <div class="form-group"><label for="up-sr">SR Number</label><input id="up-sr" name="sr_number" type="text" required></div>
            <div class="form-group"><label for="up-cid">Council ID</label><input id="up-cid" name="council_id" type="text" required></div>
            <div class="form-group"><label for="up-name">Full Name</label><input id="up-name" name="full_name" type="text" required></div>
            <div class="form-group"><label for="up-email">Verified Gmail</label><input id="up-email" name="email" type="email" required></div>
            <div class="form-group"><label for="up-role">Post</label><select id="up-role" name="role_code">{"".join(f'<option value="{esc(k)}">{esc(v["label"])}</option>' for k, v in ROLE_DEFINITIONS.items())}</select></div>
            <div class="form-group"><label for="up-gs">Grade / Section (optional)</label><div class="actions-inline"><input name="grade" type="number" min="1" max="12" placeholder="Grade" style="width:90px;"><input name="section" type="text" placeholder="Sec" style="width:80px;"></div></div>
            <div><button type="submit" class="btn btn-primary">Save roster entry</button></div>
          </form>
        </section>
        """
        flash_msg = req.query_one("msg")
        flash_err = req.query_one("err")
        return Response.html(render_page(title="Leadership Desk", body_html=body, ctx=req.ctx, active_nav="leadership", flash_success=flash_msg, flash_error=flash_err))

    @router.post("/council/leadership/inspect")
    def leadership_inspect(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Only Leadership can inspect member workspaces.")
        target_id = req.form_one("person_id")
        resp = Response.redirect("/council")
        resp.set_cookie("eurotools_inspect", target_id, http_only=True, max_age=3600)
        return resp

    @router.post("/council/leadership/stop-inspect")
    def leadership_stop_inspect(req: Request) -> Response:
        resp = Response.redirect("/council/leadership")
        resp.set_cookie("eurotools_inspect", "", max_age=0)
        return resp

    @router.post("/council/leadership/accounts/reset")
    def leadership_reset_pw(req: Request) -> Response:
        assert req.ctx is not None
        target_id = req.form_one("person_id")
        new_pw = req.form_one("new_password")
        try:
            reset_member_password(req.conn, req.config, actor_person_id=req.ctx.person_id, target_person_id=target_id, new_password=new_pw, client_ip=req.client_ip)
            return Response.redirect("/council/leadership?msg=" + quote("Password reset completed and logged."))
        except (PermissionError, ValueError) as exc:
            return Response.redirect("/council/leadership?err=" + quote(str(exc)))

    @router.post("/council/leadership/accounts/toggle")
    def leadership_toggle_active(req: Request) -> Response:
        assert req.ctx is not None
        target_id = req.form_one("person_id")
        active = req.form_one("active") == "1"
        set_account_active(req.conn, req.config, actor_person_id=req.ctx.person_id, target_person_id=target_id, is_active=active)
        return Response.redirect("/council/leadership?msg=" + quote("Account status updated."))

    @router.post("/council/leadership/accounts/upsert")
    def leadership_upsert_account(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Only Leadership can manage roster members.")
        grade_s = req.form_one("grade").strip()
        sec_s = req.form_one("section").strip()
        upsert_roster_member(
            req.conn,
            actor_person_id=req.ctx.person_id,
            sr_number=req.form_one("sr_number"),
            council_id=req.form_one("council_id"),
            full_name=req.form_one("full_name"),
            email=req.form_one("email"),
            academic_year=req.config.academic_year,
            roles=[{"role_code": req.form_one("role_code"), "grade": int(grade_s) if grade_s.isdigit() else None, "section": sec_s or None}],
        )
        return Response.redirect("/council/leadership?msg=" + quote("Roster member saved."))
