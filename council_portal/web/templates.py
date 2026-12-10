import json
from html import escape
from council_portal.config import ROLE_DEFINITIONS

CELLS = {
    "/council/mentoring": ("Student Support", {"mentor", "class_rep", "grade_rep", "student_support_sec"}),
    "/council/curriculum": ("Academic Resources", {"curator", "resource_sec"}),
    "/council/analyst": ("Research and Insights", {"analyst", "research_sec"}),
}


def esc(value):
    return escape(str(value if value is not None else ""), quote=True)


def role_label(code):
    return ROLE_DEFINITIONS.get(code, {}).get("label", code)


def badge(status, label=None):
    return f'<span class="badge">{esc(label or status)}</span>'


def render_page(
    *, title, body_html, ctx=None, active_nav="", flash_error="", flash_success="", flash_info=""
):
    links = []
    user = None
    if ctx and not ctx.must_change_password:
        links = [("/activity", "My Activity")]
        links.extend((path, name) for path, (name, roles) in CELLS.items()
                     if ctx.is_senior or ctx.role_codes & roles)
        if ctx.is_senior:
            links.extend([("/members", "Council Members"), ("/review", "Review")])
        links.append(("/calendar", "Calendar"))
        user = dict(name=ctx.full_name, role=role_label(ctx.active_role_code),
                    admin=ctx.is_senior, csrf=ctx.csrf_token)
    model = dict(title=title, links=links, user=user, csrf=ctx.csrf_token if ctx else None, body=body_html,
                 messages=[m for m in (flash_error, flash_info, flash_success) if m])
    payload = json.dumps(model).replace("<", "\\u003c")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)} &middot; EIS</title><link rel="stylesheet" href="/static/portal.css">'
            f'</head><body><div id="portal"></div><noscript>Enable JavaScript to use the portal.</noscript>'
            f'<script type="application/json" id="page-data">{payload}</script>'
            f'<script defer src="/static/portal.js"></script></body></html>')


def csrf(ctx):
    return f'<input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">' if ctx else ""


def field(label, name, kind="text", choices=None, value="", required=True):
    options = None if choices is None else [
        choice if isinstance(choice, tuple) else (choice, choice) for choice in choices
    ]
    return component("field", dict(label=label, name=name, kind=kind, choices=options,
                                   value=value, required=required))


def component(name, props):
    return f'<portal-view data-view="{name}" data-props="{esc(json.dumps(props, default=str))}"></portal-view>'


def form(req, path, fields, submit):
    return component("form", dict(path=path, fields=fields, submit=submit,
                                  token=req.ctx.csrf_token if req.ctx else None))


def panels(items, selected=""):
    return component("panels", dict(items=items, selected=selected))


def table(headers, rows):
    return component("table", dict(headers=headers, rows=[list(row) for row in rows]))
