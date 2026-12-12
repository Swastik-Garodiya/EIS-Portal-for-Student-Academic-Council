"""Tests for bulk curriculum import performance/correctness and DB helper utilities."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from council_portal.config import PortalConfig
from council_portal.db import apply_migrations, get_connection, utc_now_iso
from council_portal.services.catalog import commit_preview, parse_file


class TestCatalogBulkImport(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.config = PortalConfig(db_path=self.db_path, database_url="", academic_year="2026-27")
        apply_migrations(self.config)
        self.conn = get_connection(self.config)
        self.person_id = uuid4().hex
        now = utc_now_iso()
        self.conn.execute(
            """INSERT INTO persons (
                person_id, sr_number, council_id, full_name, email,
                password_hash, is_active, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                self.person_id,
                "SR-001",
                "res_sec",
                "Test Secretary",
                "res@example.com",
                "hash",
                1,
                now,
                now,
            ),
        )

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def _make_req(self) -> SimpleNamespace:
        return SimpleNamespace(
            conn=self.conn,
            config=self.config,
            ctx=SimpleNamespace(person_id=self.person_id),
        )

    def test_bulk_commit_preview_250_rows_and_extend_existing(self) -> None:
        lines = ["Grade,Subject,Chapter Title,Subtopic"]
        for i in range(1, 251):
            grade = 6 + (i % 7)
            subject = f"Subject {i % 5}"
            chapter = f"Chapter {i % 20}"
            subtopic = f"Subtopic {i}"
            lines.append(f"{grade},{subject},{chapter},{subtopic}")
        # Add duplicate row (case-insensitive) to ensure deduplication
        lines.append("7,subject 1,chapter 1,subtopic 1")
        csv_bytes = "\n".join(lines).encode("utf-8")

        rows = parse_file("curriculum.csv", csv_bytes)
        self.assertEqual(len(rows), 251)

        token1 = uuid4().hex
        self.conn.execute(
            "INSERT INTO curriculum_previews VALUES (?,?,?,?)",
            (token1, self.person_id, json.dumps(rows), utc_now_iso()),
        )
        req = self._make_req()
        commit_preview(req, token1)

        # Preview should be deleted and import run recorded
        self.assertIsNone(
            self.conn.execute("SELECT 1 FROM curriculum_previews WHERE token=?", (token1,)).fetchone()
        )
        run = self.conn.execute("SELECT summary_json FROM curriculum_import_runs").fetchone()
        summary1 = json.loads(run["summary_json"])
        self.assertEqual(summary1["subtopics_added"], 250)
        self.assertEqual(summary1["chapters_updated"], 0)
        self.assertGreater(summary1["subjects_added"], 0)
        self.assertGreater(summary1["chapters_added"], 0)

        # Second import extending an existing chapter with a new subtopic
        rows2 = [[7, "Subject 1", "Chapter 1", "Brand New Subtopic"]]
        token2 = uuid4().hex
        self.conn.execute(
            "INSERT INTO curriculum_previews VALUES (?,?,?,?)",
            (token2, self.person_id, json.dumps(rows2), utc_now_iso()),
        )
        commit_preview(req, token2)
        runs = self.conn.execute(
            "SELECT summary_json FROM curriculum_import_runs ORDER BY rowid DESC"
        ).fetchall()
        summary2 = json.loads(runs[0]["summary_json"])
        self.assertEqual(summary2["subjects_added"], 0)
        self.assertEqual(summary2["chapters_added"], 0)
        self.assertEqual(summary2["chapters_updated"], 1)
        self.assertEqual(summary2["subtopics_added"], 1)

    def test_postgres_pool_reuses_healthy_connections(self) -> None:
        from unittest.mock import patch
        from council_portal import db as db_mod

        fake_url = "postgresql://user:pass@localhost:5432/test_pool_db"
        created_raws = []

        class FakeRaw:
            def __init__(self) -> None:
                self.closed = False
                self.broken = False
                self.info = SimpleNamespace(transaction_status=0)

            def close(self) -> None:
                self.closed = True

            def rollback(self) -> None:
                self.info.transaction_status = 0

        def fake_open(url: str) -> FakeRaw:
            raw = FakeRaw()
            created_raws.append(raw)
            return raw

        with patch.object(db_mod, "_open_postgres_raw", side_effect=fake_open):
            cfg = PortalConfig(db_path=self.db_path, database_url=fake_url)
            c1 = get_connection(cfg)
            c1.close()
            c2 = get_connection(cfg)
            c2.close()
            self.assertEqual(len(created_raws), 1)
            self.assertFalse(created_raws[0].closed)
            # Clean up pool entry
            db_mod._get_pg_pool(fake_url).get_nowait()


if __name__ == "__main__":
    unittest.main()
