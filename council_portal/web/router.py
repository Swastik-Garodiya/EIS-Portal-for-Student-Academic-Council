"""Minimal, dependency-free WSGI router with CSRF, multipart upload, and session helpers."""

from __future__ import annotations

import json
import mimetypes
import re
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import default as email_policy
from http import cookies
from typing import Any, Callable
from urllib.parse import parse_qs

from council_portal.web.templates import error_page
from council_portal.config import STATIC_DIR, PortalConfig
from council_portal.db import DbConnection, get_connection
from council_portal.services.auth_service import UserContext, resolve_user_context


@dataclass
class Response:
    status: str = "200 OK"
    body: bytes = b""
    content_type: str = "text/html; charset=utf-8"
    headers: list[tuple[str, str]] = field(default_factory=list)

    @classmethod
    def html(cls, html_str: str, status: str = "200 OK") -> "Response":
        return cls(status=status, body=html_str.encode("utf-8"), content_type="text/html; charset=utf-8")

    @classmethod
    def json(cls, data: Any, status: str = "200 OK") -> "Response":
        return cls(
            status=status,
            body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
            content_type="application/json; charset=utf-8",
        )

    @classmethod
    def redirect(cls, location: str, status: str = "303 See Other") -> "Response":
        return cls(status=status, body=b"", headers=[("Location", location)])

    def set_cookie(
        self,
        name: str,
        value: str,
        *,
        http_only: bool = True,
        max_age: int | None = None,
        path: str = "/",
        secure: bool = False,
    ) -> None:
        parts = [f"{name}={value}", f"Path={path}", "SameSite=Lax"]
        if max_age is not None:
            parts.append(f"Max-Age={max_age}")
        if http_only:
            parts.append("HttpOnly")
        if secure:
            parts.append("Secure")
        self.headers.append(("Set-Cookie", "; ".join(parts)))


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    cookies: dict[str, str]
    body: bytes
    client_ip: str
    conn: DbConnection
    config: PortalConfig
    ctx: UserContext | None = None
    path_params: dict[str, str] = field(default_factory=dict)
    _form_cache: dict[str, list[str]] | None = None
    _files_cache: dict[str, tuple[str, bytes]] | None = None
    _json_cache: dict[str, Any] | None = None

    def query_one(self, key: str, default: str = "") -> str:
        vals = self.query.get(key)
        return vals[0] if vals else default

    def _parse_body(self) -> None:
        if self._form_cache is not None:
            return
        self._form_cache = {}
        self._files_cache = {}
        ctype = self.headers.get("content-type", "")
        if ctype.startswith("application/json"):
            try:
                self._json_cache = json.loads(self.body.decode("utf-8") or "{}")
            except Exception:
                self._json_cache = {}
            return
        if ctype.startswith("multipart/form-data"):
            raw = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + self.body
            msg = BytesParser(policy=email_policy).parsebytes(raw)
            if msg.is_multipart():
                for part in msg.iter_parts():
                    disp = part.get_content_disposition()
                    if disp != "form-data":
                        continue
                    name = part.get_param("name", header="content-disposition")
                    if not name:
                        continue
                    filename = part.get_filename()
                    payload = part.get_payload(decode=True) or b""
                    if filename is not None:
                        if filename:
                            self._files_cache[name] = (filename, payload)
                    else:
                        self._form_cache.setdefault(name, []).append(
                            payload.decode("utf-8", errors="replace")
                        )
            return
        # Default application/x-www-form-urlencoded
        parsed = parse_qs(self.body.decode("utf-8", errors="replace"), keep_blank_values=True)
        self._form_cache = parsed

    def form(self) -> dict[str, list[str]]:
        self._parse_body()
        assert self._form_cache is not None
        return self._form_cache

    def form_one(self, key: str, default: str = "") -> str:
        vals = self.form().get(key)
        return vals[0] if vals else default

    def form_list(self, key: str) -> list[str]:
        return self.form().get(key, [])

    def file(self, key: str) -> tuple[str, bytes] | None:
        self._parse_body()
        assert self._files_cache is not None
        return self._files_cache.get(key)

    def json_body(self) -> dict[str, Any]:
        self._parse_body()
        if self._json_cache is None:
            try:
                self._json_cache = json.loads(self.body.decode("utf-8") or "{}")
            except Exception:
                self._json_cache = {}
        return self._json_cache


HandlerFunc = Callable[[Request], Response]


class Router:
    def __init__(self, config: PortalConfig) -> None:
        self.config = config
        self.routes: list[tuple[str, re.Pattern[str], HandlerFunc, bool, bool]] = []

    def add(
        self,
        method: str,
        pattern: str,
        handler: HandlerFunc,
        *,
        require_auth: bool = True,
        check_csrf: bool = True,
    ) -> None:
        parts = re.split(r"(\{[a-zA-Z0-9_]+\})", pattern)
        regex_str = (
            "^"
            + "".join(
                f"(?P<{part[1:-1]}>[^/]+)" if part.startswith("{") else re.escape(part) for part in parts
            )
            + "$"
        )
        self.routes.append((method.upper(), re.compile(regex_str), handler, require_auth, check_csrf))

    def get(self, pattern: str, *, require_auth: bool = True) -> Callable[[HandlerFunc], HandlerFunc]:
        def decorator(handler: HandlerFunc) -> HandlerFunc:
            self.add("GET", pattern, handler, require_auth=require_auth, check_csrf=False)
            return handler

        return decorator

    def post(
        self, pattern: str, *, require_auth: bool = True, check_csrf: bool = True
    ) -> Callable[[HandlerFunc], HandlerFunc]:
        def decorator(handler: HandlerFunc) -> HandlerFunc:
            self.add("POST", pattern, handler, require_auth=require_auth, check_csrf=check_csrf)
            return handler

        return decorator

    def handle_wsgi(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> list[bytes]:
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/") or "/"
        query_str = environ.get("QUERY_STRING", "")
        query = parse_qs(query_str, keep_blank_values=True)

        # Serve static assets
        if method == "GET" and path.startswith("/static/"):
            rel = path[len("/static/") :]
            if ".." not in rel and "/" not in rel and "\\" not in rel:
                asset = STATIC_DIR / rel
                if asset.is_file():
                    ctype, _ = mimetypes.guess_type(str(asset))
                    data = asset.read_bytes()
                    start_response(
                        "200 OK",
                        [
                            ("Content-Type", ctype or "application/octet-stream"),
                            ("Content-Length", str(len(data))),
                        ],
                    )
                    return [data]
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"Not Found"]

        headers = {k[5:].lower().replace("_", "-"): v for k, v in environ.items() if k.startswith("HTTP_")}
        if "CONTENT_TYPE" in environ:
            headers["content-type"] = environ["CONTENT_TYPE"]
        try:
            content_length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            content_length = 0
        if content_length > 16 * 1024 * 1024:
            start_response("413 Payload Too Large", [("Content-Type", "text/plain")])
            return [b"Upload exceeds the size limit."]
        body = environ["wsgi.input"].read(content_length) if content_length > 0 else b""

        cookie_jar = cookies.SimpleCookie()
        if "cookie" in headers:
            cookie_jar.load(headers["cookie"])
        parsed_cookies = {k: m.value for k, m in cookie_jar.items()}

        conn = get_connection(self.config)
        try:
            session_id = parsed_cookies.get("eurotools_session")
            role_override = parsed_cookies.get("eurotools_role")
            ctx = resolve_user_context(conn, self.config, session_id, role_override)

            client_ip = environ.get("REMOTE_ADDR", "127.0.0.1")
            req = Request(
                method=method,
                path=path,
                query=query,
                headers=headers,
                cookies=parsed_cookies,
                body=body,
                client_ip=client_ip,
                conn=conn,
                config=self.config,
                ctx=ctx,
            )

            resp = self._dispatch(req)
        finally:
            conn.close()

        out_headers = [("Content-Type", resp.content_type), ("Content-Length", str(len(resp.body)))]
        out_headers.extend(resp.headers)
        start_response(resp.status, out_headers)
        return [resp.body]

    def _error_page(self, req, status, message="", *, back=False):
        from council_portal.web.templates import component, render_page

        title = "Validation Error" if back else status
        body = component("error", dict(title=title, message=message, back=back,
                                       home=req.ctx is None))
        return Response.html(render_page(title=title, body=body, ctx=req.ctx), status=status)

    def _dispatch(self, req: Request) -> Response:
        for route_method, regex, handler, require_auth, check_csrf in self.routes:
            if route_method != req.method:
                continue
            match = regex.match(req.path)
            if not match:
                continue
            req.path_params = match.groupdict()
            if require_auth and req.ctx is None:
                if req.headers.get("content-type", "").startswith("application/json"):
                    return Response.json({"error": "Authentication required"}, status="401 Unauthorized")
                return Response.redirect("/login")

            if req.ctx and req.ctx.must_change_password and req.path not in {"/change-password", "/logout"}:
                return Response.redirect("/change-password")

            if req.ctx and not req.ctx.is_senior:
                from council_portal.web.templates import CELLS

                for prefix, (_, roles) in CELLS.items():
                    if (req.path == prefix or req.path.startswith(prefix + "/")) and not (
                        req.ctx.role_codes & roles
                    ):
<<<<<<< HEAD
                        return Response.html(error_page("403 Forbidden", "Access restricted."), status="403 Forbidden")
=======
                        return self._error_page(req, "403 Forbidden")
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577

            if check_csrf and req.ctx is not None:
                token = ""
                if req.headers.get("content-type", "").startswith("application/json"):
                    token = str(req.json_body().get("csrf_token", ""))
                else:
                    token = req.form_one("csrf_token", "")
                if token != req.ctx.csrf_token:
<<<<<<< HEAD
                    return Response.html(
                        error_page("403 Forbidden", "Invalid or missing CSRF token."), status="403 Forbidden"
                    )
=======
                    return self._error_page(req, "403 Forbidden", "Invalid or missing CSRF token.")
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577

            try:
                return handler(req)
            except PermissionError as exc:
                if req.headers.get("content-type", "").startswith("application/json"):
                    return Response.json({"error": str(exc)}, status="403 Forbidden")
<<<<<<< HEAD
                return Response.html(
                    error_page("403 Forbidden", str(exc)),
                    status="403 Forbidden",
                )
            except ValueError as exc:
                if req.headers.get("content-type", "").startswith("application/json"):
                    return Response.json({"error": str(exc)}, status="400 Bad Request")
                return Response.html(
                    error_page("400 Bad Request", str(exc)),
                    status="400 Bad Request",
                )

        return Response.html(
            error_page("404 Not Found", "Page not found."), status="404 Not Found"
        )
=======
                return self._error_page(req, "403 Forbidden", str(exc))
            except ValueError as exc:
                if req.headers.get("content-type", "").startswith("application/json"):
                    return Response.json({"error": str(exc)}, status="400 Bad Request")
                return self._error_page(req, "400 Bad Request", str(exc), back=True)

        return self._error_page(req, "404 Not Found", "Page not found.")
>>>>>>> 24d81ef6a9def522f30f8669fd1e7e87b43eea20d02aa8f8837bcab6c8861577
