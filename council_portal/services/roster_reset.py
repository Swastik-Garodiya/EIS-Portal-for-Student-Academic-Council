"""Reset operational data and replace the roster in a single transaction."""

from council_portal.db import transaction
from council_portal.services.members import write_member

# Child tables first for SQLite. PostgreSQL checks the full list with TRUNCATE RESTRICT.
RESET_TABLES = (
    "mail_events", "curriculum_previews", "activity_entries",
    "audit_logs", "sessions", "rate_limits", "initial_tasks", "tutor_test_attempts",
    "observation_report_comments", "observation_reports", "observation_visits",
    "mentoring_feedback_tasks", "mentoring_meeting_changes", "mentoring_meetings",
    "mentoring_series_requests", "mentoring_series", "mentoring_requests",
    "resource_review_decisions", "resource_item_versions", "resource_submissions",
    "resource_items", "chapter_tasks", "curriculum_assignments", "curriculum_import_runs",
    "pending_storage_deletions", "role_assignments", "persons",
)

CATALOG_TABLES = ("curriculum_books", "curriculum_chapters", "curriculum_concepts")


def reset_summary(conn):
    return {
        table: conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
        for table in ("persons", "mentoring_meetings", "chapter_tasks", *CATALOG_TABLES)
    }


def reset_roster(conn, config, student, staff, *, backup=None):
    with transaction(conn):
        if conn.dialect == "postgres":
            conn.execute("LOCK TABLE " + ", ".join((*RESET_TABLES, *CATALOG_TABLES)) + " IN SHARE ROW EXCLUSIVE MODE")
        if backup is not None:
            backup()
        if conn.dialect == "postgres":
            conn.execute("TRUNCATE TABLE " + ", ".join(RESET_TABLES) + " RESTRICT")
        else:
            for table in RESET_TABLES:
                conn.execute(f"DELETE FROM {table}")
        write_member(conn, config, role="general_sec", send_welcome=False, **student)
        write_member(conn, config, role="academic_head", send_welcome=False, **staff)
        return reset_summary(conn)
