"""Mentoring requests, paper/proposals/concerns, series builder, weekly calendar, and feedback."""

from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import quote

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, DEFAULT_VENUES, TIMETABLE_SLOTS
from council_portal.domain import now_ist, week_dates, week_monday
from council_portal.services.mentoring_service import (
    ConflictError,
    add_sessions_to_series,
    can_view_attendees_for_request,
    can_view_request,
    can_view_series,
    claim_mentoring_request,
    create_grade_concern,
    create_mentor_proposal,
    create_mentoring_series,
    create_paper_request,
    create_portal_request,
    edit_meeting,
    link_request_to_series,
    list_mentor_weekly_meetings,
    mark_meeting_done,
    report_meeting_clash,
    resolve_or_refer_general_concern,
    submit_section_feedback,
    unlink_request_from_series,
)
from council_portal.web.router import Request, Response, Router
from council_portal.web.templates import badge, esc, render_page


def _slot_options(selected: str = "Assembly") -> str:
    return "".join(f'<option value="{esc(s)}" {"selected" if s == selected else ""}>{esc(s)}</option>' for s in TIMETABLE_SLOTS)


def _render_weekly_timetable(meetings: list[dict], monday: date, base_url: str) -> str:
    days = week_dates(monday)
    prev_wk = (monday - timedelta(days=7)).isoformat()
    next_wk = (monday + timedelta(days=7)).isoformat()
    this_wk = week_monday(now_ist().date()).isoformat()

    grid: dict[tuple[str, str], list[dict]] = {}
    for m in meetings:
        grid.setdefault((m["meeting_date"], m["slot"]), []).append(m)

    header_cells = "".join(f"<th>{esc(d.strftime('%a %d %b'))}</th>" for d in days)
    body_rows = []
    for slot in TIMETABLE_SLOTS:
        cells = []
        for d in days:
            cards = []
            for m in grid.get((d.isoformat(), slot), []):
                cls = "done" if m["status"] == "done" else ("clash" if m["status"] == "clash_reported" else "")
                done_mark = "&#10003; Done" if m["status"] == "done" else ("Awaiting confirmation" if m["awaiting_confirmation"] else m["status"].replace("_", " ").title())
                secs = "/".join(m["sections"])
                cards.append(
                    f"<div class='slot-card {cls}'>"
                    f"<div><strong>Session {m['session_number']}</strong> ({m['done_total']} of {m['active_total']} done)</div>"
                    f"<div>Grade {m['grade']}-{esc(secs)} &bull; {esc(m['subject'])}</div>"
                    f"<div class='muted'>{esc(m['topic'])}</div>"
                    f"<div class='muted'>{esc(m['venue'])} &bull; {esc(done_mark)}</div>"
                    f"<a href='/council/mentoring/series/{esc(m['series_id'])}' class='btn btn-sm' style='margin-top:4px;'>View session</a>"
                    f"</div>"
                )
            cells.append(f"<td class='timetable-cell'>{''.join(cards)}</td>")
        body_rows.append(f"<tr><th>{esc(slot)}</th>{''.join(cells)}</tr>")

    mobile_cards = "".join(
        f"<div class='card'><div class='card-row'><div>"
        f"<strong>{esc(m['meeting_date'])} &bull; {esc(m['slot'])}</strong> &bull; Session {m['session_number']} ({m['done_total']} of {m['active_total']} done)<br>"
        f"Grade {m['grade']}-{'/'.join(m['sections'])} {esc(m['subject'])}: {esc(m['topic'])}<br>"
        f"<span class='muted'>{esc(m['venue'])} &bull; {badge('done' if m['status'] == 'done' else m['status'])}</span>"
        f"</div><a href='/council/mentoring/series/{esc(m['series_id'])}' class='btn btn-sm'>View session</a></div></div>"
        for m in meetings
    ) or "<p class='muted'>No sessions scheduled in this week.</p>"

    return f"""
    <div class="card">
      <div class="card-row" style="margin-bottom:12px;">
        <h2 class="card-title" style="margin:0;">Weekly Timetable ({monday.isoformat()} to {days[-1].isoformat()})</h2>
        <div class="actions-inline">
          <a href="{esc(base_url)}?week={prev_wk}" class="btn btn-sm">Previous week</a>
          <a href="{esc(base_url)}?week={this_wk}" class="btn btn-sm">This week</a>
          <a href="{esc(base_url)}?week={next_wk}" class="btn btn-sm">Next week</a>
        </div>
      </div>
      <div class="timetable-desktop table-scroll">
        <table class="timetable-grid">
          <thead><tr><th>Slot</th>{header_cells}</tr></thead>
          <tbody>{"".join(body_rows)}</tbody>
        </table>
      </div>
      <div class="calendar-list-mobile">{mobile_cards}</div>
    </div>
    """


def register_mentoring_routes(router: Router) -> None:
    @router.get("/council/mentoring")
    def mentoring_hub(req: Request) -> Response:
        assert req.ctx is not None
        ctx = req.ctx
        pid = ctx.effective_person_id
        week_param = req.query_one("week")
        try:
            anchor = date.fromisoformat(week_param) if week_param else now_ist().date()
        except ValueError:
            anchor = now_ist().date()
        monday = week_monday(anchor)

        parts: list[str] = ["<h1>Mentoring &amp; Student Support</h1>"]
        today_iso = now_ist().date().isoformat()

        # 1. Representative Intake & Pending Feedback
        if ctx.has_effective_role("class_rep", "grade_rep") or ctx.is_leadership:
            scopes = ctx.section_scopes()
            def_grade = scopes[0][0] if scopes else 7
            def_sec = scopes[0][1] if scopes else "A"
            my_reqs = req.conn.execute(
                "SELECT * FROM mentoring_requests WHERE originating_person_id = ? ORDER BY created_at DESC LIMIT 20",
                (pid,),
            ).fetchall()
            req_rows = "".join(
                f"<tr><td><a href='/council/mentoring/requests/{esc(r['request_id'])}'>{esc(r['request_id'])}</a></td>"
                f"<td>Grade {r['grade']} {', '.join(json.loads(r['sections_json']))}</td>"
                f"<td>{esc(r['subject'])}: {esc(r['chapter_topic'])}</td>"
                f"<td>{badge(r['status'])}</td></tr>"
                for r in my_reqs
            ) or "<tr><td colspan='4' class='muted'>No requests submitted yet.</td></tr>"

            fbk_tasks = req.conn.execute(
                """
                SELECT f.*, s.subject, s.topic, m.meeting_date
                FROM mentoring_feedback_tasks f
                JOIN mentoring_series s ON s.series_id = f.series_id
                JOIN mentoring_meetings m ON m.meeting_id = f.meeting_id
                WHERE f.rep_person_id = ? OR (? = 1)
                ORDER BY f.status ASC, f.created_at DESC LIMIT 20
                """,
                (pid, 1 if ctx.is_leadership else 0),
            ).fetchall()
            fbk_rows = "".join(
                f"<tr><td><a href='/council/mentoring/feedback/{esc(f['task_id'])}'>{esc(f['task_id'])}</a></td>"
                f"<td>Grade {f['grade']}-{esc(f['section'])} {esc(f['subject'])} ({esc(f['meeting_date'])})</td>"
                f"<td>{badge(f['status'])}</td>"
                f"<td><a href='/council/mentoring/feedback/{esc(f['task_id'])}' class='btn btn-sm'>{'Open form' if f['status'] == 'pending' else 'View summary'}</a></td></tr>"
                for f in fbk_tasks
            ) or "<tr><td colspan='4' class='muted'>No feedback tasks yet.</td></tr>"

            grade_concern_card = ""
            if ctx.has_effective_role("grade_rep") or ctx.is_leadership:
                g_num = ctx.grade_scopes()[0] if ctx.grade_scopes() else def_grade
                sec_checks = "".join(
                    f'<label class="checkbox-item"><input type="checkbox" name="sections" value="{s}"> Section {s}</label>'
                    for s in DEFAULT_SECTIONS
                )
                grade_concern_card = f"""
                <section class="card">
                  <h2 class="card-title">Grade / Multi-Section Concern (Grade Representative)</h2>
                  <form method="post" action="/council/mentoring/requests/concern">
                    <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                    <div class="grid-2">
                      <div class="form-group"><label for="gc-grade">Grade</label><input id="gc-grade" name="grade" type="number" min="1" max="12" value="{g_num}" required></div>
                      <div class="form-group"><label for="gc-kind">Concern routing</label>
                        <select id="gc-kind" name="concern_kind">
                          <option value="mentoring">Mentoring need (routes to Student Support)</option>
                          <option value="other_academic">Other academic concern (routes to General Secretaries)</option>
                        </select>
                      </div>
                    </div>
                    <div class="form-group"><label>Affected sections</label><div class="checkbox-row">{sec_checks}</div></div>
                    <div class="grid-2">
                      <div class="form-group"><label for="gc-subj">Subject</label><input id="gc-subj" name="subject" type="text" required></div>
                      <div class="form-group"><label for="gc-need">Need-by date</label><input id="gc-need" name="need_by_date" type="date"></div>
                    </div>
                    <div class="form-group"><label for="gc-topic">Chapter / Concern summary</label><input id="gc-topic" name="chapter_topic" type="text" required></div>
                    <div class="form-group"><label for="gc-diff">Details</label><textarea id="gc-diff" name="difficulty"></textarea></div>
                    <div class="grid-2">
                      <div class="form-group"><label for="gc-names">Attendee names (if mentoring)</label><textarea id="gc-names" name="attendee_names" placeholder="Comma or line separated"></textarea></div>
                      <div class="form-group"><label for="gc-cnt">Headcount</label><input id="gc-cnt" name="headcount" type="number" min="0" value="0"></div>
                    </div>
                    <button type="submit" class="btn btn-primary">Submit grade concern</button>
                  </form>
                </section>
                """

            parts.append(f"""
            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Request Mentoring (Portal Request)</h2>
                <form method="post" action="/council/mentoring/requests/create">
                  <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                  <div class="grid-3">
                    <div class="form-group"><label for="pr-grade">Class / Grade</label><input id="pr-grade" name="grade" type="number" min="1" max="12" value="{def_grade}" required></div>
                    <div class="form-group"><label for="pr-sec">Section</label><input id="pr-sec" name="section" type="text" value="{esc(def_sec)}" required></div>
                    <div class="form-group"><label for="pr-cnt">Headcount</label><input id="pr-cnt" name="headcount" type="number" min="1" required></div>
                  </div>
                  <div class="grid-2">
                    <div class="form-group"><label for="pr-subj">Subject</label><input id="pr-subj" name="subject" type="text" required></div>
                    <div class="form-group"><label for="pr-topic">Chapter / Topic</label><input id="pr-topic" name="chapter_topic" type="text" required></div>
                  </div>
                  <div class="form-group"><label for="pr-diff">Precise difficulty</label><textarea id="pr-diff" name="difficulty" required></textarea></div>
                  <div class="form-group"><label for="pr-names">Attendee names (one per line or comma-separated)</label><textarea id="pr-names" name="attendee_names" required></textarea></div>
                  <div class="grid-2">
                    <div class="form-group"><label for="pr-need">Need-by date</label><input id="pr-need" name="need_by_date" type="date" required></div>
                    <div class="form-group"><label for="pr-pref">Preferred time / slot</label><input id="pr-pref" name="preferred_time" type="text" placeholder="e.g. Assembly"></div>
                  </div>
                  <button type="submit" class="btn btn-primary">Send request to Student Support</button>
                </form>
              </section>
              <div>
                {grade_concern_card}
                <section class="card">
                  <h2 class="card-title">Section Feedback Tasks</h2>
                  <div class="table-scroll"><table><thead><tr><th>ID</th><th>Session</th><th>Status</th><th>Action</th></tr></thead><tbody>{fbk_rows}</tbody></table></div>
                </section>
                <section class="card">
                  <h2 class="card-title">My Submitted Requests</h2>
                  <div class="table-scroll"><table><thead><tr><th>ID</th><th>Class</th><th>Topic</th><th>Status</th></tr></thead><tbody>{req_rows}</tbody></table></div>
                </section>
              </div>
            </div>
            """)

        # 2. Mentor Calendar & Proposal
        if ctx.has_effective_role("mentor"):
            mtgs = list_mentor_weekly_meetings(req.conn, mentor_person_id=pid, week_start=monday, week_end=week_dates(monday)[-1])
            parts.append(_render_weekly_timetable(mtgs, monday, "/council/mentoring"))
            parts.append(f"""
            <section class="card">
              <h2 class="card-title">Propose a Mentoring Session (Student Mentor)</h2>
              <form method="post" action="/council/mentoring/requests/proposal" class="grid-3">
                <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                <div class="form-group"><label for="mp-grade">Grade</label><input id="mp-grade" name="grade" type="number" min="1" max="12" value="7" required></div>
                <div class="form-group"><label for="mp-sec">Sections (comma-separated)</label><input id="mp-sec" name="sections" type="text" value="A" required></div>
                <div class="form-group"><label for="mp-size">Estimated group size</label><input id="mp-size" name="estimated_group_size" type="number" min="1" value="6" required></div>
                <div class="form-group"><label for="mp-subj">Subject</label><input id="mp-subj" name="subject" type="text" required></div>
                <div class="form-group"><label for="mp-topic">Topic</label><input id="mp-topic" name="topic" type="text" required></div>
                <div class="form-group"><label for="mp-dead">Requested deadline</label><input id="mp-dead" name="requested_deadline" type="date"></div>
                <div class="form-group" style="grid-column:1 / -1;"><label for="mp-rat">Notes / Rationale</label><input id="mp-rat" name="rationale" type="text"></div>
                <div><button type="submit" class="btn btn-primary">Send proposal to Student Support</button></div>
              </form>
            </section>
            """)

        # 3. Student Support Secretary Inbox, Paper Entry & Series Builder
        if ctx.has_effective_role("student_support_sec") or ctx.is_leadership:
            inbox = req.conn.execute(
                """
                SELECT r.*, op.full_name AS originator_name, cp.full_name AS claimer_name
                FROM mentoring_requests r
                JOIN persons op ON op.person_id = r.originating_person_id
                LEFT JOIN persons cp ON cp.person_id = r.claimed_by_person_id
                WHERE r.routed_cell = 'student_support'
                ORDER BY CASE r.status WHEN 'open' THEN 0 WHEN 'claimed' THEN 1 WHEN 'referred' THEN 2 ELSE 3 END, r.created_at DESC
                """
            ).fetchall()

            inbox_rows = []
            claimable_checks = []
            for r in inbox:
                missed = bool(r["need_by_date"] and r["need_by_date"] < today_iso and r["status"] in {"open", "claimed"})
                missed_tag = " <span class='badge badge-warn'>Need-by date passed — check if still useful</span>" if missed else ""
                claim_ctrl = (
                    f"<span class='muted'>Claimed by {esc(r['claimer_name'])}</span>"
                    if r["claimed_by_person_id"]
                    else f"""
                    <form method="post" action="/council/mentoring/requests/{esc(r['request_id'])}/claim" style="display:inline;">
                      <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                      <button type="submit" class="btn btn-sm">Claim</button>
                    </form>
                    """
                )
                if r["status"] in {"open", "claimed", "referred"}:
                    claimable_checks.append(
                        f'<label class="checkbox-item"><input type="checkbox" name="request_ids" value="{esc(r["request_id"])}"> '
                        f'{esc(r["request_id"])} (Grade {r["grade"]} {", ".join(json.loads(r["sections_json"]))} {esc(r["subject"])} — {esc(r["source"])})</label>'
                    )
                inbox_rows.append(
                    f"<tr><td><a href='/council/mentoring/requests/{esc(r['request_id'])}'>{esc(r['request_id'])}</a><br><span class='muted'>{esc(r['source'])}</span></td>"
                    f"<td>Grade {r['grade']} ({esc(', '.join(json.loads(r['sections_json'])))})<br>{esc(r['subject'])}: {esc(r['chapter_topic'])}{missed_tag}</td>"
                    f"<td>{esc(r['originator_name'])}<br><span class='muted'>Planned: {r['planned_headcount']}</span></td>"
                    f"<td>{badge(r['status'])}<br>{claim_ctrl}</td></tr>"
                )

            mentors = req.conn.execute(
                """
                SELECT p.person_id, p.full_name FROM persons p
                JOIN role_assignments ra ON ra.person_id = p.person_id
                WHERE ra.academic_year = ? AND ra.role_code = 'mentor' AND ra.is_active = 1 AND p.is_active = 1
                ORDER BY p.full_name
                """,
                (req.config.academic_year,),
            ).fetchall()
            mentor_opts = "".join(f'<option value="{esc(m["person_id"])}">{esc(m["full_name"])}</option>' for m in mentors)
            reps = req.conn.execute(
                """
                SELECT DISTINCT p.person_id, p.full_name, ra.grade, ra.section FROM persons p
                JOIN role_assignments ra ON ra.person_id = p.person_id
                WHERE ra.academic_year = ? AND ra.role_code IN ('class_rep', 'grade_rep') AND ra.is_active = 1 AND p.is_active = 1
                ORDER BY p.full_name
                """,
                (req.config.academic_year,),
            ).fetchall()
            rep_opts = "".join(
                f'<option value="{esc(rp["person_id"])}">{esc(rp["full_name"])} (G{rp["grade"]}-{esc(rp["section"] or "All")})</option>'
                for rp in reps
            )
            venue_list = "".join(f'<option value="{esc(v)}">' for v in DEFAULT_VENUES)

            all_series = req.conn.execute(
                """
                SELECT s.*, p.full_name AS mentor_name,
                       (SELECT COUNT(*) FROM mentoring_meetings m WHERE m.series_id = s.series_id AND m.status != 'cancelled') AS total_m,
                       (SELECT COUNT(*) FROM mentoring_meetings m WHERE m.series_id = s.series_id AND m.status = 'done') AS done_m
                FROM mentoring_series s
                JOIN persons p ON p.person_id = s.assigned_mentor_id
                ORDER BY s.created_at DESC LIMIT 25
                """
            ).fetchall()
            ser_rows = "".join(
                f"<tr><td><a href='/council/mentoring/series/{esc(s['series_id'])}'>{esc(s['series_id'])}</a></td>"
                f"<td>Grade {s['grade']} {esc(s['subject'])} — {esc(s['topic'])}</td>"
                f"<td>{esc(s['mentor_name'])}</td>"
                f"<td>{s['done_m']} of {s['total_m']} done</td>"
                f"<td>{badge(s['status'])}</td></tr>"
                for s in all_series
            ) or "<tr><td colspan='5' class='muted'>No series booked yet.</td></tr>"

            all_week_mtgs = list_mentor_weekly_meetings(req.conn, mentor_person_id=None, week_start=monday, week_end=week_dates(monday)[-1])
            parts.append(_render_weekly_timetable(all_week_mtgs, monday, "/council/mentoring"))

            parts.append(f"""
            <section class="card">
              <h2 class="card-title">Student Support Shared Request Inbox</h2>
              <div class="table-scroll">
                <table>
                  <thead><tr><th>ID &amp; Source</th><th>Class &amp; Need</th><th>Originator</th><th>State &amp; Claim</th></tr></thead>
                  <tbody>{"".join(inbox_rows) or "<tr><td colspan='4' class='muted'>Inbox empty.</td></tr>"}</tbody>
                </table>
              </div>
            </section>

            <section class="card">
              <h2 class="card-title">Series Builder (Book 2 or 3 Initial Sessions)</h2>
              <p class="muted">Validates mentor and venue conflicts on every date before committing. Confirm verbal senior scheduling approval before sending.</p>
              <form method="post" action="/council/mentoring/series/create">
                <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                <div class="form-group">
                  <label>Select request(s) to group into this series</label>
                  <div class="checkbox-row">{"".join(claimable_checks) or "<span class='muted'>No open requests available.</span>"}</div>
                </div>
                <div class="grid-2">
                  <div class="form-group">
                    <label for="sb-mentor">Assigned Mentor</label>
                    <select id="sb-mentor" name="assigned_mentor_id" required>{mentor_opts}</select>
                  </div>
                  <div class="form-group">
                    <label for="sb-approver">Verbal senior approval note</label>
                    <input id="sb-approver" name="verbal_approval_by" type="text" placeholder="e.g. Approved verbally by Academic Head">
                  </div>
                </div>
                <div id="meeting-rows-container" data-max-rows="3">
                  <div class="card meeting-row">
                    <strong class="meeting-row-title">Session 1</strong>
                    <div class="grid-3">
                      <div class="form-group"><label>Date (Mon-Sat)</label><input name="meeting_date" type="date" required></div>
                      <div class="form-group"><label>Slot</label><select name="slot">{_slot_options("Assembly")}</select></div>
                      <div class="form-group"><label>Venue</label><input name="venue" type="text" list="venue-list" required value="Assembly Hall"></div>
                    </div>
                  </div>
                  <div class="card meeting-row">
                    <strong class="meeting-row-title">Session 2</strong>
                    <div class="grid-3">
                      <div class="form-group"><label>Date (Mon-Sat)</label><input name="meeting_date" type="date" required></div>
                      <div class="form-group"><label>Slot</label><select name="slot">{_slot_options("Assembly")}</select></div>
                      <div class="form-group"><label>Venue</label><input name="venue" type="text" list="venue-list" required value="Assembly Hall"></div>
                    </div>
                  </div>
                </div>
                <datalist id="venue-list">{venue_list}</datalist>
                <div class="actions-inline" style="margin-bottom:12px;">
                  <button type="button" id="add-meeting-row-btn" class="btn btn-sm">Add 3rd initial session</button>
                </div>
                <div class="form-group">
                  <label class="checkbox-item"><input type="checkbox" name="verbal_approval_confirmed" value="1" required> Verbal senior scheduling approval obtained</label>
                </div>
                <button type="submit" class="btn btn-primary">Send series to mentor</button>
              </form>
            </section>

            <div class="grid-2">
              <section class="card">
                <h2 class="card-title">Booked Mentoring Series</h2>
                <div class="table-scroll">
                  <table><thead><tr><th>Series</th><th>Subject &amp; Topic</th><th>Mentor</th><th>Progress</th><th>Status</th></tr></thead><tbody>{ser_rows}</tbody></table>
                </div>
              </section>
              <section class="card">
                <h2 class="card-title">Record Paper Request</h2>
                <form method="post" action="/council/mentoring/requests/paper">
                  <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                  <div class="form-group"><label for="pap-orig">Originating Representative</label><select id="pap-orig" name="originating_person_id">{rep_opts}</select></div>
                  <div class="grid-3">
                    <div class="form-group"><label for="pap-g">Grade</label><input id="pap-g" name="grade" type="number" min="1" max="12" value="7" required></div>
                    <div class="form-group"><label for="pap-s">Section</label><input id="pap-s" name="section" type="text" value="A" required></div>
                    <div class="form-group"><label for="pap-c">Headcount</label><input id="pap-c" name="headcount" type="number" min="1" value="5" required></div>
                  </div>
                  <div class="grid-2">
                    <div class="form-group"><label for="pap-sub">Subject</label><input id="pap-sub" name="subject" type="text" required></div>
                    <div class="form-group"><label for="pap-top">Topic</label><input id="pap-top" name="chapter_topic" type="text" required></div>
                  </div>
                  <div class="form-group"><label for="pap-diff">Difficulty</label><input id="pap-diff" name="difficulty" type="text" required></div>
                  <div class="form-group"><label for="pap-names">Attendee names</label><textarea id="pap-names" name="attendee_names" required></textarea></div>
                  <div class="grid-2">
                    <div class="form-group"><label for="pap-need">Need-by date</label><input id="pap-need" name="need_by_date" type="date"></div>
                    <div class="form-group"><label for="pap-pref">Preferred time</label><input id="pap-pref" name="preferred_time" type="text"></div>
                  </div>
                  <button type="submit" class="btn btn-primary">Record paper request</button>
                </form>
              </section>
            </div>
            """)

        return Response.html(
            render_page(
                title="Mentoring",
                body_html="".join(parts),
                ctx=ctx,
                active_nav="mentoring",
                flash_success=req.query_one("msg"),
                flash_error=req.query_one("err"),
            )
        )

    @router.post("/council/mentoring/requests/create")
    def post_portal_request(req: Request) -> Response:
        assert req.ctx is not None
        rid = create_portal_request(
            req.conn,
            req.config,
            req.ctx,
            grade=int(req.form_one("grade")),
            section=req.form_one("section"),
            subject=req.form_one("subject"),
            chapter_topic=req.form_one("chapter_topic"),
            difficulty=req.form_one("difficulty"),
            attendee_names_raw=req.form_one("attendee_names"),
            headcount=int(req.form_one("headcount")),
            need_by_date=req.form_one("need_by_date"),
            preferred_time=req.form_one("preferred_time"),
        )
        return Response.redirect(f"/council/mentoring/requests/{rid}?msg=" + quote("Mentoring request sent to Student Support."))

    @router.post("/council/mentoring/requests/paper")
    def post_paper_request(req: Request) -> Response:
        assert req.ctx is not None
        rid = create_paper_request(
            req.conn,
            req.config,
            req.ctx,
            originating_person_id=req.form_one("originating_person_id"),
            grade=int(req.form_one("grade")),
            section=req.form_one("section"),
            subject=req.form_one("subject"),
            chapter_topic=req.form_one("chapter_topic"),
            difficulty=req.form_one("difficulty"),
            attendee_names_raw=req.form_one("attendee_names"),
            headcount=int(req.form_one("headcount")),
            need_by_date=req.form_one("need_by_date"),
            preferred_time=req.form_one("preferred_time"),
        )
        return Response.redirect(f"/council/mentoring/requests/{rid}?msg=" + quote("Paper request recorded."))

    @router.post("/council/mentoring/requests/concern")
    def post_grade_concern(req: Request) -> Response:
        assert req.ctx is not None
        rid = create_grade_concern(
            req.conn,
            req.config,
            req.ctx,
            grade=int(req.form_one("grade")),
            sections=req.form_list("sections"),
            concern_kind=req.form_one("concern_kind"),
            subject=req.form_one("subject"),
            chapter_topic=req.form_one("chapter_topic"),
            difficulty=req.form_one("difficulty"),
            attendee_names_raw=req.form_one("attendee_names"),
            headcount=int(req.form_one("headcount") or 0),
            need_by_date=req.form_one("need_by_date"),
        )
        return Response.redirect(f"/council/mentoring/requests/{rid}?msg=" + quote("Grade concern submitted."))

    @router.post("/council/mentoring/requests/proposal")
    def post_mentor_proposal(req: Request) -> Response:
        assert req.ctx is not None
        secs = [s.strip() for s in req.form_one("sections").split(",") if s.strip()]
        rid = create_mentor_proposal(
            req.conn,
            req.config,
            req.ctx,
            grade=int(req.form_one("grade")),
            sections=secs,
            subject=req.form_one("subject"),
            topic=req.form_one("topic"),
            estimated_group_size=int(req.form_one("estimated_group_size")),
            requested_deadline=req.form_one("requested_deadline"),
            rationale=req.form_one("rationale"),
        )
        return Response.redirect(f"/council/mentoring/requests/{rid}?msg=" + quote("Mentor proposal submitted."))

    @router.get("/council/mentoring/requests/{request_id}")
    def view_request(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["request_id"]
        row = req.conn.execute(
            """
            SELECT r.*, op.full_name AS originator_name, cp.full_name AS claimer_name, pp.full_name AS proposer_name
            FROM mentoring_requests r
            JOIN persons op ON op.person_id = r.originating_person_id
            LEFT JOIN persons cp ON cp.person_id = r.claimed_by_person_id
            LEFT JOIN persons pp ON pp.person_id = r.proposer_person_id
            WHERE r.request_id = ?
            """,
            (rid,),
        ).fetchone()
        if not row:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Request not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        row_d = dict(row)
        if not can_view_request(req.ctx, row_d):
            raise PermissionError("You do not have access to this section's mentoring request.")

        show_attendees = can_view_attendees_for_request(req.ctx, row_d)
        attendees = json.loads(row_d["attendee_names_json"] or "[]")
        attendee_html = (
            f"<p><strong>Planned attendees ({row_d['planned_headcount']}):</strong> {esc(', '.join(attendees))}</p>"
            if show_attendees
            else "<p class='muted'>Planned attendee list restricted to originating representative, Student Support, and Leadership.</p>"
        )

        linked_series = req.conn.execute(
            "SELECT series_id FROM mentoring_series_requests WHERE request_id = ?",
            (rid,),
        ).fetchone()
        series_link_html = (
            f"<p><strong>Linked series:</strong> <a href='/council/mentoring/series/{esc(linked_series['series_id'])}'>{esc(linked_series['series_id'])}</a></p>"
            if linked_series
            else ""
        )

        gs_controls = ""
        if req.ctx.is_leadership and row_d["concern_kind"] == "other_academic":
            gs_controls = f"""
            <section class="card">
              <h2 class="card-title">General Secretary Action</h2>
              <form method="post" action="/council/mentoring/requests/{esc(rid)}/concern-action">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <div class="grid-2">
                  <div class="form-group"><label for="ca-act">Decision</label>
                    <select id="ca-act" name="action">
                      <option value="resolve">Reply &amp; Resolve directly</option>
                      <option value="refer">Refer original concern to a cell</option>
                    </select>
                  </div>
                  <div class="form-group"><label for="ca-cell">Target cell (if referring)</label>
                    <select id="ca-cell" name="refer_to_cell">
                      <option value="student_support">Student Support</option>
                      <option value="academic_resource">Academic Resource</option>
                      <option value="research_insights">Research and Insights</option>
                    </select>
                  </div>
                </div>
                <div class="form-group"><label for="ca-note">Response / Referral note</label><textarea id="ca-note" name="note" required></textarea></div>
                <button type="submit" class="btn btn-primary">Record decision</button>
              </form>
            </section>
            """

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Request {esc(rid)}</h1>
              <p class="muted">Source: {esc(row_d['source'])} &bull; Routed to: {esc(row_d['routed_cell'])} &bull; {badge(row_d['status'])}</p>
            </div>
            <a href="/council/mentoring" class="btn">Back to Mentoring</a>
          </div>
          <p><strong>Class / Sections:</strong> Grade {row_d['grade']} ({esc(', '.join(json.loads(row_d['sections_json'])))})</p>
          <p><strong>Subject &amp; Topic:</strong> {esc(row_d['subject'])} — {esc(row_d['chapter_topic'])}</p>
          <p><strong>Difficulty / Notes:</strong> {esc(row_d['difficulty'])}</p>
          <p><strong>Originator:</strong> {esc(row_d['originator_name'])} {f"(Proposer: {esc(row_d['proposer_name'])})" if row_d['proposer_name'] else ""}</p>
          <p><strong>Need-by date:</strong> {esc(row_d['need_by_date'] or 'Not specified')} &bull; <strong>Preferred time:</strong> {esc(row_d['preferred_time'] or 'Not specified')}</p>
          <p><strong>Claimed by:</strong> {esc(row_d['claimer_name'] or 'Unclaimed')}</p>
          {attendee_html}
          {series_link_html}
          {f"<p><strong>Resolution / Referral Note:</strong> {esc(row_d['resolution_note'])}</p>" if row_d['resolution_note'] else ""}
        </div>
        {gs_controls}
        """
        return Response.html(render_page(title=f"Request {rid}", body_html=body, ctx=req.ctx, active_nav="mentoring", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/mentoring/requests/{request_id}/claim")
    def post_claim_request(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["request_id"]
        try:
            claim_mentoring_request(req.conn, req.config, req.ctx, rid)
            return Response.redirect("/council/mentoring?msg=" + quote(f"Claimed {rid}."))
        except ConflictError as exc:
            return Response.redirect("/council/mentoring?err=" + quote(str(exc)))

    @router.post("/council/mentoring/requests/{request_id}/concern-action")
    def post_concern_action(req: Request) -> Response:
        assert req.ctx is not None
        rid = req.path_params["request_id"]
        resolve_or_refer_general_concern(
            req.conn,
            req.config,
            req.ctx,
            request_id=rid,
            action=req.form_one("action"),
            note=req.form_one("note"),
            refer_to_cell=req.form_one("refer_to_cell"),
        )
        return Response.redirect(f"/council/mentoring/requests/{rid}?msg=" + quote("Concern decision recorded."))

    @router.post("/council/mentoring/series/create")
    def post_create_series(req: Request) -> Response:
        assert req.ctx is not None
        dates = req.form_list("meeting_date")
        slots = req.form_list("slot")
        venues = req.form_list("venue")
        meetings = [
            {"meeting_date": d, "slot": s, "venue": v}
            for d, s, v in zip(dates, slots, venues)
            if d.strip()
        ]
        try:
            sid = create_mentoring_series(
                req.conn,
                req.config,
                req.ctx,
                request_ids=req.form_list("request_ids"),
                assigned_mentor_id=req.form_one("assigned_mentor_id"),
                meetings=meetings,
                verbal_approval_confirmed=req.form_one("verbal_approval_confirmed") == "1",
                verbal_approval_by=req.form_one("verbal_approval_by"),
            )
            return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote(f"Series {sid} scheduled and sent to mentor."))
        except (ConflictError, ValueError) as exc:
            return Response.redirect("/council/mentoring?err=" + quote(str(exc)))

    @router.get("/council/mentoring/series/{series_id}")
    def view_series(req: Request) -> Response:
        assert req.ctx is not None
        sid = req.path_params["series_id"]
        ser = req.conn.execute(
            """
            SELECT s.*, mp.full_name AS mentor_name, pp.full_name AS proposer_name
            FROM mentoring_series s
            JOIN persons mp ON mp.person_id = s.assigned_mentor_id
            LEFT JOIN persons pp ON pp.person_id = s.proposer_person_id
            WHERE s.series_id = ?
            """,
            (sid,),
        ).fetchone()
        if not ser:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Series not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        ser_d = dict(ser)
        if not can_view_series(req.conn, req.ctx, ser_d):
            raise PermissionError("You do not have access to this mentoring series.")

        linked_reqs = req.conn.execute(
            """
            SELECT r.*, op.full_name AS originator_name
            FROM mentoring_series_requests sr
            JOIN mentoring_requests r ON r.request_id = sr.request_id
            JOIN persons op ON op.person_id = r.originating_person_id
            WHERE sr.series_id = ?
            """,
            (sid,),
        ).fetchall()
        meetings = req.conn.execute(
            """
            SELECT m.*, p.full_name AS mentor_name
            FROM mentoring_meetings m
            JOIN persons p ON p.person_id = m.assigned_mentor_id
            WHERE m.series_id = ?
            ORDER BY m.session_number ASC
            """,
            (sid,),
        ).fetchall()
        fbk_list = req.conn.execute(
            "SELECT * FROM mentoring_feedback_tasks WHERE series_id = ? ORDER BY created_at ASC",
            (sid,),
        ).fetchall()
        changes = req.conn.execute(
            """
            SELECT c.*, p.full_name AS actor_name
            FROM mentoring_meeting_changes c
            JOIN persons p ON p.person_id = c.changed_by_person_id
            JOIN mentoring_meetings m ON m.meeting_id = c.meeting_id
            WHERE m.series_id = ?
            ORDER BY c.change_id DESC
            """,
            (sid,),
        ).fetchall()

        is_ss_or_lead = req.ctx.has_effective_role("student_support_sec") or req.ctx.is_leadership
        can_see_att = is_ss_or_lead or ser_d["assigned_mentor_id"] == req.ctx.effective_person_id or any(
            can_view_attendees_for_request(req.ctx, dict(lr)) for lr in linked_reqs
        )
        attendees = json.loads(ser_d["attendee_names_json"] or "[]")
        att_html = (
            f"<p><strong>Planned attendees ({ser_d['planned_headcount']}):</strong> {esc(', '.join(attendees))}</p>"
            if can_see_att
            else ""
        )

        mentors = req.conn.execute(
            """
            SELECT p.person_id, p.full_name FROM persons p
            JOIN role_assignments ra ON ra.person_id = p.person_id
            WHERE ra.academic_year = ? AND ra.role_code = 'mentor' AND ra.is_active = 1 AND p.is_active = 1
            ORDER BY p.full_name
            """,
            (req.config.academic_year,),
        ).fetchall()

        done_cnt = sum(1 for m in meetings if m["status"] == "done")
        active_cnt = sum(1 for m in meetings if m["status"] != "cancelled")

        mtg_rows = []
        for m in meetings:
            actions = ""
            if m["status"] in {"scheduled", "clash_reported"}:
                if m["assigned_mentor_id"] == req.ctx.effective_person_id or req.ctx.is_leadership:
                    actions += f"""
                    <form method="post" action="/council/mentoring/meetings/{esc(m['meeting_id'])}/clash" class="actions-inline" style="margin-bottom:6px;">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <input name="reason" type="text" placeholder="Clash reason" style="min-height:36px;width:150px;" required>
                      <button type="submit" class="btn btn-sm">Report clash</button>
                    </form>
                    """
                if is_ss_or_lead:
                    m_opts = "".join(
                        f'<option value="{esc(mt["person_id"])}" {"selected" if mt["person_id"] == m["assigned_mentor_id"] else ""}>{esc(mt["full_name"])}</option>'
                        for mt in mentors
                    )
                    actions += f"""
                    <div class="actions-inline" style="margin-bottom:6px;">
                      <form method="post" action="/council/mentoring/meetings/{esc(m['meeting_id'])}/done" style="display:inline;">
                        <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                        <button type="submit" class="btn btn-sm btn-primary">Mark Done</button>
                      </form>
                      <form method="post" action="/council/mentoring/meetings/{esc(m['meeting_id'])}/cancel" style="display:inline;">
                        <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                        <input type="hidden" name="reason" value="Cancelled by Student Support">
                        <button type="submit" class="btn btn-sm btn-danger">Cancel</button>
                      </form>
                    </div>
                    <form method="post" action="/council/mentoring/meetings/{esc(m['meeting_id'])}/edit" class="actions-inline">
                      <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                      <input name="new_date" type="date" value="{esc(m['meeting_date'])}" style="min-height:36px;width:140px;">
                      <select name="new_slot" style="min-height:36px;width:120px;">{_slot_options(m['slot'])}</select>
                      <input name="new_venue" type="text" value="{esc(m['venue'])}" style="min-height:36px;width:130px;">
                      <select name="new_mentor_id" style="min-height:36px;width:140px;">{m_opts}</select>
                      <button type="submit" class="btn btn-sm">Move / Reassign</button>
                    </form>
                    """
            mtg_rows.append(
                f"<tr><td>Session {m['session_number']}<br><span class='muted'>{esc(m['meeting_id'])}</span></td>"
                f"<td>{esc(m['meeting_date'])}<br>{esc(m['slot'])} ({esc(m['time_label'])})</td>"
                f"<td>{esc(m['venue'])}<br><span class='muted'>Mentor: {esc(m['mentor_name'])}</span></td>"
                "<td>" + badge(m["status"]) + (f"<br><span class='muted'>{esc(m['clash_reason'])}</span>" if m["clash_reason"] else "") + "</td>"
                f"<td>{actions}</td></tr>"
            )

        extend_form = ""
        if is_ss_or_lead and ser_d["status"] != "cancelled":
            extend_form = f"""
            <section class="card">
              <h2 class="card-title">Add Session (Extend Series)</h2>
              <form method="post" action="/council/mentoring/series/{esc(sid)}/add-session">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <div id="meeting-rows-container" data-max-rows="6">
                  <div class="card meeting-row">
                    <strong class="meeting-row-title">Additional Session</strong>
                    <div class="grid-3">
                      <div class="form-group"><label>Date (Mon-Sat)</label><input name="meeting_date" type="date" required></div>
                      <div class="form-group"><label>Slot</label><select name="slot">{_slot_options("Assembly")}</select></div>
                      <div class="form-group"><label>Venue</label><input name="venue" type="text" value="Assembly Hall" required></div>
                    </div>
                  </div>
                </div>
                <div class="actions-inline">
                  <button type="button" id="add-meeting-row-btn" class="btn btn-sm">Add another session row</button>
                  <button type="submit" class="btn btn-primary">Add session(s) to series</button>
                </div>
              </form>
            </section>
            """

        req_list_html = "".join(
            f"<li><a href='/council/mentoring/requests/{esc(lr['request_id'])}'>{esc(lr['request_id'])}</a> "
            f"({esc(lr['source'])} &bull; {esc(lr['originator_name'])})</li>"
            for lr in linked_reqs
        )

        fbk_html = "".join(
            f"<tr><td><a href='/council/mentoring/feedback/{esc(fb['task_id'])}'>{esc(fb['task_id'])}</a></td>"
            f"<td>Grade {fb['grade']}-{esc(fb['section'])}</td><td>{badge(fb['status'])}</td>"
            + ("<td>" + f"Attended: {fb['actual_attended_count']}, Answered: {fb['actual_answered_count']}" if fb["status"] == "submitted" else "<td>Pending")
            + "</td></tr>"
            for fb in fbk_list
        ) or "<tr><td colspan='4' class='muted'>No feedback tasks generated yet.</td></tr>"

        chg_html = "".join(
            f"<tr><td>{esc(ch['changed_at'][:16])}</td><td>{esc(ch['change_type'])}</td><td>{esc(ch['actor_name'])}</td><td>{esc(ch['reason'])}</td></tr>"
            for ch in changes
        ) or "<tr><td colspan='4' class='muted'>No changes recorded.</td></tr>"

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Mentoring Series {esc(sid)}</h1>
              <p>Grade {ser_d['grade']} ({esc(', '.join(json.loads(ser_d['sections_json'])))}) &bull; {esc(ser_d['subject'])}: {esc(ser_d['topic'])}</p>
              <p class="muted">Assigned mentor: <strong>{esc(ser_d['mentor_name'])}</strong>{f" &bull; Original proposer: <strong>{esc(ser_d['proposer_name'])}</strong>" if ser_d['proposer_name'] else ""} &bull; Progress: <strong>{done_cnt} of {active_cnt} done</strong> &bull; {badge(ser_d['status'])}</p>
            </div>
            <a href="/council/mentoring" class="btn">Back to Mentoring</a>
          </div>
          {att_html}
          <p><strong>Linked original request(s):</strong></p>
          <ul>{req_list_html}</ul>
        </div>

        <section class="card">
          <h2 class="card-title">Complete Series Meetings</h2>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Session</th><th>Date &amp; Slot</th><th>Venue &amp; Mentor</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{"".join(mtg_rows)}</tbody>
            </table>
          </div>
        </section>

        {extend_form}

        <div class="grid-2">
          <section class="card">
            <h2 class="card-title">Section Feedback Summaries</h2>
            <div class="table-scroll"><table><thead><tr><th>Task</th><th>Section</th><th>Status</th><th>Attendance Summary</th></tr></thead><tbody>{fbk_html}</tbody></table></div>
          </section>
          <section class="card">
            <h2 class="card-title">Meeting Change History</h2>
            <div class="table-scroll"><table><thead><tr><th>Time</th><th>Change</th><th>Actor</th><th>Reason</th></tr></thead><tbody>{chg_html}</tbody></table></div>
          </section>
        </div>
        """
        return Response.html(render_page(title=f"Series {sid}", body_html=body, ctx=req.ctx, active_nav="mentoring", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/mentoring/series/{series_id}/add-session")
    def post_add_session(req: Request) -> Response:
        assert req.ctx is not None
        sid = req.path_params["series_id"]
        new_mtgs = [
            {"meeting_date": d, "slot": s, "venue": v}
            for d, s, v in zip(req.form_list("meeting_date"), req.form_list("slot"), req.form_list("venue"))
            if d.strip()
        ]
        try:
            add_sessions_to_series(req.conn, req.config, req.ctx, series_id=sid, new_meetings=new_mtgs)
            return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote("Added session(s) to series."))
        except (ConflictError, ValueError) as exc:
            return Response.redirect(f"/council/mentoring/series/{sid}?err=" + quote(str(exc)))

    @router.post("/council/mentoring/meetings/{meeting_id}/clash")
    def post_report_clash(req: Request) -> Response:
        assert req.ctx is not None
        mid = req.path_params["meeting_id"]
        row = req.conn.execute("SELECT series_id FROM mentoring_meetings WHERE meeting_id = ?", (mid,)).fetchone()
        report_meeting_clash(req.conn, req.config, req.ctx, meeting_id=mid, reason=req.form_one("reason"))
        sid = row["series_id"] if row else ""
        return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote("Clash reported to Student Support."))

    @router.post("/council/mentoring/meetings/{meeting_id}/done")
    def post_mark_done(req: Request) -> Response:
        assert req.ctx is not None
        mid = req.path_params["meeting_id"]
        row = req.conn.execute("SELECT series_id FROM mentoring_meetings WHERE meeting_id = ?", (mid,)).fetchone()
        mark_meeting_done(req.conn, req.config, req.ctx, mid)
        sid = row["series_id"] if row else ""
        return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote("Meeting marked Done and section feedback task(s) created."))

    @router.post("/council/mentoring/meetings/{meeting_id}/cancel")
    def post_cancel_meeting(req: Request) -> Response:
        assert req.ctx is not None
        mid = req.path_params["meeting_id"]
        row = req.conn.execute("SELECT series_id FROM mentoring_meetings WHERE meeting_id = ?", (mid,)).fetchone()
        edit_meeting(req.conn, req.config, req.ctx, meeting_id=mid, cancel=True, reason=req.form_one("reason"))
        sid = row["series_id"] if row else ""
        return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote("Meeting cancelled and history retained."))

    @router.post("/council/mentoring/meetings/{meeting_id}/edit")
    def post_edit_meeting(req: Request) -> Response:
        assert req.ctx is not None
        mid = req.path_params["meeting_id"]
        row = req.conn.execute("SELECT series_id FROM mentoring_meetings WHERE meeting_id = ?", (mid,)).fetchone()
        sid = row["series_id"] if row else ""
        try:
            edit_meeting(
                req.conn,
                req.config,
                req.ctx,
                meeting_id=mid,
                new_date=req.form_one("new_date"),
                new_slot=req.form_one("new_slot"),
                new_venue=req.form_one("new_venue"),
                new_mentor_id=req.form_one("new_mentor_id"),
            )
            return Response.redirect(f"/council/mentoring/series/{sid}?msg=" + quote("Meeting updated."))
        except (ConflictError, ValueError) as exc:
            return Response.redirect(f"/council/mentoring/series/{sid}?err=" + quote(str(exc)))

    @router.get("/council/mentoring/feedback/{task_id}")
    def get_feedback_form(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["task_id"]
        task = req.conn.execute(
            """
            SELECT f.*, s.subject, s.topic, m.meeting_date, m.slot
            FROM mentoring_feedback_tasks f
            JOIN mentoring_series s ON s.series_id = f.series_id
            JOIN mentoring_meetings m ON m.meeting_id = f.meeting_id
            WHERE f.task_id = ?
            """,
            (tid,),
        ).fetchone()
        if not task:
            return Response.html(render_page(title="Not Found", body_html="<div class='card'><h1>Feedback task not found</h1></div>", ctx=req.ctx), status="404 Not Found")
        authorised = (
            req.ctx.is_leadership
            or req.ctx.has_effective_role("student_support_sec")
            or task["rep_person_id"] == req.ctx.effective_person_id
            or (int(task["grade"]), task["section"]) in req.ctx.section_scopes()
            or int(task["grade"]) in req.ctx.grade_scopes()
        )
        if not authorised:
            raise PermissionError("Not authorised for this section's feedback task.")

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Section Feedback — Grade {task['grade']}-{esc(task['section'])} {esc(task['subject'])}</h1>
              <p class="muted">{esc(task['topic'])} &bull; {esc(task['meeting_date'])} ({esc(task['slot'])}) &bull; {badge(task['status'])}</p>
            </div>
            <a href="/council/mentoring/series/{esc(task['series_id'])}" class="btn">View series</a>
          </div>
          <form method="post" action="/council/mentoring/feedback/{esc(tid)}">
            <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
            <div class="grid-2">
              <div class="form-group"><label for="att">How many actually attended?</label><input id="att" name="actual_attended_count" type="number" min="0" required value="{task['actual_attended_count'] or 0}"></div>
              <div class="form-group"><label for="ans">How many answered?</label><input id="ans" name="actual_answered_count" type="number" min="0" required value="{task['actual_answered_count'] or 0}"></div>
            </div>
            <fieldset class="card">
              <legend><strong>1. Can you now do a similar question alone, with a little help, or with someone showing you?</strong></legend>
              <div class="grid-3">
                <div class="form-group"><label for="q1a">Alone (count)</label><input id="q1a" name="q1_alone_count" type="number" min="0" required value="{task['q1_alone_count'] or 0}"></div>
                <div class="form-group"><label for="q1b">With a little help (count)</label><input id="q1b" name="q1_little_help_count" type="number" min="0" required value="{task['q1_little_help_count'] or 0}"></div>
                <div class="form-group"><label for="q1c">With someone showing (count)</label><input id="q1c" name="q1_showing_count" type="number" min="0" required value="{task['q1_showing_count'] or 0}"></div>
              </div>
            </fieldset>
            <div class="form-group">
              <label for="q2">2. Which explanation or example was easiest to follow? Did any part make the topic more confusing?</label>
              <textarea id="q2" name="q2_explanation_notes" required>{esc(task['q2_explanation_notes'])}</textarea>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label for="q3o">3. Did the mentor's answer clear up a question, partly help, or leave it unclear?</label>
                <select id="q3o" name="q3_qa_outcome">
                  <option value="cleared_up" {"selected" if task['q3_qa_outcome'] == 'cleared_up' else ""}>Cleared up question</option>
                  <option value="partly_helped" {"selected" if task['q3_qa_outcome'] == 'partly_helped' else ""}>Partly helped</option>
                  <option value="left_unclear" {"selected" if task['q3_qa_outcome'] == 'left_unclear' else ""}>Left unclear</option>
                  <option value="no_questions" {"selected" if task['q3_qa_outcome'] == 'no_questions' else ""}>Nobody asked a question</option>
                </select>
              </div>
              <div class="form-group"><label for="q3n">3b. Question/answer details</label><input id="q3n" name="q3_notes" type="text" value="{esc(task['q3_notes'])}"></div>
            </div>
            <div class="form-group">
              <label for="q4">4. What did you spend most of the session doing? Which activities helped you practise, and what took time away?</label>
              <textarea id="q4" name="q4_activity_notes" required>{esc(task['q4_activity_notes'])}</textarea>
            </div>
            <div class="form-group">
              <label for="q5">5. What should we keep or change? Which part would you like help with again?</label>
              <textarea id="q5" name="q5_keep_change_notes" required>{esc(task['q5_keep_change_notes'])}</textarea>
            </div>
            <button type="submit" class="btn btn-primary">Submit section feedback</button>
          </form>
        </div>
        """
        return Response.html(render_page(title=f"Feedback {tid}", body_html=body, ctx=req.ctx, active_nav="mentoring", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/mentoring/feedback/{task_id}")
    def post_feedback_form(req: Request) -> Response:
        assert req.ctx is not None
        tid = req.path_params["task_id"]
        submit_section_feedback(
            req.conn,
            req.config,
            req.ctx,
            task_id=tid,
            actual_attended_count=int(req.form_one("actual_attended_count")),
            actual_answered_count=int(req.form_one("actual_answered_count")),
            q1_alone_count=int(req.form_one("q1_alone_count")),
            q1_little_help_count=int(req.form_one("q1_little_help_count")),
            q1_showing_count=int(req.form_one("q1_showing_count")),
            q2_explanation_notes=req.form_one("q2_explanation_notes"),
            q3_qa_outcome=req.form_one("q3_qa_outcome"),
            q3_notes=req.form_one("q3_notes"),
            q4_activity_notes=req.form_one("q4_activity_notes"),
            q5_keep_change_notes=req.form_one("q5_keep_change_notes"),
        )
        return Response.redirect(f"/council/mentoring/feedback/{tid}?msg=" + quote("Section feedback saved and attached to session."))
