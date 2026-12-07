"""Shared accessible HTML rendering helpers and layout shell."""

from __future__ import annotations

import html
from typing import Any

from council_portal.config import ROLE_DEFINITIONS
from council_portal.services.auth_service import UserContext


def esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def badge(status: str, label: str | None = None) -> str:
    text = label or status.replace("_", " ").title()
    return f'<span class="badge badge-{esc(status)}">{esc(text)}</span>'


def role_label(role_code: str) -> str:
    return ROLE_DEFINITIONS.get(role_code, {}).get("label", role_code)


def render_page(
    *,
    title: str,
    body_html: str,
    ctx: UserContext | None = None,
    active_nav: str = "",
    flash_error: str = "",
    flash_success: str = "",
    flash_info: str = "",
) -> str:
    header_html = ""
    inspect_banner = ""
    if ctx:
        display_person = ctx.inspected_person or {
            "full_name": ctx.full_name,
            "photo_url": ctx.photo_url,
            "roles": ctx.roles,
        }
        initials = "".join(part[0].upper() for part in display_person["full_name"].split()[:2]) or "C"
        avatar_inner = f'<img src="{esc(display_person["photo_url"])}" alt="">' if display_person.get("photo_url") else esc(initials)
        active_role_obj = next((r for r in ctx.effective_roles if r["role_code"] == ctx.active_role_code), ctx.effective_roles[0] if ctx.effective_roles else None)
        post_text = role_label(active_role_obj["role_code"]) if active_role_obj else "Backend Operator"
        cell_text = active_role_obj["cell"] if active_role_obj else "Operations"

        # Role switcher if holding multiple posts
        role_switcher = ""
        if not ctx.inspected_person and len(ctx.roles) > 1:
            opts = []
            for r in ctx.roles:
                sel = "selected" if r["role_code"] == ctx.active_role_code else ""
                opts.append(f'<option value="{esc(r["role_code"])}" {sel}>{esc(role_label(r["role_code"]))}</option>')
            role_switcher = f"""
            <form method="post" action="/council/switch-role" class="actions-inline">
              <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
              <label for="role-switch-select" class="sr-only">Switch workspace post</label>
              <select id="role-switch-select" name="role_code" onchange="this.form.submit()" style="min-height:38px;width:auto;">
                {"".join(opts)}
              </select>
              <noscript><button type="submit" class="btn btn-sm">Switch</button></noscript>
            </form>
            """

        nav_links: list[tuple[str, str, str]] = [
            ("home", "/council", "Workspace"),
            ("activity", "/council/activity", "My Activity"),
        ]
        if ctx.has_effective_role("class_rep", "grade_rep", "mentor", "student_support_sec") or ctx.is_leadership:
            nav_links.append(("mentoring", "/council/mentoring", "Mentoring"))
        if ctx.has_effective_role("curator", "resource_sec") or ctx.is_leadership:
            nav_links.append(("curriculum", "/council/curriculum", "Resources"))
        else:
            nav_links.append(("collection", "/council/curriculum/approved", "Approved Library"))
        if ctx.has_effective_role("analyst", "research_sec") or ctx.is_leadership:
            nav_links.append(("analyst", "/council/analyst", "Research"))
        if ctx.is_leadership:
            nav_links.append(("leadership", "/council/leadership", "Leadership"))
            nav_links.append(("ops", "/council/ops", "Operations"))
        elif ctx.is_backend_operator:
            nav_links.append(("ops", "/council/ops", "Operations"))

        nav_html = "".join(
            f'<a href="{esc(href)}" class="nav-link {"active" if key == active_nav else ""}">{esc(lbl)}</a>'
            for key, href, lbl in nav_links
        )

        header_html = f"""
        <header class="site-header">
          <div class="header-inner">
            <div class="profile-box">
              <div class="avatar" aria-hidden="true">{avatar_inner}</div>
              <div class="profile-meta">
                <p class="profile-name">{esc(display_person["full_name"])}</p>
                <p class="profile-role">{esc(post_text)} &bull; {esc(cell_text)}</p>
              </div>
              {role_switcher}
            </div>
            <nav class="top-nav" aria-label="Council navigation">
              {nav_html}
              <a href="/" class="nav-link">Board Resources</a>
              <form method="post" action="/council/logout" style="margin:0;">
                <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                <button type="submit" class="btn btn-sm">Sign out</button>
              </form>
            </nav>
          </div>
        </header>
        """

        if ctx.inspected_person:
            inspect_banner = f"""
            <div class="banner banner-warn">
              <div class="card-row">
                <div>
                  <strong>Viewing mode:</strong> Inspecting <strong>{esc(ctx.inspected_person["full_name"])}</strong> ({esc(ctx.inspected_person["sr_number"])}).
                  Any changes you submit are recorded on the original record under your own senior identity (<strong>{esc(ctx.full_name)}</strong>).
                </div>
                <form method="post" action="/council/leadership/stop-inspect" style="margin:0;">
                  <input type="hidden" name="csrf_token" value="{esc(ctx.csrf_token)}">
                  <button type="submit" class="btn btn-sm">Exit viewing mode</button>
                </form>
              </div>
            </div>
            """
    else:
        header_html = """
        <header class="site-header">
          <div class="header-inner">
            <div class="profile-box">
              <div class="profile-meta">
                <p class="profile-name">Eurotools &bull; Euro International School, Sikar</p>
                <p class="profile-role">Board Resources &amp; Academics Vertical Council (2026-27)</p>
              </div>
            </div>
            <nav class="top-nav" aria-label="Site navigation">
              <a href="/" class="nav-link">Home</a>
              <a href="/boards/grade-10" class="nav-link">Grade 10 Boards</a>
              <a href="/boards/grade-12" class="nav-link">Grade 12 Boards</a>
              <a href="/council" class="nav-link">Council Portal</a>
            </nav>
          </div>
        </header>
        """

    alerts = ""
    if flash_error:
        alerts += f'<div class="banner banner-danger" role="alert">{esc(flash_error)}</div>'
    if flash_success:
        alerts += f'<div class="banner banner-success" role="status">{esc(flash_success)}</div>'
    if flash_info:
        alerts += f'<div class="banner banner-info" role="status">{esc(flash_info)}</div>'

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)} — Eurotools</title>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body>
  {header_html}
  <main class="main-wrap">
    {inspect_banner}
    {alerts}
    {body_html}
  </main>
  <script src="/static/app.js" defer></script>
</body>
</html>"""
