"""EIS Student Academic Council Portal entrypoint (WSGI app + CLI)."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import threading
import sys
from getpass import getpass
from datetime import datetime, timezone
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


from council_portal.config import PortalConfig
from council_portal.db import apply_migrations, get_connection, transaction
from council_portal.services.members import save_member
from council_portal.services.roster_reset import reset_roster, reset_summary
from council_portal.security import normalize_email
from council_portal.services.fixtures import clean_fixtures
from council_portal.services import storage
from council_portal.services.auth_service import reset_member_password
from council_portal.services.mail_service import process_pending_mail
from council_portal.web.handlers_access import register_access_routes
from council_portal.web.handlers_analyst import register_analyst_routes
from council_portal.web.handlers_auth import register_auth_routes
from council_portal.web.handlers_curriculum import register_curriculum_routes
from council_portal.web.handlers_initial_tasks import register_initial_task_routes
from council_portal.web.handlers_tutor_test import register_tutor_test_routes
from council_portal.web.handlers_mentoring import register_mentoring_routes
from council_portal.web.handlers_ops import register_ops_routes
from council_portal.web.router import Router


def create_app(config: PortalConfig | None = None) -> Router:
    cfg = config or PortalConfig()
    apply_migrations(cfg)
    conn = get_connection(cfg)
    try:
        storage.backfill_public_urls(conn, cfg)
    finally:
        conn.close()
    router = Router(cfg)
    register_auth_routes(router)
    register_mentoring_routes(router)
    register_curriculum_routes(router)
    register_analyst_routes(router)
    register_initial_task_routes(router)
    register_tutor_test_routes(router)
    register_ops_routes(router)
    register_access_routes(router)
    return router


def _mail_worker_loop(config: PortalConfig, stop_event: threading.Event, interval_sec: float = 5.0) -> None:
    while not stop_event.wait(interval_sec):
        conn = get_connection(config)
        try:
            with transaction(conn):
                process_pending_mail(conn, config)
            storage.flush_deletions(conn, config)
        except Exception:
            logging.exception("Council background worker failed")
        finally:
            conn.close()


def cmd_init_db(config: PortalConfig) -> None:
    applied = apply_migrations(config)
    target_desc = (
        "PostgreSQL (EUROTOOLS_DATABASE_URL / DATABASE_URL)" if config.is_postgres else str(config.db_path)
    )
    print(f"Migrations applied: {applied or 'up to date'} (DB: {target_desc})")


def cmd_worker(config: PortalConfig) -> None:
    apply_migrations(config)
    conn = get_connection(config)
    try:
        with transaction(conn):
            stats = process_pending_mail(conn, config)
        storage.flush_deletions(conn, config)
        print(f"Processed mail queue: {stats}")
    finally:
        conn.close()


def cmd_backup(config: PortalConfig, dest_dir: Path) -> Path:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    snap = dest_dir / f"eurotools_snapshot_{ts}"
    snap.mkdir(mode=0o700, parents=True, exist_ok=False)
    if config.is_postgres:
        import subprocess

        dump_file = snap / "eurotools_postgres.dump"
        pg_dump_bin = shutil.which("pg_dump")
        if not pg_dump_bin:
            raise SystemExit("PostgreSQL backup requires 'pg_dump' on PATH.")
        from psycopg.conninfo import conninfo_to_dict, make_conninfo

        options = conninfo_to_dict(config.database_url)
        backup_env = os.environ.copy()
        if "password" in options:
            backup_env["PGPASSWORD"] = options.pop("password")
        subprocess.run(
            [pg_dump_bin, "-Fc", "-f", str(dump_file), "--dbname", make_conninfo(**options)],
            check=True, env=backup_env, umask=0o077,
        )
    elif config.db_path.exists():
        shutil.copy2(config.db_path, snap / config.db_path.name)
    else:
        raise SystemExit("The configured SQLite database does not exist.")
    print(f"Snapshot created at: {snap}")
    return snap


def cmd_reset_council(config: PortalConfig, args) -> None:
    if not config.is_postgres:
        raise SystemExit("Council reset requires the live PostgreSQL service configuration.")
    student = dict(user_id=normalize_email(args.student_email), name=args.student_name.strip(),
                   sr_no=args.student_sr.strip(), grade=args.student_grade, section=args.student_section)
    staff = dict(user_id=normalize_email(args.staff_email), name=args.staff_name.strip())
    if student["user_id"] == staff["user_id"] or not student["name"] or not student["sr_no"]:
        raise SystemExit("Provide two different emails, the student's name, and the student's SR Number.")
    from psycopg.conninfo import conninfo_to_dict

    target = conninfo_to_dict(config.database_url)
    print(f"Database: {target.get('host', 'default host')}/{target.get('dbname', 'default database')}")
    conn = get_connection(config)
    try:
        print("Current rows:", reset_summary(conn))
        print("Replacement accounts:", student["user_id"], "and", staff["user_id"])
        if not args.apply:
            print("Preview only. Add --apply to confirm and run the reset.")
            return
        if not sys.stdin.isatty():
            raise SystemExit("Run this reset from an interactive SSH terminal.")
        print("This clears the roster, activity, assignments and import history. Curriculum catalog rows remain.")
        if input("Type RESET COUNCIL to continue: ") != "RESET COUNCIL":
            raise SystemExit("Reset cancelled.")
        for member in (student, staff):
            password = getpass(f"Initial password for {member['user_id']}: ")
            if len(password) < 6 or password != getpass("Confirm initial password: "):
                raise SystemExit("Passwords must match and be at least six characters.")
            member["password"] = password
        result = reset_roster(
            conn, config, student, staff,
            backup=lambda: cmd_backup(config, Path(args.backup_dir).expanduser()),
        )
        print("Reset complete:", result)
    finally:
        conn.close()


def cmd_reset_senior(config: PortalConfig, target_council_id: str, new_password: str) -> None:
    conn = get_connection(config)
    try:
        row = conn.execute(
            "SELECT person_id FROM persons WHERE lower(email) = lower(?)", (target_council_id,)
        ).fetchone()
        if not row:
            raise SystemExit(f"User ID '{target_council_id}' not found.")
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


def cmd_serve(config: PortalConfig, host: str, port: int) -> None:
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
            raise SystemExit(
                "Refusing to serve production traffic without a valid PostgreSQL connection URL."
            )

    apply_migrations(config)
    app = create_app(config)
    stop_event = threading.Event()
    worker_thread = threading.Thread(target=_mail_worker_loop, args=(config, stop_event), daemon=True)
    worker_thread.start()

    server = make_server(
        host, port, app.handle_wsgi, server_class=ThreadingWSGIServer, handler_class=_QuietHandler
    )
    backend = "PostgreSQL" if config.is_postgres else "SQLite (local development)"
    print(f"EIS Council Portal serving at http://{host}:{port} (database: {backend}; Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="EIS Student Academic Council Portal")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Apply council database migrations")
    sub.add_parser("cleanup-storage", help="Delete orphaned objects belonging to this portal database")

    create = sub.add_parser("create-user", help="Create a council member with an initial password")
    for option in ("role", "user-id", "password"):
        create.add_argument("--" + option, required=True)
    for option in ("sr-no", "name", "grade", "section"):
        create.add_argument("--" + option, default="")

    reset = sub.add_parser("reset-council", help="Replace the roster and clear activity while preserving the curriculum")
    for option in ("student-email", "student-name", "student-sr", "staff-email"):
        reset.add_argument("--" + option, required=True)
    reset.add_argument("--student-grade", required=True, type=int, choices=range(6, 13))
    reset.add_argument("--student-section", required=True, choices=("A", "B", "C", "D"))
    reset.add_argument("--staff-name", default="")
    reset.add_argument("--backup-dir", default="~/council-backups")
    reset.add_argument("--apply", action="store_true")
    sub.add_parser("clean-fixtures", help="Remove historical fixture accounts and their dependent work")

    sub.add_parser("worker", help="Process pending Gmail outbox events once")

    bk_p = sub.add_parser("backup", help="Snapshot the portal database")
    bk_p.add_argument("--dest", default="backups", help="Backup destination directory")

    rs_p = sub.add_parser(
        "reset-senior", help="Backend operator password reset for a senior or member account"
    )
    rs_p.add_argument("--user-id", required=True)
    rs_p.add_argument("--password", required=True)

    srv_p = sub.add_parser("serve", help="Run development server with background mail worker")
    default_host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    srv_p.add_argument("--host", default=os.environ.get("HOST", default_host))
    srv_p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))

    args = parser.parse_args()
    cfg = PortalConfig()

    if args.command == "init-db":
        cmd_init_db(cfg)
    elif args.command in {"create-user", "clean-fixtures"}:
        apply_migrations(cfg)
        conn = get_connection(cfg)
        try:
            if args.command == "create-user":
                save_member(
                    conn,
                    cfg,
                    role=args.role,
                    sr_no=args.sr_no,
                    user_id=args.user_id,
                    name=args.name,
                    grade=args.grade,
                    section=args.section,
                    password=args.password,
                )
                print("Council member created.")
            else:
                print(f"Removed {clean_fixtures(conn, cfg)} fixture accounts.")
        finally:
            conn.close()
    elif args.command == "cleanup-storage":
        conn = get_connection(cfg)
        try:
            print(f"Removed {storage.cleanup_storage(conn, cfg)} orphaned objects.")
        finally:
            conn.close()
    elif args.command == "worker":
        cmd_worker(cfg)
    elif args.command == "backup":
        cmd_backup(cfg, Path(args.dest))
    elif args.command == "reset-council":
        cmd_reset_council(cfg, args)
    elif args.command == "reset-senior":
        cmd_reset_senior(cfg, args.user_id, args.password)
    elif args.command == "serve":
        cmd_serve(cfg, args.host, args.port)


if __name__ == "__main__":
    main()
