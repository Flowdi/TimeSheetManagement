import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

from timesheet.database import Database


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "source.db")
        with self.db.connect() as connection:
            connection.execute(
                "INSERT INTO audit_log(action,details,created_at) VALUES(?,?,?)",
                ("test", "Sicherungsinhalt", self.db.now()),
            )

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_is_complete_and_independent(self):
        target = self.db.backup(self.root / "backup.db")
        with self.db.connect() as connection:
            connection.execute("DELETE FROM audit_log")
        with closing(sqlite3.connect(target)) as connection:
            self.assertEqual(connection.execute("SELECT details FROM audit_log").fetchone()[0], "Sicherungsinhalt")
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_failed_backup_can_be_retried_at_same_path(self):
        target = self.root / "backup.db"
        with patch.object(self.db, "_backup_integrity", return_value="unreadable"):
            with self.assertRaisesRegex(ValueError, "Integritätsprüfung"):
                self.db.backup(target)
        self.assertFalse(target.exists())
        self.assertEqual(self.db.backup(target), target)

    def test_empty_daily_backup_is_reported_as_invalid(self):
        day = date(2026, 12, 1)
        target = self.root / "timesheet-auto-20261201.db"
        target.touch()
        with self.assertRaisesRegex(ValueError, "ungültig"):
            self.db.daily_backup(self.root, day)
        self.assertEqual(self.db.automatic_backups(self.root)[0]["integrity"], "unreadable")
        self.assertEqual(target.stat().st_size, 0)

    def test_backup_rejects_source_and_existing_file(self):
        with self.assertRaisesRegex(ValueError, "aktive Datenbank"):
            self.db.backup(self.db.path)
        target = self.db.backup(self.root / "backup.db")
        with self.assertRaisesRegex(ValueError, "existiert bereits"):
            self.db.backup(target)

    def test_daily_backup_is_verified_and_idempotent(self):
        backup_day = date(2026, 10, 30)
        target, created = self.db.daily_backup(self.root / "automatic", backup_day)
        repeated_target, repeated_created = self.db.daily_backup(
            self.root / "automatic", backup_day
        )

        self.assertTrue(created)
        self.assertFalse(repeated_created)
        self.assertEqual(target, repeated_target)
        self.assertEqual(target.name, "timesheet-auto-20261030.db")
        with closing(sqlite3.connect(target)) as connection:
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_daily_backup_retention_removes_only_old_generated_files(self):
        directory = self.root / "automatic"
        for day in (date(2026, 10, 28), date(2026, 10, 29), date(2026, 10, 30)):
            self.db.daily_backup(directory, day)
        unrelated = directory / "timesheet-auto-not-a-date.db"
        unrelated.write_text("nicht löschen", encoding="utf-8")

        removed = self.db.prune_daily_backups(directory, retain=2)

        self.assertEqual([path.name for path in removed], ["timesheet-auto-20261028.db"])
        self.assertTrue((directory / "timesheet-auto-20261029.db").exists())
        self.assertTrue((directory / "timesheet-auto-20261030.db").exists())
        self.assertTrue(unrelated.exists())

    def test_daily_backup_retention_validates_limit(self):
        with self.assertRaises(ValueError):
            self.db.prune_daily_backups(self.root, retain=0)

    def test_inventory_and_rotation_ignore_noncanonical_files_and_directories(self):
        older = self.root / "timesheet-auto-2026111.db"
        older.touch()
        directory = self.root / "timesheet-auto-20261102.db"
        directory.mkdir()
        target, _ = self.db.daily_backup(self.root, date(2026, 12, 16))

        self.assertEqual(self.db.prune_daily_backups(self.root, retain=1), [])
        self.assertEqual([item["name"] for item in self.db.automatic_backups(self.root)], [target.name])
        self.assertTrue(older.is_file())
        self.assertTrue(directory.is_dir())

    def test_daily_backup_rejects_live_database_with_backup_filename(self):
        database = Database(self.root / "timesheet-auto-20261216.db")
        with self.assertRaisesRegex(ValueError, "Sicherungspfad"):
            database.daily_backup(self.root, date(2026, 12, 16))
        database.daily_backup(self.root, date(2026, 12, 17))
        self.assertEqual(database.prune_daily_backups(self.root, retain=1), [])
        self.assertTrue(database.path.is_file())

    def test_automatic_backup_inventory_reports_integrity_and_ignores_other_files(self):
        directory = self.root / "automatic"
        self.db.daily_backup(directory, date(2026, 10, 29))
        self.db.daily_backup(directory, date(2026, 10, 30))
        (directory / "timesheet-auto-invalid.db").write_text("ignorieren", encoding="utf-8")
        (directory / "timesheet-auto-20261028.db").write_text("defekt", encoding="utf-8")

        backups = self.db.automatic_backups(directory)

        self.assertEqual(
            [item["name"] for item in backups],
            [
                "timesheet-auto-20261030.db",
                "timesheet-auto-20261029.db",
                "timesheet-auto-20261028.db",
            ],
        )
        self.assertEqual(backups[0]["integrity"], "ok")
        self.assertGreater(backups[0]["size_bytes"], 0)
        self.assertEqual(backups[2]["integrity"], "unreadable")

    def test_database_diagnostics_report_integrity_and_size(self):
        result = self.db.diagnostics()
        self.assertEqual(result["integrity"], "ok")
        self.assertEqual(result["foreign_key_errors"], 0)
        self.assertIn(result["journal_mode"], {"delete", "wal", "memory"})
        self.assertGreater(result["size_bytes"], 0)

    def test_period_closure_schema_allows_only_one_entry_per_month(self):
        with self.db.connect() as connection:
            user_id = connection.execute(
                """INSERT INTO users(username,display_name,password_hash,role,created_at)
                   VALUES('admin','Admin','hash','admin',?)""",
                (self.db.now(),),
            ).lastrowid
            connection.execute(
                "INSERT INTO period_closures VALUES(2026,10,?,?)",
                (user_id, self.db.now()),
            )
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO period_closures VALUES(2026,10,?,?)",
                    (user_id, self.db.now()),
                )

    def test_existing_users_receive_default_allowances(self):
        legacy_path = self.root / "legacy.db"
        with closing(sqlite3.connect(legacy_path)) as connection:
            connection.execute(
                """CREATE TABLE users (
                    id INTEGER PRIMARY KEY, username TEXT, display_name TEXT,
                    password_hash TEXT, role TEXT, active INTEGER, created_at TEXT
                )"""
            )
            connection.execute(
                "INSERT INTO users VALUES(1,'anna','Anna','hash','employee',1,'2026-01-01')"
            )
            connection.commit()

        migrated = Database(legacy_path)

        with migrated.connect() as connection:
            user = connection.execute(
                """SELECT annual_vacation_days,daily_target_minutes
                   FROM users WHERE id=1"""
            ).fetchone()
        self.assertEqual(user["annual_vacation_days"], 30)
        self.assertEqual(user["daily_target_minutes"], 480)

    def test_existing_absence_requests_survive_sick_leave_migration(self):
        legacy_path = self.root / "legacy-absence.db"
        with closing(sqlite3.connect(legacy_path)) as connection:
            connection.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY);
                INSERT INTO users VALUES(1);
                CREATE TABLE absence_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id),
                    absence_type TEXT NOT NULL CHECK(absence_type IN ('vacation','holiday','overtime_reduction')),
                    start_date TEXT NOT NULL, end_date TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    reviewed_by INTEGER REFERENCES users(id), reviewed_at TEXT,
                    created_at TEXT NOT NULL
                );
                INSERT INTO absence_requests
                VALUES(1,1,'vacation','2026-08-01','2026-08-02','Erholung','approved',NULL,NULL,'2026-01-01');
            """)

        migrated = Database(legacy_path)

        with migrated.connect() as connection:
            existing = connection.execute(
                "SELECT absence_type,reason FROM absence_requests WHERE id=1"
            ).fetchone()
            connection.execute(
                """INSERT INTO absence_requests(
                       user_id,absence_type,start_date,end_date,created_at
                   ) VALUES(1,'sick_leave','2026-09-01','2026-09-01','2026-01-01')"""
            )
        self.assertEqual(tuple(existing), ("vacation", "Erholung"))
