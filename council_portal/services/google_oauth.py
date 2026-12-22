"""Google OAuth 2.0 (OIDC + PKCE) helpers for council login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from council_portal.config import PortalConfig

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
_STATE_TTL_SECONDS = 600


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def resolve_redirect_uri(config: PortalConfig, headers: dict[str, str]) -> str:
    """Determine the callback URL sent to Google and matched on token exchange."""
    if config.google_redirect_uri:
        return config.google_redirect_uri
    configured = (config.base_url or "").strip().rstrip("/")
    parsed = urlparse(configured)
    if configured and parsed.hostname not in {None, "127.0.0.1", "localhost", "::1"}:
        return f"{configured}/auth/google/callback"
    host = (headers.get("x-forwarded-host") or headers.get("host") or "").split(",")[0].strip()
    if host and not any(ch.isspace() or ch in "/\\@" for ch in host):
        proto = (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if proto not in {"http", "https"}:
            proto = "https" if config.cookie_secure else "http"
        return f"{proto}://{host}/auth/google/callback"
    return f"{configured or 'http://127.0.0.1:8000'}/auth/google/callback"


def create_oauth_state(secret_key: str, redirect_uri: str) -> tuple[str, str, str]:
    """Generate (state, code_verifier, signed_cookie_value) for an OAuth request."""
    state = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(48)
    payload = {
        "s": state,
        "v": code_verifier,
        "r": redirect_uri,
        "e": int(time.time()) + _STATE_TTL_SECONDS,
    }
    encoded = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(
        secret_key.encode("utf-8"),
        f"google_oauth:{encoded}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return state, code_verifier, f"{encoded}.{sig}"


def verify_oauth_state(secret_key: str, cookie_value: str, query_state: str) -> dict[str, Any] | None:
    """Validate signed OAuth state cookie against callback state parameter."""
    if not cookie_value or not query_state or "." not in cookie_value:
        return None
    encoded, sig = cookie_value.rsplit(".", 1)
    expected = hmac.new(
        secret_key.encode("utf-8"),
        f"google_oauth:{encoded}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        data = json.loads(_b64url_decode(encoded).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if int(time.time()) > int(data.get("e") or 0):
        return None
    if not hmac.compare_digest(str(data.get("s") or ""), query_state):
        return None
    if not data.get("v") or not data.get("r"):
        return None
    return data


def build_google_auth_url(
    config: PortalConfig,
    *,
    redirect_uri: str,
    state: str,
    code_verifier: str,
) -> str:
    """Construct the accounts.google.com OAuth 2.0 authorization URL with PKCE."""
    challenge = _b64url_encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
    params = {
        "client_id": config.google_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
        "access_type": "online",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def _decode_jwt_claims(id_token: str) -> dict[str, Any]:
    parts = id_token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid Google ID token format.")
    return json.loads(_b64url_decode(parts[1]).decode("utf-8"))


def exchange_google_code(
    config: PortalConfig,
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str,
) -> dict[str, Any]:
    """Exchange authorization code with Google and return verified user profile."""
    token_resp = httpx.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": config.google_client_id,
            "client_secret": config.google_client_secret,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
        },
        timeout=10.0,
    )
    if token_resp.status_code != 200:
        raise RuntimeError(f"Google token exchange failed ({token_resp.status_code}).")
    tokens = token_resp.json()
    access_token = tokens.get("access_token")
    if not access_token:
        raise RuntimeError("Google token response missing access_token.")

    if tokens.get("id_token"):
        claims = _decode_jwt_claims(str(tokens["id_token"]))
        aud = claims.get("aud")
        if aud != config.google_client_id:
            raise RuntimeError("Google ID token audience mismatch.")

    info_resp = httpx.get(
        GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=10.0,
    )
    if info_resp.status_code != 200:
        raise RuntimeError(f"Google userinfo request failed ({info_resp.status_code}).")
    profile = info_resp.json()
    email = profile.get("email")
    if profile.get("email_verified") is not True or not isinstance(email, str) or not email:
        raise PermissionError("Google account email is not verified.")
    domain = email.rsplit("@", 1)[-1].lower()
    if domain not in {"gmail.com", "googlemail.com"} and not profile.get("hd"):
        raise PermissionError("Google does not manage the account email.")
    return profile
