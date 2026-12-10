# EIS Student Academic Council Portal

This WSGI application serves council members in Grades 6–12. Open `/login` with a registered Gmail User ID. On first login the member chooses a new password and lands on My Activity.

## Run

```sh
python -m pip install -r requirements.txt
python app.py init-db
python app.py serve --host 127.0.0.1 --port 8000
```

The existing service entry point remains `app.py serve`. Forward the site root and static files through the existing reverse proxy. The server runs a background mail worker. A one-time worker run is available with `python app.py worker`.

## Manage members

```sh
python app.py create-user --role "<official post>" --sr-no "<SR number>" --user-id "<registered Gmail>" --name "Swastik Agarwal" --grade "<6–12>" --section "<A–D>" --password "<initial password>"
python app.py clean-fixtures
```

Use President, Academic Head or General Secretary for an admin. The create command accepts an official post label or its internal role code. The cleanup command identifies historical fixtures by the seeded person ID, SR number and login together. It removes their dependent operational records and leaves catalog rows in place.

## Workflows

Each member sees My Activity and a weekly Calendar. Secretaries manage their own area. Admins also manage Council Members and download the three separate CSVs from Review. Customize observation and mentoring feedback prompts in `council_portal/question_configs.py`. Existing responses retain their question text.

Academic Resources accepts local CSV, XLSX and XLS curriculum files. The four headers are Grade, Subject, Chapter Title and Subtopic. Previewing a file stages it for the importing account. Committing it adds missing catalog entries.

## Verification

```sh
python scripts/extract_logo.py
python -m unittest discover -v
```

Tests use temporary SQLite databases by default. For integration tests against a local PostgreSQL server, set `EUROTOOLS_TEST_POSTGRES=1` and `EUROTOOLS_DATABASE_URL` to a test database where the account can create temporary test schemas.
