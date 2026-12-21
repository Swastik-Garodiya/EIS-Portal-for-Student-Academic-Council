import logging
import secrets
from datetime import datetime, timedelta, timezone

from council_portal.db import transaction, utc_now_iso
from council_portal.security import check_rate_limit, hash_password, verify_password
from council_portal.services.auth_service import authenticate_user, logout_session
from council_portal.services.mail_service import _send_via_smtp
from council_portal.web.dashboard import dashboard
from council_portal.web.router import Response
from council_portal.web.templates import component, element, field, form, render_page


def register_auth_routes(router):
    @router.get("/")
    def home(req):
        return Response.redirect("/activity")

    def screen(req, title, fields, submit, message=(), extra=()):
        body = element("section", element("h1", title), message,
                       form(req, req.path, fields, submit), extra, className="card")
        return Response.html(render_page(title=title, body=body, ctx=req.ctx))

    @router.get("/login", require_auth=False)
    def login(req):
        if req.ctx:
            return Response.redirect("/activity")
        msg = element("p", "Log in with your User ID and password.", className="muted")
        if req.query_one("reset"):
            msg += element("p", "Password updated. Log in with your new password.", role="status")
        stickers = [("Mentors", "coral"), ("Curators", "teal"), ("Analysts", "grape"), ("Class Reps", "sun"), ("Grade Reps", "sky")]
        hero = element(
            "div",
            element("p", "EIS · 2026-27", className="login-kicker"),
            element("h1", "Student", element("br"), "Academic", element("br"), element("span", "Council")),
            element("p", "Learn it. Share it. Level up together.", className="login-tagline"),
            element("div", *[element("span", name, className="sticker tint-" + colour) for name, colour in stickers],
                    className="stickers"),
            className="login-hero",
        )
        card = element("section", element("h2", "Hey, welcome back!"), msg,
                       form(req, req.path, field("User ID", "user_id", "email") + field("Password", "password", "password"),
                            "Let's go"),
                       element("a", "Forgot your password?", href="/forgot-password"), className="card login-card")
        return Response.html(render_page(title="Login", body=element("div", hero, card, className="login"), ctx=req.ctx))

    @router.post("/login", require_auth=False)
    def sign_in(req):
        info, error = authenticate_user(
            req.conn, req.config, req.form_one("user_id"), req.form_one("password"), req.client_ip
        )
        if not info:
            raise ValueError(error)
        resp = Response.redirect("/change-password" if info["must_change_password"] else "/activity")
        resp.set_cookie("eurotools_session", info["session_id"], secure=req.config.cookie_secure)
        return resp

    @router.post("/logout")
    def logout(req):
        logout_session(req.conn, req.ctx.session_id)
        resp = Response.redirect("/login")
        resp.set_cookie("eurotools_session", "", max_age=0)
        return resp

    def password_screen(req, title, error=""):
        body = element(
            "section",
            element("h1", title),
            component("passwordForm", dict(
                path=req.path,
                token=req.ctx.csrf_token if req.ctx else None,
                submit=title,
                error=error,
            )),
            className="card",
        )
        return Response.html(
            render_page(title=title, body=body, ctx=req.ctx),
            status="400 Bad Request" if error else "200 OK",
        )

    def update(req, pid, keep=""):
        password = req.form_one("password")
        if password != req.form_one("confirm"):
            raise ValueError("Passwords must match.")
        old = req.conn.execute("SELECT password_hash FROM persons WHERE person_id=?", (pid,)).fetchone()
        if verify_password(password, old["password_hash"]):
            raise ValueError("Choose a new password.")
        req.conn.execute(
            "UPDATE persons SET password_hash=?,must_change_password=FALSE,updated_at=? WHERE person_id=?",
            (hash_password(password), utc_now_iso(), pid),
        )
        req.conn.execute("DELETE FROM sessions WHERE person_id=? AND session_id<>?", (pid, keep))
        req.conn.execute(
            "UPDATE password_reset_otps SET used_at=? WHERE user_id=? AND used_at IS NULL",
            (utc_now_iso(), pid),
        )

    @router.get("/change-password")
    def change(req):
        return password_screen(req, "Change Password")

    @router.post("/change-password")
    def save(req):
        try:
            with transaction(req.conn):
                update(req, req.ctx.person_id, req.ctx.session_id)
        except ValueError as exc:
            return password_screen(req, "Change Password", str(exc))
        return Response.redirect("/activity")

    @router.get("/forgot-password", require_auth=False)
    def forgot(req):
        return screen(req, "Forgot Password", field("User ID", "user_id", "email"), "Send OTP")

    @router.post("/forgot-password", require_auth=False)
    def issue(req):
        email = req.form_one("user_id").strip().lower()
        token = secrets.token_urlsafe(32)
        with transaction(req.conn):
            if req.conn.dialect == "postgres":
                req.conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("otp-send:" + email,))
            allowed, _ = check_rate_limit(req.conn, "otp-send:" + req.client_ip, 8, 600)
            matches = req.conn.execute(
                "SELECT person_id FROM persons WHERE lower(email)=? AND is_active=1", (email,)
            ).fetchall()
            if len(matches) == 1 and allowed:
                pid = matches[0]["person_id"]
                otp = f"{secrets.randbelow(1000000):06d}"
                expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
                req.conn.execute(
                    "UPDATE password_reset_otps SET used_at=? WHERE user_id=? AND used_at IS NULL",
                    (utc_now_iso(), pid),
                )
                req.conn.execute(
                    "INSERT INTO password_reset_otps(id,user_id,otp_hash,expires_at,created_at) VALUES (?,?,?,?,?)",
                    (token, pid, hash_password(otp), expires, utc_now_iso()),
                )
                try:
                    _send_via_smtp(
                        req.config,
                        dict(
                            recipient_email=email,
                            mail_id=token,
                            subject="Council password reset",
                            body_text=f"Your verification code is {otp}. It expires in ten minutes.",
                        ),
                    )
                except (ValueError, OSError):
                    logging.warning("Password reset email could not be delivered.")
        resp = Response.redirect("/verify-otp")
        resp.set_cookie("reset_request", token, secure=req.config.cookie_secure, max_age=600)
        return resp

    @router.get("/verify-otp", require_auth=False)
    def code(req):
        return screen(req, "Verify OTP", field("6-digit OTP", "otp"), "Verify OTP")

    @router.post("/verify-otp", require_auth=False)
    def verify(req):
        token = req.cookies.get("reset_request", "")
        grant = secrets.token_urlsafe(32)
        with transaction(req.conn):
            if req.conn.dialect == "postgres":
                req.conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("otp-verify:" + token,))
            allowed, _ = check_rate_limit(req.conn, "otp-verify:" + token, 5, 600)
            row = req.conn.execute(
                "SELECT * FROM password_reset_otps WHERE id=? AND expires_at>? AND used_at IS NULL",
                (token, utc_now_iso()),
            ).fetchone()
            valid = allowed and row and verify_password(req.form_one("otp"), row["otp_hash"])
            if valid:
                valid = req.conn.execute(
                    "UPDATE password_reset_otps SET id=?,otp_hash='' WHERE id=? AND used_at IS NULL",
                    (grant, token),
                ).rowcount
        if not valid:
            raise ValueError("Invalid or expired OTP.")
        resp = Response.redirect("/reset-password")
        resp.set_cookie("reset_grant", grant, secure=req.config.cookie_secure, max_age=600)
        return resp

    @router.get("/reset-password", require_auth=False)
    def reset(req):
        return password_screen(req, "Reset Password")

    @router.post("/reset-password", require_auth=False)
    def finish(req):
        token = req.cookies.get("reset_grant", "")
        with transaction(req.conn):
            used = req.conn.execute(
                "UPDATE password_reset_otps SET used_at=? WHERE id=? AND otp_hash='' AND used_at IS NULL AND expires_at>?",
                (utc_now_iso(), token, utc_now_iso()),
            )
            if not used.rowcount:
                raise ValueError("Request a new OTP.")
            pid = req.conn.execute("SELECT user_id FROM password_reset_otps WHERE id=?", (token,)).fetchone()[
                "user_id"
            ]
            update(req, pid)
        return Response.redirect("/login?reset=1")

    @router.get("/activity")
    def activity(req):
        return Response.html(render_page(title="Dashboard", body=dashboard(req), ctx=req.ctx))
