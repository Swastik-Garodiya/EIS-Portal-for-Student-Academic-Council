import io
import unittest
from openpyxl import Workbook
from council_portal.services.catalog import parse_file
from council_portal.services.fixtures import clean_fixtures
from council_portal.db import apply_migrations, get_connection
from council_portal.security import validate_upload_file
from tests.test_helpers import make_test_env


class SafetyTests(unittest.TestCase):
    def test_migration_cleanup_and_catalog_preservation(self):
        cfg, app, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        conn = get_connection(cfg)
        self.addCleanup(conn.close)
        conn.execute(
            "INSERT INTO curriculum_books(book_id,academic_year,grade,subject,book_or_part,created_at,updated_at) VALUES ('old','2026-27',3,'Science','Part A','old','old')"
        )
        conn.execute(
            "INSERT INTO persons(person_id,sr_number,full_name,email,created_at,updated_at) VALUES ('PER-GS-01','EIS-2026-0003','Fixture','ananya.shekhawat@eis-sikar.example.edu','','')"
        )
        conn.execute("INSERT INTO sessions(session_id,person_id,csrf_token,created_at,expires_at) VALUES ('s','PER-GS-01','token','','')")
        self.assertEqual(clean_fixtures(conn, cfg), 1)
        self.assertEqual(clean_fixtures(conn, cfg), 0)
        self.assertEqual(apply_migrations(cfg), [])
        self.assertEqual(
            conn.execute("SELECT updated_at FROM curriculum_books WHERE book_id='old'").fetchone()[
                "updated_at"
            ],
            "old",
        )

    def test_excel_and_grade_validation(self):
        wb = Workbook()
        wb.active.append(["Subject", "Subtopic", "Chapter Title", "Grade"])
        wb.active.append(["Math", "Numbers", "Integers", 6])
        data = io.BytesIO()
        wb.save(data)
        self.assertEqual(parse_file("test.xlsx", data.getvalue()), [[6, "Math", "Integers", "Numbers"]])
        with self.assertRaises(ValueError):
            parse_file("test.csv", b"grade,subject,chapter,subtopic\n5,Math,Numbers,One")

    def test_active_files(self):
        for name, data in [("bad.exe", b"MZ"), ("bad.pdf", b"<script>"), ("bad.jpg", b"#!/bin/sh")]:
            with self.assertRaises(ValueError):
                validate_upload_file(name, data)

    def test_upgrade_preserves_every_existing_catalog_value(self):
        import shutil
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from council_portal.config import MIGRATIONS_DIR

        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / "postgres").mkdir()
            for relative in ("001_initial_council.sql", "postgres/001_initial_council.sql"):
                shutil.copy(MIGRATIONS_DIR / relative, root / relative)
            with patch("council_portal.db.MIGRATIONS_DIR", root):
                cfg, _, guard = make_test_env()
            self.addCleanup(guard.cleanup)
        conn = get_connection(cfg)
        self.addCleanup(conn.close)
        conn.execute(
            """INSERT INTO persons
               (person_id,sr_number,council_id,full_name,email,password_hash,created_at,updated_at)
               VALUES ('member','SR-1','old-login','Council Member','member@gmail.com','old-hash','created','updated')"""
        )
        conn.execute(
            """INSERT INTO role_assignments
               (assignment_id,person_id,academic_year,role_code,cell,created_at,updated_at)
               VALUES ('post','member','2026-27','academic_head','Leadership','created','updated')"""
        )
        conn.execute(
            """INSERT INTO sessions (session_id,person_id,csrf_token,created_at,expires_at)
               VALUES ('legacy-session','member','old-token','created','expires'),
                      ('google-session','member','google-token','created','expires')"""
        )
        conn.execute(
            """INSERT INTO audit_logs (created_at,actor_person_id,action,entity_type,entity_id,summary)
               VALUES ('created','member','login','session','google-session','Signed in with Google')"""
        )
        conn.execute(
            "INSERT INTO curriculum_books(book_id,academic_year,grade,subject,book_or_part,created_at,updated_at) VALUES ('b','2026-27',7,'Science','Part 1','original','original')"
        )
        conn.execute(
            "INSERT INTO curriculum_chapters(chapter_id,book_id,chapter_order,chapter_title,created_at,updated_at) VALUES ('c','b',1,'Life','original','original')"
        )
        conn.execute(
            "INSERT INTO curriculum_concepts(concept_id,chapter_id,concept_order,concept_title,created_at,updated_at) VALUES ('k','c',1,'Cell','original','original')"
        )

        def catalog():
            return [
                dict(conn.execute(f"SELECT * FROM {t}").fetchone())
                for t in ("curriculum_books", "curriculum_chapters", "curriculum_concepts")
            ]

        before = catalog()
        self.assertEqual(apply_migrations(cfg), ["002_council_portal.sql", "003_initial_tasks.sql", "004_session_rating.sql",
                                                 "005_tutor_test.sql", "006_portal_access.sql", "007_google_only_login.sql"])
        self.assertEqual(apply_migrations(cfg), [])
        self.assertEqual(catalog(), before)
        member = dict(conn.execute("SELECT * FROM persons WHERE person_id='member'").fetchone())
        self.assertEqual(member["email"], "member@gmail.com")
        self.assertEqual(member["updated_at"], "updated")
        self.assertFalse({"council_id", "password_hash", "must_change_password", "must_reset_password"} & member.keys())
        self.assertEqual(conn.execute("SELECT person_id FROM role_assignments").fetchone()["person_id"], "member")
        self.assertEqual([row["session_id"] for row in conn.execute("SELECT session_id FROM sessions").fetchall()],
                         ["google-session"])
        if conn.dialect == "postgres":
            removed = conn.execute("SELECT to_regclass('induction_cases') AS name").fetchone()["name"]
        else:
            removed = conn.execute("SELECT name FROM sqlite_master WHERE name='induction_cases'").fetchone()
        self.assertIsNone(removed)
