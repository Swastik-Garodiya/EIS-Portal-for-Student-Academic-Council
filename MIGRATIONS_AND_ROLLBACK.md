# Setup, Migrations, Backup, and Rollback Guide

## 1. Environment Variables (Production & Staging)
Keep all secrets outside the repository:
- `EUROTOOLS_DATABASE_URL` (or `DATABASE_URL`): PostgreSQL connection URI (e.g. `postgresql://eurotools:<password>@localhost:5432/eurotools`). When unset, falls back to local SQLite (`EUROTOOLS_DB_PATH`).
- `EUROTOOLS_SECRET_KEY`: Random 32+ byte secret for signed private file URLs.
- `EUROTOOLS_BASE_URL`: Public URL of the portal (for Gmail deep links, e.g. `https://eurotools.school.edu`).
- `EUROTOOLS_DB_PATH`: Path to SQLite database file when PostgreSQL is not configured (default `data/eurotools.db`).
- `EUROTOOLS_UPLOAD_DIR`: Private upload storage directory outside web root (default `data/private_uploads`).
- `EUROTOOLS_MAIL_TRANSPORT`: `fixture_mailbox` (dev/staging) or `smtp` (production).
- `EUROTOOLS_MAIL_SENDER`, `EUROTOOLS_SMTP_HOST`, `EUROTOOLS_SMTP_PORT`, `EUROTOOLS_SMTP_USER`, `EUROTOOLS_SMTP_PASSWORD`.
- `EUROTOOLS_COOKIE_SECURE`: Set to `1` behind HTTPS in production.
- `EUROTOOLS_INDUCTION_CUTOFF`: ISO-8601 IST timestamp (default `2026-12-26T00:00:00+05:30`).

## 2. Setup and Migration Commands
```powershell
# 1. Apply forward SQL migrations (idempotent)
python app.py init-db

# 2. Seed the 12 official induction cases only (for staging/prod without test roster)
python app.py seed --no-fixtures

# 2b. Or seed induction cases + clearly labelled development test fixtures
python app.py seed

# 3. Start portal + background mail worker
python app.py serve --host 127.0.0.1 --port 8000

# 4. Run mail queue worker once manually (if running externally)
python app.py worker

# 5. Backend-operator senior account password reset
python app.py reset-senior --council-id sumit.kumar --password "<new-strong-password>"
```

## 3. Pre-Migration Snapshot & Coordinated Restore
Always snapshot the database AND `data/private_uploads/` together before applying schema or data updates:
```powershell
python app.py backup --dest backups
```
To restore a snapshot:
1. Stop the web process and mail worker.
2. Restore both `eurotools.db` (remove any stale `-wal`/`-shm` sidecars) and `private_uploads/` from the same `backups/eurotools_snapshot_<timestamp>/` folder so database file pointers and stored binaries stay consistent.
3. Start the portal with outgoing mail paused (`POST /council/ops/mail/pause`) while reconciling any `ambiguous` mail events in `/council/ops`.

## 4. Incident Recovery & Migration-Compatible Rollback
- **Pause outgoing mail without losing events**: Open `/council/ops` and click **Pause outgoing mail**. Workflow changes continue writing `pending` events safely in the database; resume once reconciled.
- **Disable council routes**: Route `/council/*` to a maintenance response at the reverse proxy/router while leaving `/`, `/boards/grade-10`, and `/boards/grade-12` active.
- **Application rollback**: `migrations/001_initial_council.sql` uses additive tables/indexes (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`). Application code rollbacks within the same schema family do not require destructive `DROP` migrations; any future schema changes must add nullable columns or new tables first so previous application versions remain compatible during rollback.
- **Reconcile delivery before replay**: Inspect `ambiguous` mail rows in `/council/ops` against the provider send log and choose **Confirm sent** or **Requeue safely** before resuming the worker.
