"""In-process WSGI HTTP test client with cookie jar, CSRF extraction, and multipart helpers."""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlencode, urlparse

from app import create_app
from council_portal.config import PortalConfig
from council_portal.db import get_connection, set_setting



class WSGIClient:
    def __init__(self, app, cookies: dict[str, str] | None = None) -> None:
        self.app = app
        self.cookies: dict[str, str] = cookies or {}

    def request(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, Any] | list[tuple[str, str]] | None = None,
        files: dict[str, tuple[str, bytes]] | None = None,
        json_body: dict[str, Any] | None = None,
        follow_redirects: bool = False,
    ) -> tuple[int, dict[str, str], bytes]:
        query_str = ""
        if "?" in path:
            path, query_str = path.split("?", 1)

        body = b""
        content_type = ""
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            content_type = "application/json"
        elif files:
            boundary = f"----EuroBoundary{uuid.uuid4().hex}"
            parts: list[bytes] = []
            items = data.items() if isinstance(data, dict) else (data or [])
            for k, v in items:
                vals = v if isinstance(v, list) else [v]
                for item_v in vals:
                    parts.append(
                        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{item_v}\r\n'.encode("utf-8")
                    )
            for k, (fname, fbytes) in files.items():
                parts.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                    f'Content-Type: application/octet-stream\r\n\r\n'.encode("utf-8")
                    + fbytes
                    + b"\r\n"
                )
            parts.append(f"--{boundary}--\r\n".encode("utf-8"))
            body = b"".join(parts)
            content_type = f"multipart/form-data; boundary={boundary}"
        elif data is not None:
            body = urlencode(data, doseq=True).encode("utf-8")
            content_type = "application/x-www-form-urlencoded"

        environ: dict[str, Any] = {
            "REQUEST_METHOD": method.upper(),
            "PATH_INFO": path,
            "QUERY_STRING": query_str,
            "SERVER_NAME": "127.0.0.1",
            "SERVER_PORT": "8000",
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.input": io.BytesIO(body),
            "CONTENT_LENGTH": str(len(body)),
        }
        if content_type:
            environ["CONTENT_TYPE"] = content_type
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())

        captured: dict[str, Any] = {}

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            captured["status"] = int(status.split(" ", 1)[0])
            captured["headers"] = headers

        chunks = self.app.handle_wsgi(environ, start_response)
        resp_body = b"".join(chunks)
        headers_dict: dict[str, str] = {}
        for k, v in captured.get("headers", []):
            lk = k.lower()
            if lk == "set-cookie":
                c_part = v.split(";", 1)[0]
                if "=" in c_part:
                    ck, cv = c_part.split("=", 1)
                    if cv == "":
                        self.cookies.pop(ck.strip(), None)
                    else:
                        self.cookies[ck.strip()] = cv.strip()
            else:
                headers_dict[lk] = v

        status_code = captured["status"]
        if follow_redirects and status_code in (301, 302, 303, 307, 308) and "location" in headers_dict:
            return self.request("GET", headers_dict["location"], follow_redirects=True)
        return status_code, headers_dict, resp_body

    def get(self, path: str, follow_redirects: bool = False) -> tuple[int, dict[str, str], str]:
        code, hdrs, body = self.request("GET", path, follow_redirects=follow_redirects)
        return code, hdrs, body.decode("utf-8", errors="replace")

    def post(
        self,
        path: str,
        *,
        data: dict[str, Any] | list[tuple[str, str]] | None = None,
        files: dict[str, tuple[str, bytes]] | None = None,
        json_body: dict[str, Any] | None = None,
        follow_redirects: bool = False,
    ) -> tuple[int, dict[str, str], str]:
        code, hdrs, body = self.request("POST", path, data=data, files=files, json_body=json_body, follow_redirects=follow_redirects)
        return code, hdrs, body.decode("utf-8", errors="replace")

    def google_callback(self, email: str) -> tuple[int, dict[str, str], str]:
        _, headers, _ = self.get("/auth/google")
        state = parse_qs(urlparse(headers["location"]).query)["state"][0]
        with patch(
            "council_portal.web.handlers_auth.exchange_google_code",
            return_value={"email": email, "email_verified": True},
        ):
            return self.get("/auth/google/callback?" + urlencode({"code": "test-code", "state": state}))

    def login(self, email: str) -> str:
        status, headers, _ = self.google_callback(email)
        assert (status, headers.get("location")) == (303, "/activity"), headers
        return self.csrf_token()

    def csrf_token(self, path="/activity") -> str:
        _, _, html_text = self.get(path)
        model = re.search(r'<script type="application/json" id="page-data">(.*?)</script>', html_text, re.S)
        assert model, "Missing portal page data"
        return json.loads(model.group(1))["csrf"]


class _TestEnvGuard:
    def __init__(self, tmp: tempfile.TemporaryDirectory, base_pg_url: str = "", schema_name: str = "") -> None:
        self._tmp = tmp
        self._base_pg_url = base_pg_url
        self._schema_name = schema_name

    def cleanup(self) -> None:
        if self._base_pg_url and self._schema_name:
            import psycopg

            with psycopg.connect(self._base_pg_url, autocommit=True) as conn:
                conn.execute(f'DROP SCHEMA IF EXISTS "{self._schema_name}" CASCADE')
        self._tmp.cleanup()


def make_test_env() -> tuple[PortalConfig, Any, _TestEnvGuard]:
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    use_pg = os.environ.get("EUROTOOLS_TEST_POSTGRES", "") == "1"
    if use_pg:
        import psycopg

        base_url = os.environ.get("EUROTOOLS_DATABASE_URL", "postgresql://eurotools:eurotools_dev@127.0.0.1:5432/eurotools").split("?")[0]
        schema = f"test_{uuid.uuid4().hex[:12]}"
        with psycopg.connect(base_url, autocommit=True) as pg_conn:
            pg_conn.execute(f'CREATE SCHEMA "{schema}"')
        db_url = f"{base_url}?options={quote(f'-c search_path={schema}')}"
        cfg = PortalConfig(
            database_url=db_url,
            db_path=root / "unused.db",
            upload_dir=root / "uploads",
            mailbox_dir=root / "mailbox",
            mail_transport="fixture",
            secret_key="test-secret-key-for-unit-tests",
        )
        guard = _TestEnvGuard(tmp, base_pg_url=base_url, schema_name=schema)
    else:
        cfg = PortalConfig(
            database_url="",
            db_path=root / "test.db",
            upload_dir=root / "uploads",
            mailbox_dir=root / "mailbox",
            mail_transport="fixture",
            secret_key="test-secret-key-for-unit-tests",
        )
        guard = _TestEnvGuard(tmp)

    cfg.google_client_id = "test-client.apps.googleusercontent.com"
    cfg.google_client_secret = "test-client-secret"
    cfg.google_redirect_uri = "http://127.0.0.1:8000/auth/google/callback"
    app = create_app(cfg)
    # Most tests exercise the full portal; tests of the initial-tasks-first lock turn it back on.
    conn = get_connection(cfg)
    try:
        set_setting(conn, "access.initial_tasks_first", "off")
    finally:
        conn.close()
    return cfg, app, guard
