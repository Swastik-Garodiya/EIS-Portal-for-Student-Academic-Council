"""Eurotools Academics Vertical Council Portal entrypoint (WSGI app + CLI)."""

from __future__ import annotations

import argparse
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

from council_portal.config import PortalConfig
from council_portal.db import apply_migrations, get_connection, transaction
from council_portal.seeds import seed_all
from council_portal.services.auth_service import reset_member_password
from council_portal.services.mail_service import process_pending_mail
from council_portal.web.handlers_analyst import register_analyst_routes
from council_portal.web.handlers_auth import register_auth_routes
from council_portal.web.handlers_curriculum import register_curriculum_routes
from council_portal.web.handlers_mentoring import register_mentoring_routes
from council_portal.web.handlers_ops import register_ops_routes
from council_portal.web.router import Router


def create_app(config: PortalConfig | None = None) -> Router:
    cfg = config or PortalConfig()
    apply_migrations(cfg)
    router = Router(cfg)
    register_auth_routes(router)
    register_mentoring_routes(router)
    register_curriculum_routes(router)
    register_analyst_routes(router)
    register_ops_routes(router)
    return router


def _mail_worker_loop(config: PortalConfig, stop_event: threading.Event, interval_sec: float = 5.0) -> None:
    while not stop_event.wait(interval_sec):
        conn = get_connection(config)
        try:
            with transaction(conn):
                process_pending_mail(conn, config)
        except Exception:
            pass
        finally:
            conn.close()


def cmd_init_db(config: PortalConfig) -> None:
    applied = apply_migrations(config)
    target_desc = "PostgreSQL (EUROTOOLS_DATABASE_URL / DATABASE_URL)" if config.is_postgres else str(config.db_path)
    print(f"Migrations applied: {applied or 'up to date'} (DB: {target_desc})")


def cmd_seed(config: PortalConfig, fixtures: bool = True) -> None:
    apply_migrations(config)
    conn = get_connection(config)
    try:
        with transaction(conn):
            res = seed_all(conn, config, include_fixtures=fixtures)
        print(f"Seed complete: {res}")
    finally:
        conn.close()


def cmd_worker(config: PortalConfig) -> None:
    apply_migrations(config)
    conn = get_connection(config)
    try:
        with transaction(conn):
            stats = process_pending_mail(conn, config)
        print(f"Processed mail queue: {stats}")
    finally:
        conn.close()


def cmd_backup(config: PortalConfig, dest_dir: Path) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = dest_dir / f"eurotools_snapshot_{ts}"
    snap.mkdir(parents=True, exist_ok=True)
    if config.is_postgres:
        import subprocess

        dump_file = snap / "eurotools_postgres.dump"
        pg_dump_bin = shutil.which("pg_dump")
        if not pg_dump_bin:
            raise SystemExit("PostgreSQL backup requires 'pg_dump' on PATH.")
        subprocess.run([pg_dump_bin, "-Fc", "-f", str(dump_file), config.database_url], check=True)
    elif config.db_path.exists():
        shutil.copy2(config.db_path, snap / config.db_path.name)
    if config.upload_dir.exists():
        shutil.copytree(config.upload_dir, snap / "private_uploads", dirs_exist_ok=True)
    print(f"Snapshot created at: {snap}")


def cmd_reset_senior(config: PortalConfig, target_council_id: str, new_password: str) -> None:
    conn = get_connection(config)
    try:
        row = conn.execute("SELECT person_id FROM persons WHERE council_id = ?", (target_council_id,)).fetchone()
        if not row:
            raise SystemExit(f"Council ID '{target_council_id}' not found.")
        reset_member_password(
            conn,
            config,
            actor_person_id=None,
            target_person_id=row["person_id"],
            new_password=new_password,
            via_backend_operator=True,
        )
        print(f"Senior/member password reset completed for {target_council_id} via backend operator.")
    finally:
        conn.close()


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


def cmd_serve(config: PortalConfig, host: str, port: int, seed_on_start: bool) -> None:
    local_hosts = {"127.0.0.1", "localhost", "::1"}
    production_runtime = (
        host not in local_hosts
        or bool(os.environ.get("PORT"))
        or os.environ.get("EUROTOOLS_ENV", "").lower() in {"prod", "production"}
        or os.environ.get("NODE_ENV", "").lower() == "production"
    )
    allow_ephemeral_db = os.environ.get("EUROTOOLS_ALLOW_SQLITE", "") == "1"
    platform_database_url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_URL_UNPOOLED")
    if production_runtime and not allow_ephemeral_db:
        if not platform_database_url:
            raise SystemExit(
                "Refusing to serve production traffic without DATABASE_URL or DATABASE_URL_UNPOOLED. "
                "The legacy EUROTOOLS_DATABASE_URL and local SQLite fallback are development-only."
            )
        if not config.is_postgres:
            raise SystemExit("Refusing to serve production traffic without a valid PostgreSQL connection URL.")

    apply_migrations(config)
    if seed_on_start:
        cmd_seed(config, fixtures=True)
    app = create_app(config)
    stop_event = threading.Event()
    worker_thread = threading.Thread(target=_mail_worker_loop, args=(config, stop_event), daemon=True)
    worker_thread.start()

    server = make_server(host, port, app.handle_wsgi, server_class=ThreadingWSGIServer, handler_class=_QuietHandler)
    backend = "PostgreSQL" if config.is_postgres else "SQLite (local development)"
    print(f"Eurotools Council Portal serving at http://{host}:{port} (database: {backend}; Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="Eurotools Academics Vertical Council Portal")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Apply SQLite migrations")

    seed_p = sub.add_parser("seed", help="Idempotently seed induction cases and test fixtures")
    seed_p.add_argument("--no-fixtures", action="store_true", help="Seed only the 12 official induction cases")

    sub.add_parser("worker", help="Process pending Gmail outbox events once")

    bk_p = sub.add_parser("backup", help="Snapshot SQLite database and private uploads together")
    bk_p.add_argument("--dest", default="backups", help="Backup destination directory")

    rs_p = sub.add_parser("reset-senior", help="Backend operator password reset for a senior or member account")
    rs_p.add_argument("--council-id", required=True)
    rs_p.add_argument("--password", required=True)

    srv_p = sub.add_parser("serve", help="Run development server with background mail worker")
    default_host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    srv_p.add_argument("--host", default=os.environ.get("HOST", default_host))
    srv_p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    srv_p.add_argument("--seed", action="store_true", help="Run idempotent seed before starting")

    args = parser.parse_args()
    cfg = PortalConfig()

    if args.command == "init-db":
        cmd_init_db(cfg)
    elif args.command == "seed":
        cmd_seed(cfg, fixtures=not args.no_fixtures)
    elif args.command == "worker":
        cmd_worker(cfg)
    elif args.command == "backup":
        cmd_backup(cfg, Path(args.dest))
    elif args.command == "reset-senior":
        cmd_reset_senior(cfg, args.council_id, args.password)
    elif args.command == "serve":
        cmd_serve(cfg, args.host, args.port, args.seed)


if __name__ == "__main__":
    main()
