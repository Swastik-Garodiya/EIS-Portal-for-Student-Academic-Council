"""Password hashing, CSRF protection, rate limiting, and signed private file access."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

from council_portal.config import ALLOWED_UPLOAD_EXTENSIONS, BLOCKED_UPLOAD_EXTENSIONS, MAX_UPLOAD_BYTES
from council_portal.db import DbConnection


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    local, separator, domain = email.rpartition("@")
    labels = domain.split(".")
    if (not separator or len(email) > 254 or len(local) > 64
            or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
            or local.startswith(".") or local.endswith(".") or ".." in local
            or len(labels) < 2
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)):
        raise ValueError("Enter a valid email address.")
    return email


def hash_password(password: str) -> str:
    """Hash password with PBKDF2-HMAC-SHA256 and per-user random salt."""
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")
    salt = secrets.token_hex(16)
    iterations = 120_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    b64 = base64.b64encode(dk).decode("ascii")
    return f"pbkdf2_sha256${iterations}${salt}${b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt, expected_b64 = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        actual_b64 = base64.b64encode(dk).decode("ascii")
        return hmac.compare_digest(actual_b64, expected_b64)
    except Exception:
        return False


def generate_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def check_rate_limit(
    conn: DbConnection,
    bucket_key: str,
    max_attempts: int,
    window_seconds: int,
) -> tuple[bool, int]:
    """Increment and check rate-limit bucket. Returns (allowed, remaining_seconds)."""
    now = int(time.time())
    row = conn.execute(
        "SELECT window_start, attempts FROM rate_limits WHERE bucket_key = ?",
        (bucket_key,),
    ).fetchone()
    if not row or (now - int(row["window_start"])) >= window_seconds:
        conn.execute(
            """
            INSERT INTO rate_limits (bucket_key, window_start, attempts)
            VALUES (?, ?, 1)
            ON CONFLICT(bucket_key) DO UPDATE SET window_start = excluded.window_start, attempts = 1
            """,
            (bucket_key, now),
        )
        return True, 0

    attempts = int(row["attempts"])
    if attempts >= max_attempts:
        retry_after = max(1, window_seconds - (now - int(row["window_start"])))
        return False, retry_after

    conn.execute(
        "UPDATE rate_limits SET attempts = attempts + 1 WHERE bucket_key = ?",
        (bucket_key,),
    )
    return True, 0


def reset_rate_limit(conn: DbConnection, bucket_key: str) -> None:
    conn.execute("DELETE FROM rate_limits WHERE bucket_key = ?", (bucket_key,))


def sign_file_access_url(
    secret_key: str,
    version_id: str,
    person_id: str,
    ttl_seconds: int = 300,
    download: bool = False,
) -> str:
    expires = int(time.time()) + ttl_seconds
    payload = f"{version_id}:{person_id}:{expires}:{1 if download else 0}"
    sig = hmac.new(secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    params = {"expires": str(expires), "sig": sig}
    if download:
        params["download"] = "1"
    return f"/council/files/{version_id}?{urlencode(params)}"


def verify_file_access_signature(
    secret_key: str,
    version_id: str,
    person_id: str,
    expires_str: str,
    sig: str,
    download: bool = False,
) -> bool:
    try:
        expires = int(expires_str)
    except (TypeError, ValueError):
        return False
    if int(time.time()) > expires:
        return False
    payload = f"{version_id}:{person_id}:{expires}:{1 if download else 0}"
    expected = hmac.new(secret_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig or "")


def validate_upload_file(filename: str, content: bytes) -> tuple[str, str]:
    """Validate upload extension, size, and basic content safety. Returns (item_kind, mime_type)."""
    if not filename:
        raise ValueError("Uploaded file must have a filename.")
    if not content:
        raise ValueError("Uploaded file cannot be empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")

    ext = Path(filename).suffix.lower()
    if ext in BLOCKED_UPLOAD_EXTENSIONS:
        raise ValueError(f"Executable or unsafe file type '{ext}' is not permitted.")
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        allowed_list = ", ".join(sorted(ALLOWED_UPLOAD_EXTENSIONS.keys()))
        raise ValueError(f"Unsupported file type '{ext}'. Allowed types: {allowed_list}.")

    # Basic magic-byte / dangerous content inspection
    head = content[:512]
    if head.startswith(b"MZ") or head.startswith(b"\x7fELF") or head.startswith(b"#!"):
        raise ValueError("Executable binary or script content detected and blocked.")
    lowered = head.lower()
    if b"<script" in lowered or b"<html" in lowered or b"<?php" in lowered:
        raise ValueError("Active HTML or script markup is not permitted in uploaded resources.")

    if ext == ".pdf" and not head.lstrip().startswith(b"%PDF"):
        raise ValueError("File claims .pdf extension but does not start with a valid PDF header.")

    if ext==".mp4" and head[4:8]!=b"ftyp" or ext==".webm" and not head.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("Invalid video file.")
    kind = ALLOWED_UPLOAD_EXTENSIONS[ext]
    mime_map = {
        ".pdf": "application/pdf",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".csv": "text/csv",
        ".txt": "text/plain",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    return kind, mime_map[ext]
