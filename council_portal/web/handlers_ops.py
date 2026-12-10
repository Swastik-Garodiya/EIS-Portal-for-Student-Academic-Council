import csv
import io
from datetime import timedelta
from urllib.parse import urlencode

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, ROLE_DEFINITIONS, TIMETABLE_SLOTS
from council_portal.domain import now_ist, validate_date_iso, week_monday
from council_portal.services.members import save_member
from council_portal.services.reporting_service import CELLS, events, review
from council_portal.web.templates import component, element, field, form, hidden, panels, render_page, role_label, table
from council_portal.web.router import Response


def require(req, *roles):
    if not req.ctx.is_senior and not req.ctx.has_role(*roles):
        raise PermissionError("This page is restricted to the assigned council post.")


def page(req, title, body):
    return Response.html(render_page(title=title, ctx=req.ctx, body=element("h1", title) + body))


def week_grid(req, only=""):
    today = now_ist().date()
    monday = week_monday(validate_date_iso(req.query_one("week", today.isoformat())))
    days = [monday + timedelta(days=i) for i in range(7)]
    selected = only or req.query_one("cell")

    def link(day, cell=selected):
        return "?" + urlencode({"week": day.isoformat(), "cell": cell})

    navigation = [
        ("← Previous Week", link(monday - timedelta(days=7))),
        ("Today", link(today)),
        ("Next Week →", link(monday + timedelta(days=7))),
    ]
    filters = []
    if req.ctx.is_senior and not only:
        filters = [(name, link(monday, key)) for key, name in
                   [("", "All"), *((key, value[0]) for key, value in CELLS.items())]]
    grouped = {}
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
            complete = None
            if (
                cell == "student_support"
                and e["status"] == "scheduled"
                and (req.ctx.is_senior or req.ctx.has_role("student_support_sec"))
            ):
                complete = "/council/mentoring/done/" + e["id"]
            grouped.setdefault(e["day"], {}).setdefault(e["slot"], []).append(dict(
                id=e["id"], cell=cell, title=name, subject=e["subject"], member=e["full_name"],
                details=[(label, e[key]) for label, key in details if e[key]], complete=complete,
            ))
    return component("calendar", dict(
        navigation=navigation, filters=filters, token=req.ctx.csrf_token, events=grouped,
        days=[(d.isoformat(), f"{d:%a}", f"{d:%d %b}") for d in days],
        slots=["Deadline", *TIMETABLE_SLOTS],
    ))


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
                (name, element("a", "Download CSV", href=f"/review/{cell}.csv", download=True) + table(*review(req, cell)))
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

        def member_form(row=None):
            v = row or {}
            inputs = [
                field(label, k, t, value=v.get(col, ""))
                for label, k, t, col in [
                    ("SR Number", "sr_no", "text", "sr_number"),
                    ("User ID", "user_id", "email", "email"),
                    ("Full Name", "name", "text", "full_name"),
                ]
            ]
            inputs += field(
                "Post",
                "role",
                choices=[(k, i["label"]) for k, i in ROLE_DEFINITIONS.items()],
                value=v.get("role_code"),
            )
            inputs += field("Grade", "grade", choices=ALL_GRADES, value=v.get("grade")) + field(
                "Section", "section", choices=DEFAULT_SECTIONS, value=v.get("section")
            )
            inputs += field(
                "Reset Password (optional)" if row else "Initial Password",
                "password",
                "password",
                required=not row,
            )
            if row:
                inputs += [hidden(k, v[k]) for k in ("person_id", "assignment_id")]
            return form(req, "/members", inputs, "Update Member" if row else "Add Member")

        query = req.query_one("q").strip()
        update = component("form", dict(
            method="get", fields=field("Search by SR Number, User ID, Full Name or Post", "q", value=query),
            submit="Search",
        ))
        for r in rows:
            if (
                query
                and query.lower()
                in " ".join((r["sr_number"], r["email"], r["full_name"], role_label(r["role_code"]))).lower()
            ):
                update += element("p", element("a", f"{r['full_name']} · {role_label(r['role_code'])}",
                                               href=f"?member={r['assignment_id']}"))
            if r["assignment_id"] == req.query_one("member"):
                update += member_form(r)
        groups = {
            k: []
            for k in (
                "Core Team",
                "Representative Team",
                "Student Support",
                "Academic Resources",
                "Research and Insights",
            )
        }
        for r in rows:
            name = {
                "class_rep": "Representative Team",
                "mentor": "Student Support",
                "curator": "Academic Resources",
                "analyst": "Research and Insights",
            }.get(r["role_code"], "Core Team")
            groups[name].append(
                [r[k] for k in ("sr_number", "full_name", "grade", "section", "email")]
                + [role_label(r["role_code"])]
            )
        directory = element("h3", "Academic Council") + [
            element("h3", name) + table(["SR Number", "Name", "Class", "Section", "User ID", "Post"], values)
            for name, values in groups.items()
        ]
        return page(
            req,
            "Council Members",
            panels(
                [("Add Member", member_form()), ("Update Member", update), ("Existing Members", directory)],
                "Update Member" if query or req.query_one("member") else "",
            ),
        )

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
