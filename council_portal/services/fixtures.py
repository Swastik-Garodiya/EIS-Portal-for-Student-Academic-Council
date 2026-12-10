"""Remove dependencies of exact seeded identities using the application's declared FK graph."""

import re
from pathlib import Path
from council_portal.db import transaction
from council_portal.services import storage
from council_portal.fixture_ids import IDENTITIES


def clean_fixtures(conn, config):
    schema = (Path(__file__).resolve().parents[2] / "migrations/001_initial_council.sql").read_text()
    with transaction(conn):
        storage.storage_lock(conn)
        conn.execute("CREATE TEMP TABLE fixture_persons (person_id TEXT PRIMARY KEY)")
        for pid, login, sr in IDENTITIES:
            conn.execute(
                "INSERT INTO fixture_persons SELECT person_id FROM persons WHERE person_id=? AND council_id=? AND sr_number=?",
                (pid, login, sr),
            )
        count = conn.execute("SELECT count(*) AS n FROM fixture_persons").fetchone()["n"]
        # Restrict every descendant by a foreign key to an already identified fixture.
        selected = {"persons": "person_id"}
        deletes = []
        refs = []
        for name, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", schema, re.S):
            if (
                name.startswith("induction_")
                or name == "persons"
                or name in {"curriculum_books", "curriculum_chapters", "curriculum_concepts"}
            ):
                continue
            conditions = [
                f"{col} IN (SELECT {key} FROM fixture_{parent})"
                for col, parent, key in re.findall(r"^\s*(\w+) [^\n,]*?REFERENCES (\w+)\((\w+)\)", body, re.M)
                if parent in selected
            ]
            if not conditions:
                continue
            where = " OR ".join(conditions)
            primary = re.search(r"^\s*(\w+) (?:TEXT|INTEGER) PRIMARY KEY", body, re.M)
            if primary:
                key = primary.group(1)
                selected[name] = key
                conn.execute(f"CREATE TEMP TABLE fixture_{name} AS SELECT {key} FROM {name} WHERE {where}")
                where = f"{key} IN (SELECT {key} FROM fixture_{name})"
            # A former fixture may have reviewed or scheduled genuine work. Stop atomically
            # instead of deleting a real member's submission through that secondary link.
            owner = {
                "mentoring_requests": "originating_person_id",
                "mentoring_series": "assigned_mentor_id",
                "mentoring_meetings": "assigned_mentor_id",
                "curriculum_assignments": "curator_person_id",
                "chapter_tasks": "curator_person_id",
                "resource_items": "curator_person_id",
                "resource_item_versions": "created_by_person_id",
                "resource_submissions": "submitted_by_person_id",
                "observation_visits": "analyst_person_id",
                "observation_reports": "analyst_person_id",
            }.get(name)
            if (
                owner
                and conn.execute(
                    f"SELECT 1 FROM {name} WHERE ({where}) AND {owner} NOT IN (SELECT person_id FROM fixture_persons) LIMIT 1"
                ).fetchone()
            ):
                raise ValueError(f"Cleanup stopped. A fixture is linked to a real member's work in {name}.")
            if name == "resource_item_versions":
                refs = [
                    r["stored_file_path"]
                    for r in conn.execute(
                        f"SELECT stored_file_path FROM {name} WHERE ({where}) AND stored_file_path<>''"
                    ).fetchall()
                ]
            deletes.append(f"DELETE FROM {name} WHERE {where}")
        for statement in reversed(deletes):
            conn.execute(statement)
        conn.execute(
            "DELETE FROM curriculum_previews WHERE person_id IN (SELECT person_id FROM fixture_persons)"
        )
        conn.execute("DELETE FROM persons WHERE person_id IN (SELECT person_id FROM fixture_persons)")
        storage.queue_deletions(conn, refs)
        for name in reversed(list(selected)):
            conn.execute(f"DROP TABLE fixture_{name}")
    storage.flush_deletions(conn, config)
    return count
