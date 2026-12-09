"""Configuration, role definitions, timetable slots, and school-configurable defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")

BASE_DIR = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = BASE_DIR / "migrations"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv(BASE_DIR / ".env")


def _database_url_from_env() -> str:
    """Choose Neon/platform URLs before legacy local settings; never mask broken Neon config."""
    pooled = os.environ.get("DATABASE_URL", "").strip()
    unpooled = os.environ.get("DATABASE_URL_UNPOOLED", "").strip()
    neon_linked = bool(os.environ.get("NEON_BRANCH") or os.environ.get("NEON_BRANCH_ID"))
    neon_url = pooled or unpooled
    if neon_linked and not (neon_url.startswith("postgres://") or neon_url.startswith("postgresql://")):
        raise RuntimeError(
            "This app is linked to a Neon branch, but DATABASE_URL and DATABASE_URL_UNPOOLED are missing. "
            "Configure one of them instead of letting the app fall back to local SQLite."
        )
    return neon_url or os.environ.get("EUROTOOLS_DATABASE_URL", "").strip()

CURRENT_ACADEMIC_YEAR = os.environ.get("EUROTOOLS_ACADEMIC_YEAR", "2026-27")

TIMETABLE_SLOTS = [
    "Assembly",
    "Lecture 1",
    "Lecture 2",
    "Lecture 3",
    "Lecture 4",
    "Lecture 5",
    "Lecture 6",
    "Lecture 7",
    "Lecture 8",
    "Stay-back",
]

# Provisional slot bell timings (marked as school confirmation pending in CONFIG_CHECKLIST.md)
DEFAULT_SLOT_TIMES = {
    "Assembly": "08:00 - 08:30",
    "Lecture 1": "08:35 - 09:15",
    "Lecture 2": "09:20 - 10:00",
    "Lecture 3": "10:05 - 10:45",
    "Lecture 4": "11:05 - 11:45",
    "Lecture 5": "11:50 - 12:30",
    "Lecture 6": "12:35 - 13:15",
    "Lecture 7": "13:20 - 14:00",
    "Lecture 8": "14:05 - 14:45",
    "Stay-back": "14:50 - 15:30",
}

DEFAULT_VENUES = [
    "Assembly Hall",
    "Room 01",
    "Room 02",
    "Room 05",
    "Library Seminar Room",
    "Resource Cell Room",
    "Science Lab A",
    "AV Room",
]

ROLE_DEFINITIONS = {
    "class_rep": {"label": "Class representative", "cell": "Representatives", "is_senior": False},
    "grade_rep": {"label": "Grade representative", "cell": "Representatives", "is_senior": False},
    "mentor": {"label": "Student mentor", "cell": "Student Support", "is_senior": False},
    "student_support_sec": {"label": "Student Support secretary", "cell": "Student Support", "is_senior": False},
    "curator": {"label": "Content curator", "cell": "Academic Resource", "is_senior": False},
    "resource_sec": {"label": "Academic Resource secretary", "cell": "Academic Resource", "is_senior": False},
    "analyst": {"label": "Academic analyst", "cell": "Research and Insights", "is_senior": False},
    "research_sec": {"label": "Research and Insights secretary", "cell": "Research and Insights", "is_senior": False},
    "general_sec": {"label": "General Secretary", "cell": "Leadership", "is_senior": True},
    "academic_head": {"label": "Academic Head", "cell": "Leadership", "is_senior": True},
    "president": {"label": "President", "cell": "Leadership", "is_senior": True},
}

SENIOR_ROLES = {"general_sec", "academic_head", "president"}
SECRETARY_ROLES = {"student_support_sec", "resource_sec", "research_sec", "general_sec"}
ALL_GRADES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
JUNIOR_GRADES = [1, 2, 3, 4, 5, 6, 7, 8]
DEFAULT_SECTIONS = ["A", "B", "C", "D"]

ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf": "pdf",
    ".doc": "worksheet",
    ".docx": "worksheet",
    ".xlsx": "worksheet",
    ".csv": "worksheet",
    ".txt": "worksheet",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
}

BLOCKED_UPLOAD_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".sh", ".ps1", ".js", ".mjs", ".html", ".htm",
    ".svg", ".php", ".py", ".rb", ".pl", ".dll", ".msi", ".vbs", ".jar",
}

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB


@dataclass
class PortalConfig:
    # Prefer the standard platform-provided URL (Neon exposes DATABASE_URL).
    # Use the unpooled Neon URL only if the pooled URL was not supplied.
    # Keep the legacy project-specific variable as a local development fallback.
    database_url: str = field(default_factory=_database_url_from_env)
    db_path: Path = field(default_factory=lambda: Path(os.environ.get("EUROTOOLS_DB_PATH", str(BASE_DIR / "data" / "eurotools.db"))))
    upload_dir: Path = field(default_factory=lambda: Path(os.environ.get("EUROTOOLS_UPLOAD_DIR", str(BASE_DIR / "data" / "private_uploads"))))
    mailbox_dir: Path = field(default_factory=lambda: Path(os.environ.get("EUROTOOLS_MAILBOX_DIR", str(BASE_DIR / "data" / "test_mailbox"))))
    secret_key: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_SECRET_KEY", "dev-only-change-in-production-secret-key"))
    base_url: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_BASE_URL", "http://127.0.0.1:8000"))
    school_sender: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_MAIL_SENDER", "Eurotools Academics Council <council-noreply@eis-sikar.example.edu>"))
    mail_transport: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_MAIL_TRANSPORT", "fixture_mailbox"))
    smtp_host: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: int(os.environ.get("EUROTOOLS_SMTP_PORT", "587")))
    smtp_user: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.environ.get("EUROTOOLS_SMTP_PASSWORD", ""))
    academic_year: str = CURRENT_ACADEMIC_YEAR
    # Configurable defaults from "Proposed" items in the production brief
    allow_next_chapter_while_pending: bool = True
    enable_optional_internal_score: bool = True
    induction_cutoff_iso: str = os.environ.get("EUROTOOLS_INDUCTION_CUTOFF", "2026-12-26T00:00:00+05:30")
    both_secretaries_receive_new_items: bool = True
    session_ttl_hours: int = 12
    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 300
    cookie_secure: bool = field(default_factory=lambda: os.environ.get("EUROTOOLS_COOKIE_SECURE", "0") == "1")

    @property
    def is_postgres(self) -> bool:
        url = (self.database_url or "").strip().lower()
        return url.startswith("postgres://") or url.startswith("postgresql://")
