import json
from functools import cache
from hashlib import sha256
from html import escape
from council_portal.config import ROLE_DEFINITIONS, SECRETARY_ROLES, STATIC_DIR

CELLS = {
    "/council/mentoring": ("Student Support", {"mentor", "class_rep", "grade_rep", "student_support_sec"}),
    "/council/curriculum": ("Academic Resources", {"curator", "resource_sec"}),
    "/council/analyst": ("Research and Insights", {"analyst", "research_sec"}),
}


def esc(value):
    return escape(str(value if value is not None else ""), quote=True)


def role_label(code):
    return ROLE_DEFINITIONS.get(code, {}).get("label", code)


@cache
def static_url(filename):
    version = sha256((STATIC_DIR / filename).read_bytes()).hexdigest()[:12]
    return f"/static/{filename}?v={version}"


def render_page(
    *, title, body, ctx=None, active_nav="", flash_error="", flash_success="", flash_info=""
):
    links = []
    user = None
    if ctx and not ctx.must_change_password:
        if ctx.locked:
            links = [("/activity", "Dashboard"), ("/council/initial-tasks", "My Initial Task")]
            if ctx.has_role("mentor"):
                links.append(("/council/tutor-test", "Tutor Test"))
        else:
            links = [("/activity", "Dashboard"), ("/council/tutor-test", "Tutor Test")]
            links.extend((path, name) for path, (name, roles) in CELLS.items()
                         if ctx.is_senior or ctx.role_codes & roles)
            if ctx.is_senior:
                links.extend([("/members", "Council Members"), ("/review", "Review")])
            if ctx.is_senior or ctx.role_codes & SECRETARY_ROLES:
                links.append(("/access", "Logins & Access"))
            links.append(("/calendar", "Calendar"))
        user = dict(name=ctx.full_name, role=role_label(ctx.active_role_code),
                    admin=ctx.is_senior, csrf=ctx.csrf_token)
    model = dict(title=title, links=links, user=user, csrf=ctx.csrf_token if ctx else None, body=body,
                 messages=[m for m in (flash_error, flash_info, flash_success) if m])
    payload = json.dumps(model, default=str).replace("<", "\\u003c")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)} &middot; EIS</title><link rel="stylesheet" href="{static_url("portal.css")}">'
            f'<link rel="icon" type="image/png" href="/static/school-logo.png">'
            f'</head><body><div id="portal"></div><noscript>Enable JavaScript to use the portal.</noscript>'
            f'<script type="application/json" id="page-data">{payload}</script>'
            f'<script defer src="{static_url("portal-react.js")}"></script></body></html>')


def element(tag, *children, **props):
    return component("element", dict(tag=tag, props=props, children=children))


def hidden(name, value):
    return element("input", type="hidden", name=name, defaultValue=value)


def field(label, name, kind="text", choices=None, value="", required=True):
    options = None if choices is None else [
        choice if isinstance(choice, tuple) else (choice, choice) for choice in choices
    ]
    return component("field", dict(label=label, name=name, kind=kind, choices=options,
                                   value=value, required=required))


def component(name, props):
    return [dict(view=name, props=props)]


def form(req, path, fields, submit, **props):
    return component("form", dict(path=path, fields=fields, submit=submit,
                                  token=req.ctx.csrf_token if req.ctx else None, **props))


def assignment(req, path, role, grades, submit, **props):
    return component("assignment", dict(path=path, role=role, grades=grades, submit=submit,
                                        token=req.ctx.csrf_token, **props))


def panels(items, selected=""):
    return component("panels", dict(items=items, selected=selected))


def table(headers, rows):
    return component("table", dict(headers=headers, rows=[list(row) for row in rows]))
