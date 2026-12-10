# Database and storage operations

Set `DATABASE_URL` to the Neon connection string. `DATABASE_URL_UNPOOLED` is the direct connection for migration work. Local development supports `EUROTOOLS_DATABASE_URL` and SQLite at `EUROTOOLS_DB_PATH`. Set `EUROTOOLS_COOKIE_SECURE=1` behind HTTPS and `EUROTOOLS_BASE_URL` to the portal origin for notification links.

## Upgrade

1. Take a database snapshot with `python app.py backup --dest backups` or the Neon backup facility. Save any historical analyst induction work needed for archival before this upgrade.
2. Run `python app.py init-db`. Both backends record numbered migrations transactionally. Migration 002 adds password reset state, preview and assignment metadata, structured reports and feedback. It normalizes timetable period names and removes the obsolete induction tables. Existing curriculum books, chapters and concepts retain their original values.
3. Restart the existing portal service. Verify `/login`, first-password change, member navigation and Calendar.
4. Run `python app.py clean-fixtures` when ready to remove the historical demo roster and dependent work.

## Files and delivery

Set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_STORAGE_BUCKET` for a public object bucket. The application stores per-object permanent URLs. Keep the service role key on the server. Run `python app.py cleanup-storage` to reconcile unreferenced objects within the current database namespace.

Configure Gmail with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_APP_PASSWORD` and `SMTP_FROM_NAME`. Port 587 uses STARTTLS and port 465 uses implicit TLS. OTPs expire after ten minutes. Delivery failures are logged. Scheduling writes notification jobs in the same database transaction as the assignment.

## Restore

Stop the web service and worker before restoration. Restore the pre-upgrade database snapshot and corresponding object-storage backup together, then restart the matching application version. A database snapshot contains file metadata. Restoring deleted file contents requires the storage backup.
