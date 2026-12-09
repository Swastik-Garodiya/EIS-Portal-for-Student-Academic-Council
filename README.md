# Eurotools Academics Vertical Council Portal

Council operating portal for **Euro International School, Sikar** (Academic Year 2026–27).

> **Note on existing repository:** The workspace `d:\AntiGravity_EIS_SAC` started empty without the existing Eurotools codebase. Existing Grade 10 and Grade 12 board pages (`/`, `/boards/grade-10`, `/boards/grade-12`) are implemented here as clearly labelled integration fixtures so cross-route verification works end-to-end until connected to the authoritative Eurotools repository.

## Quick Start (Development)
```powershell
python app.py serve --seed --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` (existing board fixture + Council entry) or `http://127.0.0.1:8000/council`.
Test fixture password for seeded accounts: `Council@2026`.

### Using PostgreSQL
1. Create a virtual environment and install the PostgreSQL driver:
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Set `DATABASE_URL` (preferred, including Neon) or the local-development fallback `EUROTOOLS_DATABASE_URL`, e.g.:
   ```powershell
   $env:EUROTOOLS_DATABASE_URL = "postgresql://postgres:<password>@localhost:5432/eurotools"
   .venv\Scripts\python app.py init-db
   .venv\Scripts\python app.py seed
   .venv\Scripts\python app.py serve --host 127.0.0.1 --port 8000
   ```
When `DATABASE_URL` / `DATABASE_URL_UNPOOLED` / `EUROTOOLS_DATABASE_URL` is unset, local development falls back to SQLite (`data/eurotools.db`). If both Neon URLs are set, `DATABASE_URL` (pooled) takes precedence. A Neon-linked app refuses to start without either Neon URL, and public or production-mode serving refuses SQLite unless `EUROTOOLS_ALLOW_SQLITE=1` is explicitly set for a temporary deployment.

## Running Automated Tests
```powershell
python -m unittest discover -s tests -v
```

## Key Routes & Architecture
- **Board Fixtures**: `/`, `/boards/grade-10`, `/boards/grade-12`
- **Auth, Workspace & Leadership**: `/council/login`, `/council`, `/council/activity`, `/council/leadership`, `/council/leadership/calendar`, `/council/leadership/monthly`, `/council/leadership/drilldown/{category}`
- **Mentoring**: `/council/mentoring`, `/council/mentoring/requests/{id}`, `/council/mentoring/series/{id}`, `/council/mentoring/feedback/{id}`
- **Curriculum & Resources**: `/council/curriculum`, `/council/curriculum/import`, `/council/curriculum/tasks/{id}`, `/council/curriculum/approved`, `/council/files/{version_id}`
- **Academic Analysts**: `/council/analyst`, `/council/analyst/induction/{id}`, `/council/analyst/observations/{id}`, `/council/analyst/reports/{id}`
- **Operations**: `/council/ops` (Gmail outbox, retries, ambiguous send reconciliation, pause toggle, audit log)

See [CONFIG_CHECKLIST.md](CONFIG_CHECKLIST.md) for unresolved school-owned inputs and [MIGRATIONS_AND_ROLLBACK.md](MIGRATIONS_AND_ROLLBACK.md) for migration, backup, and rollback procedures.
