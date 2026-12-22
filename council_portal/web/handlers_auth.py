import logging
from council_portal.services.auth_service import authenticate_google_user, logout_session
from council_portal.services.google_oauth import (
    build_google_auth_url,
    create_oauth_state,
    exchange_google_code,
    resolve_redirect_uri,
    verify_oauth_state,
)
from council_portal.web.dashboard import dashboard
from council_portal.web.router import Response
from council_portal.web.templates import component, element, render_page

GOOGLE_LOGIN_ERRORS = {
    "not_configured": "Google sign-in is unavailable. Contact a council administrator.",
    "cancelled": "Google sign-in was cancelled.",
    "state": "Google sign-in session expired or did not match. Please try again.",
    "exchange": "Could not verify your Google sign-in right now. Please try again.",
    "unverified": "Your Google account does not have a verified email address.",
    "not_registered": "This Google account is not registered on the portal. Select your council-registered Gmail.",
    "inactive": "This council account has been deactivated. Contact a General Secretary or Academic Head.",
    "no_role": "No active council post assigned for the current academic year.",
    "rate_limited": "Too many Google login attempts. Try again in a few minutes.",
}


def register_auth_routes(router):
    @router.get("/")
    def home(req):
        return Response.redirect("/activity")

    @router.get("/login", require_auth=False)
    def login(req):
        if req.ctx:
            return Response.redirect("/activity")
        msg = []
        google_error = req.query_one("google_error")
        if google_error in GOOGLE_LOGIN_ERRORS:
            msg += element("p", GOOGLE_LOGIN_ERRORS[google_error], className="login-alert", role="alert")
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
                       component("googleLogin", dict(path="/auth/google")),
                       className="card login-card")
        return Response.html(render_page(title="Login", body=element("div", hero, card, className="login"), ctx=req.ctx))

    @router.get("/auth/google", require_auth=False)
    def google_start(req):
        if req.ctx:
            return Response.redirect("/activity")
        if not req.config.google_oauth_enabled:
            return Response.redirect("/login?google_error=not_configured")
        redirect_uri = resolve_redirect_uri(req.config, req.headers)
        state, code_verifier, cookie_val = create_oauth_state(req.config.secret_key, redirect_uri)
        auth_url = build_google_auth_url(
            req.config, redirect_uri=redirect_uri, state=state, code_verifier=code_verifier
        )
        resp = Response.redirect(auth_url)
        resp.set_cookie("google_oauth_state", cookie_val, max_age=600, secure=req.config.cookie_secure)
        return resp

    @router.get("/auth/google/callback", require_auth=False)
    def google_callback(req):
        def fail(err_code: str) -> Response:
            resp = Response.redirect(f"/login?google_error={err_code}")
            resp.set_cookie("google_oauth_state", "", max_age=0, secure=req.config.cookie_secure)
            return resp

        if req.ctx:
            resp = Response.redirect("/activity")
            resp.set_cookie("google_oauth_state", "", max_age=0, secure=req.config.cookie_secure)
            return resp
        oauth_err = req.query_one("error")
        if oauth_err:
            return fail("cancelled" if oauth_err == "access_denied" else "exchange")
        oauth_state = verify_oauth_state(
            req.config.secret_key, req.cookies.get("google_oauth_state", ""), req.query_one("state")
        )
        code = req.query_one("code")
        if not oauth_state or not code:
            return fail("state")
        if not req.config.google_oauth_enabled:
            return fail("not_configured")
        try:
            profile = exchange_google_code(
                req.config,
                code=code,
                redirect_uri=oauth_state["r"],
                code_verifier=oauth_state["v"],
            )
        except PermissionError:
            return fail("unverified")
        except Exception:
            logging.warning("Google OAuth token exchange failed", exc_info=True)
            return fail("exchange")

        info, err_code = authenticate_google_user(
            req.conn, req.config, profile.get("email", ""), req.client_ip
        )
        if not info:
            return fail(err_code)
        resp = Response.redirect("/activity")
        resp.set_cookie("google_oauth_state", "", max_age=0, secure=req.config.cookie_secure)
        resp.set_cookie("eurotools_session", info["session_id"], secure=req.config.cookie_secure)
        return resp

    @router.post("/logout")
    def logout(req):
        logout_session(req.conn, req.ctx.session_id)
        resp = Response.redirect("/login")
        resp.set_cookie("eurotools_session", "", max_age=0)
        return resp

    @router.get("/activity")
    def activity(req):
        return Response.html(render_page(title="Dashboard", body=dashboard(req), ctx=req.ctx))
