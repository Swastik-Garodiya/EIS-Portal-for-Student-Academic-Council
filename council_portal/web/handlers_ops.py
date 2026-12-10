import csv
import io
from datetime import timedelta
from urllib.parse import urlencode

from council_portal.config import ALL_GRADES, DEFAULT_SECTIONS, ROLE_DEFINITIONS, TIMETABLE_SLOTS
from council_portal.db import utc_now_iso
from council_portal.domain import now_ist, validate_date_iso, week_monday
from council_portal.services.members import deactivate_member, save_member
from council_portal.services.reporting_service import CELLS, events, mentoring_status, review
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
            if e["status"] == "cancelled" and cell != "student_support":
                continue
            status = mentoring_status(e["status"]) if cell == "student_support" else None
            can_manage = status == "Pending" and (req.ctx.is_senior or req.ctx.has_role("student_support_sec"))
            category = {
                "student_support": "Support Cell",
                "academic_resources": "Content Curator",
                "research_and_insights": "Academic Analyst",
            }[cell] if not selected else None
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
            grouped.setdefault(e["day"], {}).setdefault(e["slot"], []).append(dict(
                id=e["id"], cell=cell, title=name, category=category, status=status, version=e.get("version"),
                subject=e["subject"], member=e["full_name"],
                details=[(label, status if key == "status" and status else e[key])
                         for label, key in details if e[key]],
                complete="/council/mentoring/done/" + e["id"] if can_manage else None,
                edit="/council/mentoring/sessions/" + e["id"] + "/edit" if can_manage else None,
                cancel="/council/mentoring/sessions/" + e["id"] + "/cancel" if can_manage else None,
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
                """SELECT p.person_id,p.full_name,p.email,p.sr_number,r.assignment_id,r.grade,r.section,r.role_code,
                 EXISTS (SELECT 1 FROM sessions s WHERE s.person_id=p.person_id AND s.expires_at>=?) AS signed_in
                 FROM persons p JOIN role_assignments r ON r.person_id=p.person_id
                 WHERE r.academic_year=? AND r.is_active=1 AND p.is_active=1 ORDER BY p.full_name,r.assignment_id""",
                (utc_now_iso(), req.config.academic_year),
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

        mode = req.query_one("panel")
        chosen = next((r for r in rows if r["assignment_id"] == req.query_one("member")), None)
        directory_rows = [
            dict(id=r["assignment_id"], name=r["full_name"], sr=r["sr_number"], email=r["email"],
                 role=role_label(r["role_code"]), grade=r["grade"], section=r["section"],
                 active=bool(r["signed_in"]), person=r["person_id"])
            for r in rows
        ]
        update = component("memberSearch", dict(members=directory_rows, mode="update",
                                                query=req.query_one("q")))
        delete = component("memberSearch", dict(members=directory_rows, mode="delete", query=""))
        if chosen:
            if mode == "delete":
                member = next(r for r in directory_rows if r["id"] == chosen["assignment_id"])
                delete += component("memberDelete", dict(
                    member=member, canDelete=member["person"] != req.ctx.person_id,
                    token=req.ctx.csrf_token,
                    roles=[r["role"] for r in directory_rows if r["person"] == member["person"]],
                ))
            else:
                update += member_form(chosen)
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
                + [role_label(r["role_code"]), component("memberStatus", dict(active=bool(r["signed_in"])))]
            )
        directory = element("h3", "Academic Council") + [
            element("h3", name) + table(["SR Number", "Name", "Class", "Section", "User ID", "Post", "Status"], values)
            for name, values in groups.items()
        ]
        selected = {"delete": "Delete Member", "update": "Update Member"}.get(mode, "")
        if not selected and (req.query_one("q") or chosen):
            selected = "Update Member"
        notice = element("p", "Member removed from the council portal.", role="status") if req.query_one("deleted") else []
        return page(req, "Council Members", notice + panels([
            ("Add Member", member_form()), ("Update Member", update),
            ("Existing Members", directory), ("Delete Member", delete),
        ], selected))

    @router.post("/members/{id}/delete")
    def remove_member(req):
        require(req)
        deactivate_member(req.conn, req.config, req.ctx, req.path_params["id"])
        return Response.redirect("/members?panel=delete&deleted=1")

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
