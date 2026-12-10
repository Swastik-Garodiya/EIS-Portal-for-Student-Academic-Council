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
    logo = '<img class="school-logo" src="/static/school-logo.png" alt="Euro International School">'
    header = ""
    if ctx and not ctx.must_change_password:
        links = [("/activity", "My Activity")]
        links.extend(
            (path, name) for path, (name, roles) in CELLS.items() if ctx.is_senior or ctx.role_codes & roles
        )
        if ctx.is_senior:
            links.extend([("/members", "Council Members"), ("/review", "Review")])
        links.append(("/calendar", "Calendar"))
        nav = "".join(
            f'<a href="{path}" class="{("current" if name == title else "")}">{name}</a>'
            for path, name in links
        )
        admin = '<span class="badge">Admin Console</span>' if ctx.is_senior else ""
        header = f'<header>{logo}<nav>{nav}</nav><aside>{admin}<strong>{esc(ctx.full_name)}</strong>{esc(role_label(ctx.active_role_code))}<form action="/logout" method="post">{csrf(ctx)}<button>Sign Out</button></form></aside></header>'
    else:
        body_html = logo + body_html
    messages = "".join(
        f'<p role="status">{esc(m)}</p>' for m in (flash_error, flash_info, flash_success) if m
    )
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · EIS</title><link rel="stylesheet" href="/static/portal.css"><script defer src="/static/portal.js"></script></head><body>{header}<main class="{("public" if not header else "")}">{messages}{body_html}</main></body></html>'


def csrf(ctx):
    return f'<input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">' if ctx else ""


def field(label, name, kind="text", choices=None, value="", required=True):
    attrs = f'name="{esc(name)}" ' + ("required" if required else "")
    if choices is None:
        control = f'<input {attrs} type="{kind}" value="{esc(value)}">'
    else:
        opts = []
        for choice in choices:
            key, text = choice if isinstance(choice, tuple) else (choice, choice)
            selected = "selected" if str(key) == str(value) else ""
            opts.append(f'<option value="{esc(key)}" {selected}>{esc(text)}</option>')
        control = f"<select {attrs}>{''.join(opts)}</select>"
    return f"<label>{esc(label)}{control}</label>"


def form(req, path, fields, submit):
    return f'<form action="{esc(path)}" method="post" enctype="multipart/form-data">{csrf(req.ctx)}{fields}<button>{esc(submit)}</button></form>'


def panels(items, selected=""):
    return (
        '<div class="actions">'
        + "".join(
            f'<button type="button" data-panel="panel{i}" aria-expanded="{str(name == selected).lower()}">{esc(name)}</button>'
            for i, (name, _) in enumerate(items)
        )
        + "</div>"
        + "".join(
            f'<section class="card" id="panel{i}" {("" if name == selected else "hidden")}><h2>{esc(name)}</h2>{body}</section>'
            for i, (name, body) in enumerate(items)
        )
    )


def table(headers, rows):
    return (
        '<div class="scroll"><table><thead><tr>'
        + "".join(f"<th>{esc(x)}</th>" for x in headers)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in row) + "</tr>" for row in rows)
        + "</tbody></table></div>"
    )
