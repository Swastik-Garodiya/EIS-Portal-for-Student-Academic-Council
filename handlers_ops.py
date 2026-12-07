"""Leadership consolidated calendar, monthly review with drill-downs, and mail/audit operations."""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

from council_portal.db import transaction
from council_portal.domain import now_ist
from council_portal.services.auth_service import get_audit_logs
from council_portal.services.mail_service import (
    is_mail_paused,
    list_mail_events,
    process_pending_mail,
    reconcile_ambiguous_mail,
    retry_failed_mail,
    set_mail_paused,
)
from council_portal.services.reporting_service import (
    get_calendar_range,
    get_consolidated_calendar_events,
    get_drilldown_records,
    get_monthly_review_summary,
)
from council_portal.web.router import Request, Response, Router
from council_portal.web.templates import badge, esc, render_page


def register_ops_routes(router: Router) -> None:
    @router.get("/council/leadership/calendar")
    def consolidated_calendar(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Consolidated calendar is restricted to Leadership.")
        view_mode = req.query_one("view", "week")
        if view_mode not in {"day", "week", "month"}:
            view_mode = "week"
        date_str = req.query_one("date")
        try:
            anchor = date.fromisoformat(date_str) if date_str else now_ist().date()
        except ValueError:
            anchor = now_ist().date()
        start_d, end_d = get_calendar_range(view_mode, anchor)
        events = get_consolidated_calendar_events(req.conn, start_date=start_d, end_date=end_d)

        rows = "".join(
            f"<tr><td>{esc(e['date'])}<br><span class='muted'>{esc(e['slot'])} ({esc(e['time_label'])})</span></td>"
            f"<td>{badge('info' if e['kind'] == 'mentoring' else 'released', e['kind'].title())}</td>"
            f"<td>Grade {e['grade']}-{esc(e['section'])} {esc(e['subject'])}<br><a href='{esc(e['link'])}'>{esc(e['title'])}</a></td>"
            f"<td>{esc(e['owner_name'])}<br><span class='muted'>{esc(e['venue'])}</span></td>"
            f"<td>{badge(e['status'])}</td></tr>"
            for e in events
        ) or "<tr><td colspan='5' class='muted'>No appointments in this range.</td></tr>"

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Consolidated Calendar ({esc(view_mode.title())} View)</h1>
              <p class="muted">{start_d.isoformat()} to {end_d.isoformat()} &bull; Shows concurrent mentoring sessions and classroom observations.</p>
            </div>
            <div class="actions-inline">
              <a href="/council/leadership/calendar?view=day&date={anchor.isoformat()}" class="btn btn-sm {'btn-primary' if view_mode == 'day' else ''}">Day</a>
              <a href="/council/leadership/calendar?view=week&date={anchor.isoformat()}" class="btn btn-sm {'btn-primary' if view_mode == 'week' else ''}">Week</a>
              <a href="/council/leadership/calendar?view=month&date={anchor.isoformat()}" class="btn btn-sm {'btn-primary' if view_mode == 'month' else ''}">Month</a>
              <a href="/council/leadership" class="btn btn-sm">Back to Leadership</a>
            </div>
          </div>
          <form method="get" action="/council/leadership/calendar" class="actions-inline" style="margin:12px 0;">
            <input type="hidden" name="view" value="{esc(view_mode)}">
            <label for="cal-date" class="sr-only">Jump to date</label>
            <input id="cal-date" name="date" type="date" value="{anchor.isoformat()}" style="width:180px;">
            <button type="submit" class="btn btn-sm">Go to date</button>
          </form>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Date &amp; Slot</th><th>Stream</th><th>Appointment</th><th>Owner &amp; Venue</th><th>Status</th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </div>
        """
        return Response.html(render_page(title="Consolidated Calendar", body_html=body, ctx=req.ctx, active_nav="leadership"))

    @router.get("/council/leadership/monthly")
    def monthly_review(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Monthly leadership review is restricted to Leadership.")
        m = get_monthly_review_summary(req.conn, req.config.academic_year)
        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Monthly Leadership Review ({esc(req.config.academic_year)})</h1>
              <p class="muted">Live activity totals — requests, series, and completed meetings are counted separately. Select any card to open its supporting records.</p>
            </div>
            <a href="/council/leadership" class="btn">Back to Leadership</a>
          </div>
        </div>

        <h2>Mentoring &amp; General Concerns</h2>
        <div class="grid-4" style="margin-bottom:20px;">
          <a href="/council/leadership/drilldown/mentoring_requests" class="metric-card">
            <div class="muted">Mentoring Requests</div><div class="metric-value">{m['mentoring_requests']}</div><div class="muted">Open supporting requests</div>
          </a>
          <a href="/council/leadership/drilldown/mentoring_series" class="metric-card">
            <div class="muted">Mentoring Series</div><div class="metric-value">{m['mentoring_series']}</div><div class="muted">Open series records</div>
          </a>
          <a href="/council/leadership/drilldown/completed_meetings" class="metric-card">
            <div class="muted">Completed Meetings</div><div class="metric-value">{m['completed_meetings']}</div><div class="muted">{m['scheduled_meetings']} still scheduled</div>
          </a>
          <a href="/council/leadership/drilldown/feedback" class="metric-card">
            <div class="muted">Section Feedback &amp; Attendance</div><div class="metric-value">{m['feedback_submitted']} / {m['feedback_total']}</div><div class="muted">{m['actual_attendance_total']} attended &bull; {m['actual_answered_total']} answered</div>
          </a>
        </div>

        <h2>Academic Resource Cell</h2>
        <div class="grid-3" style="margin-bottom:20px;">
          <a href="/council/leadership/drilldown/accepted_chapters" class="metric-card">
            <div class="muted">Accepted Chapters</div><div class="metric-value">{m['chapters_accepted']} / {m['chapters_total']}</div><div class="muted">{m['chapters_awaiting_review']} awaiting review &bull; {m['chapters_returned']} returned</div>
          </a>
          <a href="/council/leadership/drilldown/revisions" class="metric-card">
            <div class="muted">Revisions Requested</div><div class="metric-value">{m['resource_revisions_requested']}</div><div class="muted">Open revision decisions</div>
          </a>
          <a href="/council/leadership/drilldown/general_concerns" class="metric-card">
            <div class="muted">General Academic Concerns</div><div class="metric-value">{m['general_concerns']}</div><div class="muted">Open general concerns</div>
          </a>
        </div>

        <h2>Research and Insights</h2>
        <div class="grid-3">
          <a href="/council/leadership/drilldown/observations" class="metric-card">
            <div class="muted">Observation Cycles</div><div class="metric-value">{m['observations_total']}</div><div class="muted">{m['observations_notes_done']} notes completed</div>
          </a>
          <a href="/council/leadership/drilldown/reports" class="metric-card">
            <div class="muted">Multi-Visit Reports &amp; Actions</div><div class="metric-value">{m['reports_total']}</div><div class="muted">{m['reports_escalated']} escalated &bull; {m['suggestions_tried']} tried</div>
          </a>
          <div class="metric-card">
            <div class="muted">December Induction</div><div class="metric-value">{m['induction_submitted']} / {m['induction_released']}</div><div class="muted">{m['induction_assigned']} total assigned</div>
          </div>
        </div>
        """
        return Response.html(render_page(title="Monthly Review", body_html=body, ctx=req.ctx, active_nav="leadership"))

    @router.get("/council/leadership/drilldown/{category}")
    def monthly_drilldown(req: Request) -> Response:
        assert req.ctx is not None
        if not req.ctx.is_leadership:
            raise PermissionError("Restricted to Leadership.")
        cat = req.path_params["category"]
        heading, items = get_drilldown_records(req.conn, cat, req.config.academic_year)
        rows = "".join(
            f"<tr><td><a href='{esc(it['link'])}'>{esc(it['id'])}</a></td>"
            f"<td>{esc(it['title'])}</td><td>{esc(it['meta'])}</td><td>{badge(it['status'])}</td></tr>"
            for it in items
        ) or "<tr><td colspan='4' class='muted'>No records found.</td></tr>"
        body = f"""
        <div class="card">
          <div class="card-row">
            <h1>{esc(heading)} ({len(items)})</h1>
            <a href="/council/leadership/monthly" class="btn">Back to Monthly Review</a>
          </div>
          <div class="table-scroll">
            <table><thead><tr><th>Record</th><th>Title</th><th>Details</th><th>Status</th></tr></thead><tbody>{rows}</tbody></table>
          </div>
        </div>
        """
        return Response.html(render_page(title=heading, body_html=body, ctx=req.ctx, active_nav="leadership"))

    @router.get("/council/ops")
    def ops_dashboard(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Operations queue is restricted to Leadership and Backend Operators.")

        paused = is_mail_paused(req.conn)
        events = list_mail_events(req.conn, limit=100)
        audits = get_audit_logs(req.conn, limit=30)

        mail_rows = []
        for e in events:
            acts = ""
            if e["status"] == "failed":
                acts = f"""
                <form method="post" action="/council/ops/mail/{esc(e['mail_id'])}/retry" style="display:inline;">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <button type="submit" class="btn btn-sm">Retry</button>
                </form>
                """
            elif e["status"] == "ambiguous":
                acts = f"""
                <form method="post" action="/council/ops/mail/{esc(e['mail_id'])}/reconcile" class="actions-inline">
                  <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                  <button type="submit" name="resolution" value="mark_sent" class="btn btn-sm">Confirm sent</button>
                  <button type="submit" name="resolution" value="requeue" class="btn btn-sm">Requeue safely</button>
                </form>
                """
            mail_rows.append(
                f"<tr><td>{esc(e['created_at'][:19])}</td>"
                f"<td>{esc(e['recipient_name'] or '')}<br><span class='muted'>{esc(e['recipient_email'])}</span></td>"
                f"<td><strong>{esc(e['subject'])}</strong><br><span class='muted'>Key: {esc(e['event_key'])}</span></td>"
                f"<td>{badge(e['status'])} (tries: {e['attempts']})<br><span class='muted'>{esc(e['last_error'] or e['provider_ref'])}</span></td>"
                f"<td>{acts}</td></tr>"
            )

        audit_rows = "".join(
            f"<tr><td>{esc(a['created_at'][:19])}</td><td>{esc(a['actor_name'] or 'System')}</td>"
            f"<td>{esc(a['action'])}</td><td>{esc(a['entity_type'])}:{esc(a['entity_id'])}</td><td>{esc(a['summary'])}</td></tr>"
            for a in audits
        )

        body = f"""
        <div class="card">
          <div class="card-row">
            <div>
              <h1>Gmail Delivery &amp; Operations Queue</h1>
              <p class="muted">Transport: <code>{esc(req.config.mail_transport)}</code> &bull; Sender: <code>{esc(req.config.school_sender)}</code> &bull; Outgoing mail: {badge('cancelled' if paused else 'done', 'PAUSED' if paused else 'ACTIVE')}</p>
            </div>
            <div class="actions-inline">
              <form method="post" action="/council/ops/mail/process" style="display:inline;">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <button type="submit" class="btn btn-primary">Run delivery worker now</button>
              </form>
              <form method="post" action="/council/ops/mail/pause" style="display:inline;">
                <input type="hidden" name="csrf_token" value="{esc(req.ctx.csrf_token)}">
                <input type="hidden" name="paused" value="{0 if paused else 1}">
                <button type="submit" class="btn {'btn-primary' if paused else 'btn-danger'}">{'Resume outgoing mail' if paused else 'Pause outgoing mail'}</button>
              </form>
            </div>
          </div>
        </div>

        <section class="card">
          <h2 class="card-title">Mail Events (Outbox &amp; Failures)</h2>
          <div class="table-scroll">
            <table>
              <thead><tr><th>Created</th><th>Recipient</th><th>Subject &amp; Event Key</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{"".join(mail_rows) or "<tr><td colspan='5' class='muted'>No mail events queued yet.</td></tr>"}</tbody>
            </table>
          </div>
        </section>

        <section class="card">
          <h2 class="card-title">Recent Audit Log</h2>
          <div class="table-scroll">
            <table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Summary</th></tr></thead><tbody>{audit_rows}</tbody></table>
          </div>
        </section>
        """
        return Response.html(render_page(title="Operations", body_html=body, ctx=req.ctx, active_nav="ops", flash_success=req.query_one("msg"), flash_error=req.query_one("err")))

    @router.post("/council/ops/mail/process")
    def post_process_mail(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Restricted to Leadership and Backend Operators.")
        with transaction(req.conn):
            stats = process_pending_mail(req.conn, req.config)
        return Response.redirect("/council/ops?msg=" + quote(f"Worker finished: sent={stats['sent']}, failed={stats['failed']}, ambiguous={stats['ambiguous']}"))

    @router.post("/council/ops/mail/pause")
    def post_pause_mail(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Restricted to Leadership and Backend Operators.")
        paused = req.form_one("paused") == "1"
        with transaction(req.conn):
            set_mail_paused(req.conn, paused, req.ctx.person_id)
        return Response.redirect("/council/ops?msg=" + quote("Outgoing mail paused." if paused else "Outgoing mail resumed."))

    @router.post("/council/ops/mail/{mail_id}/retry")
    def post_retry_mail(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Restricted.")
        with transaction(req.conn):
            retry_failed_mail(req.conn, req.path_params["mail_id"])
            process_pending_mail(req.conn, req.config)
        return Response.redirect("/council/ops?msg=" + quote("Retried failed mail item."))

    @router.post("/council/ops/mail/{mail_id}/reconcile")
    def post_reconcile_mail(req: Request) -> Response:
        assert req.ctx is not None
        if not (req.ctx.is_leadership or req.ctx.is_backend_operator):
            raise PermissionError("Restricted.")
        with transaction(req.conn):
            reconcile_ambiguous_mail(req.conn, req.path_params["mail_id"], req.form_one("resolution"))
        return Response.redirect("/council/ops?msg=" + quote("Ambiguous delivery reconciled."))
