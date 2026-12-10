"""Database connection abstraction (PostgreSQL + SQLite fallback), migrations, and transactions."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import replace
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

from council_portal.config import MIGRATIONS_DIR, PortalConfig


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def translate_sql_for_postgres(sql: str) -> str:
    """Convert SQLite '?' placeholders outside string literals to PostgreSQL '%s', escaping literal '%'."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        elif ch == "%" and not in_single:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def split_sql_statements(sql: str) -> list[str]:
    """Split a migration script into individual SQL statements outside single-quoted literals."""
    lines = [ln for ln in sql.splitlines() if not ln.lstrip().startswith("--")]
    cleaned = "\n".join(lines)
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == "'":
            buf.append(ch)
            if in_single and i + 1 < n and cleaned[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == ";" and not in_single:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class DbCursor:
    """Thin cursor wrapper exposing consistent fetchone(), fetchall(), and rowcount across backends."""

    def __init__(self, raw_cursor: Any) -> None:
        self._cur = raw_cursor

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return list(self._cur.fetchall())

    @property
    def rowcount(self) -> int:
        return int(self._cur.rowcount)


class DbConnection:
    """Unified connection wrapper supporting PostgreSQL (psycopg / psycopg2) and SQLite."""

    def __init__(self, raw_conn: Any, dialect: str) -> None:
        self._raw = raw_conn
        self.dialect = dialect  # 'postgres' or 'sqlite'

    def execute(self, sql: str, params: Sequence[Any] = ()) -> DbCursor:
        if self.dialect == "postgres":
            pg_sql = translate_sql_for_postgres(sql)
            cur = self._raw.cursor()
            cur.execute(pg_sql, tuple(params) if params else None)
            return DbCursor(cur)
        return DbCursor(self._raw.execute(sql, tuple(params)))

    def executescript(self, sql: str) -> None:
        if self.dialect == "postgres":
            for stmt in split_sql_statements(sql):
                cur = self._raw.cursor()
                cur.execute(stmt)
        else:
            self._raw.executescript(sql)

    def close(self) -> None:
        self._raw.close()


def _neon_address(database_url):
    """Resolve only a configured Neon endpoint after local DNS fails."""
    import certifi
    import ipaddress
    import json
    import socket
    from urllib.parse import urlencode, urlsplit
    from urllib.request import urlopen

    endpoint = urlsplit(database_url)
    host = endpoint.hostname or ""
    if not host.endswith(".neon.tech"):
        return {}
    try:
        socket.getaddrinfo(host, endpoint.port or 5432, type=socket.SOCK_STREAM)
        return {}
    except socket.gaierror:
        pass
    query = urlencode({"name": host, "type": "A"})
    with urlopen("https://dns.google/resolve?" + query, timeout=5) as response:
        records = json.load(response)
    addresses = [str(ipaddress.IPv4Address(row["data"])) for row in records.get("Answer", [])
                 if row.get("type") == 1]
    if not addresses:
        raise ConnectionError("Neither local DNS nor Google Public DNS resolved the Neon endpoint.")
    return {"hostaddr": addresses[0], "sslmode": "verify-full", "sslrootcert": certifi.where()}


def _connect_postgres(database_url: str) -> DbConnection:
    try:
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(database_url, autocommit=True, row_factory=dict_row, **_neon_address(database_url))
        return DbConnection(raw, "postgres")
    except ImportError:
        pass

    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor

        raw = psycopg2.connect(database_url, cursor_factory=RealDictCursor, **_neon_address(database_url))
        raw.autocommit = True
        return DbConnection(raw, "postgres")
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL URL is configured, but neither 'psycopg' nor 'psycopg2' is installed. "
            "Install dependencies via: pip install -r requirements.txt"
        ) from exc


def get_connection(target: PortalConfig | Path) -> DbConnection:
    if isinstance(target, PortalConfig) and target.is_postgres:
        return _connect_postgres(target.database_url)

    db_path = target.db_path if isinstance(target, PortalConfig) else target
    db_path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    raw.execute("PRAGMA journal_mode = WAL;")
    raw.execute("PRAGMA busy_timeout = 5000;")
    return DbConnection(raw, "sqlite")


@contextmanager
def transaction(conn: DbConnection) -> Iterator[DbConnection]:
    if conn.dialect == "postgres":
        conn.execute("BEGIN")
    else:
        conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def apply_migrations(config: PortalConfig) -> list[str]:
    """Apply all pending numbered SQL migrations idempotently for PostgreSQL or SQLite."""
    direct = os.getenv("DATABASE_URL_UNPOOLED")
    if config.is_postgres and direct and config.database_url == os.getenv("DATABASE_URL"):
        config = replace(config, database_url=direct)
    conn = get_connection(config)
    applied_now: list[str] = []
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        mig_dir = MIGRATIONS_DIR / "postgres" if config.is_postgres else MIGRATIONS_DIR
        for mf in sorted(mig_dir.glob("*.sql")):
            with transaction(conn):
                if config.is_postgres:
                    conn.execute("SELECT pg_advisory_xact_lock(19484218)")
                if conn.execute(
                    "SELECT version FROM schema_migrations WHERE version = ?", (mf.name,)
                ).fetchone():
                    continue
                for statement in split_sql_statements(mf.read_text(encoding="utf-8-sig")):
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (mf.name, utc_now_iso()))
                applied_now.append(mf.name)
    finally:
        conn.close()
    return applied_now


def get_setting(conn: DbConnection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: DbConnection, key: str, value: str, actor_person_id: str | None = None) -> None:
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at, updated_by)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at,
            updated_by = excluded.updated_by
        """,
        (key, value, utc_now_iso(), actor_person_id),
    )

