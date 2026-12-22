"""Tests for Google OAuth login flow, first-login password gate, and UI."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx

from council_portal.config import STATIC_DIR
from council_portal.db import get_connection, set_setting
from council_portal.services.auth_service import reset_member_password
from council_portal.services.google_oauth import exchange_google_code
from council_portal.services.members import deactivate_member, save_member
from tests.test_helpers import WSGIClient, make_test_env


def _fake_jwt(claims: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').rstrip(b"=").decode("ascii")
    body = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).rstrip(b"=").decode("ascii")
    return f"{header}.{body}.sig"


class GoogleOAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg, self.app, self.guard = make_test_env()
        self.conn = get_connection(self.cfg)

    def tearDown(self) -> None:
        self.conn.close()
        self.guard.cleanup()

    def _enable_google(self) -> None:
        self.cfg.google_client_id = "test-client-id.apps.googleusercontent.com"
        self.cfg.google_client_secret = "test-client-secret"

    def _create_member(self, email: str = "mentor1@gmail.com", role: str = "mentor") -> str:
        return save_member(
            self.conn,
            self.cfg,
            role=role,
            grade=9,
            section="A",
            sr_no="SR-" + email.split("@")[0],
            name="Mentor One",
            user_id=email,
            password="Initial123",
        )

    def test_login_page_and_bundle_render_google_button_with_or_divider(self) -> None:
        client = WSGIClient(self.app)
        code, _, html_text = client.get("/login")
        self.assertEqual(code, 200)
        match = re.search(r'<script type="application/json" id="page-data">(.*?)</script>', html_text, re.S)
        self.assertIsNotNone(match)
        page_json = match.group(1)
        self.assertIn('"view": "googleLogin"', page_json)
        self.assertIn('"/auth/google"', page_json)
        self.assertIn('"label": "Google"', page_json)

        bundle = (STATIC_DIR / "portal-react.js").read_text(encoding="utf-8")
        self.assertIn("login-divider", bundle)
        self.assertIn("google-btn", bundle)
        css = (STATIC_DIR / "portal.css").read_text(encoding="utf-8")
        self.assertIn(".login-divider", css)
        self.assertIn(".google-btn", css)

    def test_unconfigured_google_button_shows_friendly_login_message(self) -> None:
        client = WSGIClient(self.app)
        code, hdrs, _ = client.get("/auth/google")
        self.assertEqual(code, 303)
        self.assertEqual(hdrs["location"], "/login?google_error=not_configured")
        code, _, html_text = client.get(hdrs["location"])
        self.assertEqual(code, 200)
        self.assertIn("not configured yet", html_text)

    def test_google_start_redirects_to_accounts_google_com_with_pkce_and_state(self) -> None:
        self._enable_google()
        client = WSGIClient(self.app)
        code, hdrs, _ = client.get("/auth/google")
        self.assertEqual(code, 303)
        parsed = urlparse(hdrs["location"])
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "accounts.google.com")
        self.assertEqual(parsed.path, "/o/oauth2/v2/auth")
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["client_id"], [self.cfg.google_client_id])
        self.assertEqual(qs["redirect_uri"], ["http://127.0.0.1:8000/auth/google/callback"])
        self.assertEqual(qs["response_type"], ["code"])
        self.assertEqual(qs["scope"], ["openid email profile"])
        self.assertEqual(qs["code_challenge_method"], ["S256"])
        self.assertEqual(qs["prompt"], ["select_account"])
        self.assertTrue(qs["state"][0])
        self.assertIn("google_oauth_state", client.cookies)

    def test_first_time_user_must_change_password_before_google_login_works(self) -> None:
        self._enable_google()
        email = "mentor1@gmail.com"
        self._create_member(email=email)

        client = WSGIClient(self.app)
        _, hdrs, _ = client.get("/auth/google")
        state = parse_qs(urlparse(hdrs["location"]).query)["state"][0]

        with patch(
            "council_portal.web.handlers_auth.exchange_google_code",
            return_value={"email": email, "email_verified": True},
        ):
            code, hdrs, _ = client.get(f"/auth/google/callback?code=auth-code-1&state={state}")
        self.assertEqual(code, 303)
        self.assertEqual(hdrs["location"], "/login?google_error=first_login")
        self.assertNotIn("eurotools_session", client.cookies)

        # Now complete first-time login with Gmail + initial password and set a new password
        client.post("/login", data={"user_id": email, "password": "Initial123"})
        csrf = client.csrf_token("/change-password")
        client.post("/change-password", data={"csrf_token": csrf, "password": "NewPassword123", "confirm": "NewPassword123"})
        client.post("/logout", data={"csrf_token": client.csrf_token()})
        self.assertNotIn("eurotools_session", client.cookies)

        # Second login via Google succeeds and lands directly on the member's dashboard
        _, hdrs, _ = client.get("/auth/google")
        state2 = parse_qs(urlparse(hdrs["location"]).query)["state"][0]
        with patch(
            "council_portal.web.handlers_auth.exchange_google_code",
            return_value={"email": "Mentor1@Gmail.com", "email_verified": True},
        ):
            code, hdrs, _ = client.get(f"/auth/google/callback?code=auth-code-2&state={state2}")
        self.assertEqual(code, 303)
        self.assertEqual(hdrs["location"], "/activity")
        self.assertIn("eurotools_session", client.cookies)
        dash_code, _, dash_html = client.get("/activity")
        self.assertEqual(dash_code, 200)
        self.assertIn("Mentor One", dash_html)

    def test_unregistered_unverified_deactivated_and_reset_users_are_blocked(self) -> None:
        self._enable_google()
        email = "curator1@gmail.com"
        pid = self._create_member(email=email, role="curator")
        admin_id = self._create_member(email="admin@gmail.com", role="general_sec")

        # Complete initial password change for curator1
        curator = WSGIClient(self.app)
        curator.post("/login", data={"user_id": email, "password": "Initial123"})
        csrf = curator.csrf_token("/change-password")
        curator.post("/change-password", data={"csrf_token": csrf, "password": "CuratorPass1", "confirm": "CuratorPass1"})
        curator.post("/logout", data={"csrf_token": curator.csrf_token()})

        def run_google_callback(client: WSGIClient, profile: dict | None = None, *, err: Exception | None = None) -> str:
            _, hdrs, _ = client.get("/auth/google")
            st = parse_qs(urlparse(hdrs["location"]).query)["state"][0]
            with patch("council_portal.web.handlers_auth.exchange_google_code", side_effect=err, return_value=profile):
                code, cb_hdrs, _ = client.get(f"/auth/google/callback?code=abc&state={st}")
            self.assertEqual(code, 303)
            return cb_hdrs["location"]

        # Unknown Gmail cannot log in
        anon = WSGIClient(self.app)
        self.assertEqual(
            run_google_callback(anon, {"email": "outsider@gmail.com", "email_verified": True}),
            "/login?google_error=not_registered",
        )
        # Unverified Google email is rejected
        self.assertEqual(
            run_google_callback(anon, err=PermissionError("unverified")),
            "/login?google_error=unverified",
        )
        # Tampered state or user cancellation fails cleanly
        self.assertEqual(anon.get("/auth/google/callback?error=access_denied")[1]["location"], "/login?google_error=cancelled")
        self.assertEqual(anon.get("/auth/google/callback?code=abc&state=bad")[1]["location"], "/login?google_error=state")

        # Admin password reset restores must_change_password=True, blocking Google login until updated again
        reset_member_password(
            self.conn, self.cfg, actor_person_id=admin_id, target_person_id=pid, new_password="ResetPass1"
        )
        self.assertEqual(
            run_google_callback(curator, {"email": email, "email_verified": True}),
            "/login?google_error=first_login",
        )

        # Deactivated user is rejected
        admin_ctx_row = self.conn.execute("SELECT * FROM persons WHERE person_id=?", (admin_id,)).fetchone()
        from council_portal.services.auth_service import UserContext
        admin_ctx = UserContext(
            person_id=admin_id, sr_number=admin_ctx_row["sr_number"], council_id=admin_ctx_row["council_id"],
            full_name=admin_ctx_row["full_name"], email=admin_ctx_row["email"], photo_url="",
            is_active=True, is_backend_operator=False,
            roles=[{"role_code": "general_sec", "grade": None, "section": None}],
            active_role_code="general_sec", csrf_token="x", session_id="s",
        )
        deactivate_member(self.conn, self.cfg, admin_ctx, pid)
        self.assertEqual(
            run_google_callback(curator, {"email": email, "email_verified": True}),
            "/login?google_error=inactive",
        )

    def test_locked_member_google_login_respects_initial_task_lock(self) -> None:
        self._enable_google()
        set_setting(self.conn, "access.initial_tasks_first", "on")
        email = "locked.mentor@gmail.com"
        self._create_member(email=email, role="mentor")
        c = WSGIClient(self.app)
        c.post("/login", data={"user_id": email, "password": "Initial123"})
        c.post("/change-password", data={"csrf_token": c.csrf_token("/change-password"), "password": "Password123", "confirm": "Password123"})
        c.post("/logout", data={"csrf_token": c.csrf_token()})

        _, hdrs, _ = c.get("/auth/google")
        st = parse_qs(urlparse(hdrs["location"]).query)["state"][0]
        with patch(
            "council_portal.web.handlers_auth.exchange_google_code",
            return_value={"email": email, "email_verified": True},
        ):
            code, cb_hdrs, _ = c.get(f"/auth/google/callback?code=ok&state={st}")
        self.assertEqual(code, 303)
        self.assertEqual(cb_hdrs["location"], "/activity")
        # Locked member cannot access full mentoring workspace yet
        self.assertEqual(c.get("/council/mentoring")[1]["location"], "/activity?locked=1")

    def test_exchange_google_code_verifies_token_audience_and_userinfo(self) -> None:
        self._enable_google()
        good_id_token = _fake_jwt({"aud": self.cfg.google_client_id, "email": "mentor1@gmail.com"})
        bad_id_token = _fake_jwt({"aud": "other-client-id", "email": "mentor1@gmail.com"})

        with patch(
            "council_portal.services.google_oauth.httpx.post",
            return_value=httpx.Response(200, json={"access_token": "tok", "id_token": good_id_token}),
        ) as mock_post, patch(
            "council_portal.services.google_oauth.httpx.get",
            return_value=httpx.Response(200, json={"email": "mentor1@gmail.com", "email_verified": True}),
        ) as mock_get:
            prof = exchange_google_code(
                self.cfg, code="c1", redirect_uri="http://127.0.0.1:8000/auth/google/callback", code_verifier="v1"
            )
            self.assertEqual(prof["email"], "mentor1@gmail.com")
            self.assertEqual(mock_post.call_args.kwargs["data"]["code_verifier"], "v1")
            self.assertEqual(mock_get.call_args.kwargs["headers"]["Authorization"], "Bearer tok")

        with patch(
            "council_portal.services.google_oauth.httpx.post",
            return_value=httpx.Response(200, json={"access_token": "tok", "id_token": bad_id_token}),
        ):
            with self.assertRaises(RuntimeError):
                exchange_google_code(
                    self.cfg, code="c1", redirect_uri="http://127.0.0.1:8000/auth/google/callback", code_verifier="v1"
                )
