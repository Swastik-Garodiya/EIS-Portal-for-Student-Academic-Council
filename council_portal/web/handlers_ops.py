import csv
import io
from datetime import timedelta
from urllib.parse import urlencode

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, ROLE_DEFINITIONS, TIMETABLE_SLOTS
from council_portal.domain import now_ist, validate_date_iso, week_monday
from council_portal.services.members import save_member
from council_portal.services.reporting_service import CELLS, events, review
from council_portal.web.templates import component, field, form, panels, render_page, role_label, table
from council_portal.web.router import Response


def require(req, *roles):
    if not req.ctx.is_senior and not req.ctx.has_role(*roles):
        raise PermissionError("This page is restricted to the assigned council post.")


def page(req, title, body):
    return Response.html(render_page(title=title, ctx=req.ctx, body=component("heading", {"text": title}) + body))


def week_grid(req, only=""):
    today = now_ist().date()
    monday = week_monday(validate_date_iso(req.query_one("week", today.isoformat())))
    days = [monday + timedelta(days=i) for i in range(7)]
    selected = only or req.query_one("cell")

    entries = []
    for cell, (name, _, _) in CELLS.items():
        if selected and selected != cell:
            continue
        for e in events(req, cell, days[0].isoformat(), days[-1].isoformat()):
            if e["status"] == "cancelled":
                continue
            details = [
                ("Member Name", "full_name"),
                ("SR Number", "sr_number"),
                ("Class & Section", "class_section"),
                ("Post", "post"),
                (("Deadline" if cell == "academic_resources" else "Date"), "day"),
                ("Period", "slot"),
                ("Venue", "venue"),
                ("Target Grade", "grade"),
                ("Subject", "subject"),
                ("Chapter", "chapter"),
                ("Topic", "topic"),
                ("Status", "status"),
            ]
            action = None
            if (
                cell == "student_support"
                and e["status"] == "scheduled"
                and (req.ctx.is_senior or req.ctx.has_role("student_support_sec"))
            ):
                action = "/council/mentoring/done/" + e["id"]
            entries.append(dict(cell=cell, name=name, subject=e["subject"], member=e["full_name"],
                                day=e["day"], slot=e["slot"], action=action,
                                details=[(label, e[k]) for label, k in details if e[k]]))
    return component("calendar", dict(days=[(d.isoformat(), d.strftime("%a %d %b")) for d in days],
                     slots=["Deadline", *TIMETABLE_SLOTS], entries=entries, selected=selected,
                     previous=monday-timedelta(days=7), today=today, following=monday+timedelta(days=7),
                     filters=[("", "All"), *((k, v[0]) for k, v in CELLS.items())] if req.ctx.is_senior and not only else []))


def register_ops_routes(router):
    @router.get("/calendar")
    def calendar(req):
        return page(req, "Calendar", week_grid(req))

    @router.get("/review")
    def reviews(req):
        require(req)
        parts = []
        for cell, (name, _, _) in CELLS.items():
            parts.append(
                (name, component("link", dict(href=f"/review/{cell}.csv", text="Download CSV", download=True)) + table(*review(req, cell)))
            )
        return page(req, "Review", panels(parts, parts[0][0]))

    @router.get("/review/{cell}.csv")
    def export(req):
        require(req)
        cell = req.path_params["cell"]
        if cell not in CELLS:
            raise ValueError("Unknown review.")
        heads, rows = review(req, cell)
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(heads)
        for row in rows:
            writer.writerow(
                [
                    "'" + x if isinstance(x, str) and x.startswith(("=", "+", "-", "@", "\t", "\r")) else x
                    for x in row
                ]
            )
        return Response(
            body=out.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers=[("Content-Disposition", f'attachment; filename="{cell}_review.csv"')],
        )

    @router.get("/members")
    def members(req):
        require(req)
        rows = [
            dict(r)
            for r in req.conn.execute(
                """SELECT p.person_id,p.full_name,p.email,p.sr_number,r.assignment_id,r.grade,r.section,r.role_code
                 FROM persons p JOIN role_assignments r ON r.person_id=p.person_id WHERE r.academic_year=? AND r.is_active=1 ORDER BY p.full_name""",
                (req.config.academic_year,),
            ).fetchall()
        ]

        return page(req, "Council Members", component("members", dict(
            rows=rows, query=req.query_one("q"), member=req.query_one("member"),
            roles={k: v["label"] for k,v in ROLE_DEFINITIONS.items()}, grades=ALL_GRADES, sections=DEFAULT_SECTIONS)))

    @router.post("/members")
    def write_member(req):
        require(req)
        save_member(
            req.conn,
            req.config,
            **{
                k: req.form_one(k)
                for k in (
                    "sr_no",
                    "user_id",
                    "name",
                    "grade",
                    "section",
                    "role",
                    "password",
                    "person_id",
                    "assignment_id",
                )
            },
        )
        return Response.redirect("/members")
