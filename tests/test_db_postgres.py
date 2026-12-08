"""Tests for PostgreSQL configuration, SQL dialect translation, and schema parity."""

from __future__ import annotations

import re
import unittest

from council_portal.config import MIGRATIONS_DIR, PortalConfig
from council_portal.db import split_sql_statements, translate_sql_for_postgres


class TestPostgresSupport(unittest.TestCase):
    def test_config_detects_postgres_url(self) -> None:
        cfg_pg = PortalConfig(database_url="postgresql://user:pass@localhost:5432/eurotools")
        self.assertTrue(cfg_pg.is_postgres)

        cfg_pg_short = PortalConfig(database_url="postgres://user:pass@db.example.com:5432/eurotools")
        self.assertTrue(cfg_pg_short.is_postgres)

        cfg_sqlite = PortalConfig(database_url="")
        self.assertFalse(cfg_sqlite.is_postgres)

    def test_translate_sql_for_postgres_preserves_literals(self) -> None:
        sql = "SELECT * FROM persons WHERE council_id = ? AND note != '?' AND pct LIKE '100%'"
        translated = translate_sql_for_postgres(sql)
        self.assertEqual(translated, "SELECT * FROM persons WHERE council_id = %s AND note != '?' AND pct LIKE '100%'")

        sql_escaped_quote = "SELECT 'it''s ?' AS literal, id FROM t WHERE id = ? AND ratio = 50%"
        self.assertEqual(
            translate_sql_for_postgres(sql_escaped_quote),
            "SELECT 'it''s ?' AS literal, id FROM t WHERE id = %s AND ratio = 50%%",
        )

    def test_postgres_migration_schema_matches_sqlite_tables_and_indexes(self) -> None:
        sqlite_sql = (MIGRATIONS_DIR / "001_initial_council.sql").read_text(encoding="utf-8")
        pg_sql = (MIGRATIONS_DIR / "postgres" / "001_initial_council.sql").read_text(encoding="utf-8")

        table_re = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+)", re.IGNORECASE)
        index_re = re.compile(r"CREATE INDEX IF NOT EXISTS (\w+)", re.IGNORECASE)

        self.assertEqual(table_re.findall(pg_sql), table_re.findall(sqlite_sql))
        self.assertEqual(index_re.findall(pg_sql), index_re.findall(sqlite_sql))

        stmts = split_sql_statements(pg_sql)
        self.assertGreater(len(stmts), 25)
        self.assertNotIn("AUTOINCREMENT", pg_sql.upper())
        self.assertIn("BIGSERIAL PRIMARY KEY", pg_sql.upper())
