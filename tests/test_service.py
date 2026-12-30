from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from timesheet.database import Database
from timesheet.service import (
    TimeSheetService,
    break_reminder,
    count_weekdays,
    required_break_minutes,
    rest_period_violations,
    summarize_events,
)


class ServiceTests(unittest.TestCase):
    def test_weekday_count_accepts_the_maximum_date(self):
        self.assertEqual(count_weekdays(date(9999, 12, 27), date.max), 5)

    def test_odd_work_minutes_survive_correction_approval(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        user_id = self.user["id"]
        self.service.request_correction(user_id, "2026-10-05", "08:00", "16:31", 30, "Nachtrag")
        request = self.service.list_corrections(user_id)[0]
        self.service.review_correction(request["id"], admin["id"], "approved")
        summary = summarize_events(self.service.events_for_day(user_id, date(2026, 10, 5)))
        self.assertEqual((summary.work_minutes, summary.break_minutes), (481, 30))

    def test_earlier_booking_is_rejected_without_writing(self):
        user_id = self.user["id"]
        day = date(2026, 10, 5)
        self.service.record_event(user_id, "work_start", datetime(2026, 10, 5, 9))
        with self.assertRaisesRegex(ValueError, "vor der letzten Buchung"):
            self.service.record_event(user_id, "break_start", datetime(2026, 10, 5, 8))
        events = self.service.events_for_day(user_id, day)
        self.assertEqual([event["event_type"] for event in events], ["work_start"])
        self.assertIsNotNone(datetime.fromisoformat(events[0]["occurred_at"]).utcoffset())

    def test_booking_uses_recorded_date_at_midnight(self):
        user_id = self.user["id"]
        start = datetime.fromisoformat("2026-10-05T00:00:00+05:00")
        self.service.record_event(user_id, "work_start", start)
        self.assertEqual(len(self.service.events_for_day(user_id, start.date())), 1)
        self.assertEqual(self.service.events_for_day(user_id, date(2026, 10, 4)), [])

    def test_correction_rejects_unrepresentable_times_and_breaks(self):
        user_id = self.user["id"]
        for start in ("08:00:30", "08:00+02:00"):
            with self.subTest(start=start), self.assertRaisesRegex(ValueError, "HH:MM"):
                self.service.request_correction(user_id, "2026-09-03", start, "16:30", 30, "Nachtrag")
        for pause in (True, 30.5):
            with self.subTest(pause=pause), self.assertRaisesRegex(ValueError, "Minutenzahl"):
                self.service.request_correction(user_id, "2026-09-03", "08:00", "16:30", pause, "Nachtrag")
        self.assertEqual(self.service.list_corrections(user_id), [])

    def test_absence_dates_accept_surrounding_whitespace(self):
        self.service.request_absence(self.user["id"], "vacation", " 2026-09-01 ", "2026-09-02 ")
        self.assertEqual(self.service.list_absences(self.user["id"])[0]["start_date"], "2026-09-01")
        with self.assertRaisesRegex(ValueError, "JJJJ-MM-TT"):
            self.service.request_absence(self.user["id"], "vacation", "31.09.2026", "2026-10-01")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "test.db")
        self.service = TimeSheetService(self.db)
        self.service.create_user("anna", "Anna", "Sicher123!", "employee")
        self.user = self.service.authenticate("anna", "Sicher123!")

    def tearDown(self):
        self.temp.cleanup()

    def test_authentication(self):
        self.assertIsNotNone(self.user)
        self.assertIsNone(self.service.authenticate("anna", "falsch"))

    def test_monthly_report_does_not_count_future_hours_in_open_shift(self):
        from unittest.mock import patch

        start = datetime(2026, 12, 4, 8).astimezone()
        now = datetime(2026, 12, 4, 10).astimezone()
        self.service.record_event(self.user["id"], "work_start", start)

        with patch("timesheet.service.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            rows = self.service.report(2026, 12)

        self.assertEqual(rows[0]["work_minutes"], 120)

    def test_break_reminder_warns_before_and_after_six_hours(self):
        events = [{"event_type": "work_start", "occurred_at": "2026-11-02T08:00:00+01:00"}]
        upcoming = break_reminder(
            events, datetime.fromisoformat("2026-11-02T13:30:00+01:00")
        )
        overdue = break_reminder(
            events, datetime.fromisoformat("2026-11-02T14:00:00+01:00")
        )
        self.assertEqual(upcoming.level, "upcoming")
        self.assertEqual(upcoming.continuous_minutes, 330)
        later = break_reminder(events, datetime.fromisoformat("2026-11-02T13:55:00+01:00"))
        self.assertIn("spätestens 5 Minuten", later.message)
        self.assertEqual(overdue.level, "overdue")
        self.assertEqual(overdue.continuous_minutes, 360)

    def test_break_reminder_resets_during_and_after_break(self):
        in_break = [
            {"event_type": "work_start", "occurred_at": "2026-11-02T08:00:00+01:00"},
            {"event_type": "break_start", "occurred_at": "2026-11-02T13:45:00+01:00"},
        ]
        resumed = in_break + [
            {"event_type": "break_end", "occurred_at": "2026-11-02T14:15:00+01:00"}
        ]
        now = datetime.fromisoformat("2026-11-02T14:30:00+01:00")
        self.assertIsNone(break_reminder(in_break, now))
        self.assertIsNone(break_reminder(resumed, now))

    def test_break_reminder_supports_validated_custom_notice(self):
        events = [{"event_type": "work_start", "occurred_at": "2026-11-02T08:00:00+01:00"}]
        before = datetime.fromisoformat("2026-11-02T13:44:00+01:00")
        threshold = datetime.fromisoformat("2026-11-02T13:45:00+01:00")
        self.assertIsNone(break_reminder(events, before, upcoming_notice_minutes=15))
        self.assertEqual(
            break_reminder(events, threshold, upcoming_notice_minutes=15).level,
            "upcoming",
        )
        for invalid in (4, 61, "viel"):
            with self.assertRaises(ValueError):
                break_reminder(events, threshold, upcoming_notice_minutes=invalid)

    def test_database_backup_requires_admin_and_is_audited(self):
        target = Path(self.temp.name) / "backup.db"
        with self.assertRaises(PermissionError):
            self.service.backup_database(target, self.user["id"])
        self.assertFalse(target.exists())
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.backup_database(target, admin["id"])
        self.assertTrue(target.exists())
        entries = self.service.list_audit_entries(admin["id"])
        self.assertEqual(entries[0]["action"], "database_backup")

    def test_automatic_backup_inventory_requires_admin(self):
        directory = Path(self.temp.name) / "automatic"
        self.db.daily_backup(directory)
        with self.assertRaises(PermissionError):
            self.service.automatic_backup_inventory(directory, self.user["id"])

        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        backups = self.service.automatic_backup_inventory(directory, admin["id"])

        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0]["integrity"], "ok")

    def test_system_diagnostics_requires_admin_and_summarizes_data(self):
        with self.assertRaises(PermissionError):
            self.service.system_diagnostics(self.user["id"])

        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        diagnostics = self.service.system_diagnostics(admin["id"])

        self.assertEqual(diagnostics["integrity"], "ok")
        self.assertEqual(diagnostics["foreign_key_errors"], 0)
        self.assertEqual(diagnostics["active_users"], 2)
        self.assertEqual(diagnostics["total_users"], 2)
        self.assertEqual(diagnostics["time_events"], 0)
        self.assertEqual(diagnostics["pending_absences"], 0)
        self.assertEqual(diagnostics["pending_corrections"], 0)
        self.assertEqual(diagnostics["sync"], {"pending": 0, "failed": 0, "synced": 0})

    def test_user_creation_rejects_duplicate_username(self):
        with self.assertRaisesRegex(ValueError, "bereits vergeben"):
            self.service.create_user("ANNA", "Andere Anna", "Sicher456!", "employee")
        self.assertEqual(len(self.service.list_users()), 1)

    def test_user_creation_rejects_unknown_role(self):
        with self.assertRaisesRegex(ValueError, "Ungültige Benutzerrolle"):
            self.service.create_user("extern", "Externe Person", "Sicher456!", "owner")
        self.assertEqual(len(self.service.list_users()), 1)

    def test_admin_user_creation_is_audited(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.create_user(
            "berta", "Berta", "Sicher456!", "employee", actor_user_id=admin["id"]
        )
        entry = self.db.rows(
            "SELECT action,details FROM audit_log WHERE actor_user_id=? ORDER BY id DESC",
            (admin["id"],),
        )[0]
        self.assertEqual(entry["action"], "user_created")
        self.assertIn("berta", entry["details"])
        self.assertIn("employee", entry["details"])

    def test_admin_can_deactivate_and_reactivate_user(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_user_active(self.user["id"], False, admin["id"])
        self.assertIsNone(self.service.authenticate("anna", "Sicher123!"))
        self.service.set_user_active(self.user["id"], True, admin["id"])
        self.assertIsNotNone(self.service.authenticate("anna", "Sicher123!"))
        entries = self.db.rows(
            "SELECT action,details FROM audit_log WHERE actor_user_id=? ORDER BY id",
            (admin["id"],),
        )
        self.assertEqual([row["action"] for row in entries], ["user_status_changed"] * 2)
        self.assertIn("deaktiviert", entries[0]["details"])
        self.assertIn("aktiviert", entries[1]["details"])

    def test_user_status_change_requires_admin_and_prevents_self_deactivation(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        with self.assertRaisesRegex(PermissionError, "Administratorkonto"):
            self.service.set_user_active(admin["id"], False, self.user["id"])
        with self.assertRaisesRegex(ValueError, "eigene Administratorkonto"):
            self.service.set_user_active(admin["id"], False, admin["id"])
        self.assertIsNotNone(self.service.authenticate("admin", "Sicher123!"))

    def test_admin_can_promote_and_demote_another_user(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_user_role(self.user["id"], "admin", admin["id"])
        self.assertEqual(self.service.authenticate("anna", "Sicher123!")["role"], "admin")
        self.service.set_user_role(self.user["id"], "employee", admin["id"])
        self.assertEqual(self.service.authenticate("anna", "Sicher123!")["role"], "employee")
        self.assertEqual(self.service.list_audit_entries(admin["id"])[0]["action"], "user_role_changed")

    def test_admin_can_change_vacation_allowance_and_change_is_audited(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")

        self.service.set_vacation_allowance(self.user["id"], 28, admin["id"])

        employee = next(row for row in self.service.list_users() if row["id"] == self.user["id"])
        self.assertEqual(employee["annual_vacation_days"], 28)
        entry = self.service.list_audit_entries(admin["id"])[0]
        self.assertEqual(entry["action"], "vacation_allowance_changed")
        self.assertIn("28 Tage", entry["details"])

    def test_admin_can_change_daily_target_and_change_is_audited(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")

        self.service.set_daily_target_minutes(self.user["id"], 450, admin["id"])

        employee = next(row for row in self.service.list_users() if row["id"] == self.user["id"])
        self.assertEqual(employee["daily_target_minutes"], 450)
        entry = self.service.list_audit_entries(admin["id"])[0]
        self.assertEqual(entry["action"], "daily_target_changed")
        self.assertIn("07:30 h", entry["details"])

    def test_daily_target_requires_admin_and_valid_minutes(self):
        with self.assertRaises(PermissionError):
            self.service.set_daily_target_minutes(self.user["id"], 450, self.user["id"])
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        for value in (0, 1441, "acht"):
            with self.assertRaises(ValueError):
                self.service.set_daily_target_minutes(self.user["id"], value, admin["id"])

    def test_admin_can_close_and_reopen_month_with_audit_entries(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        with self.assertRaises(PermissionError):
            self.service.set_period_closed(2026, 10, True, self.user["id"])

        self.service.set_period_closed(2026, 10, True, admin["id"])
        closure = self.service.period_closure(2026, 10)
        self.assertEqual(closure["closed_by_name"], "Admin")
        self.service.set_period_closed(2026, 10, False, admin["id"])

        self.assertIsNone(self.service.period_closure(2026, 10))
        actions = [entry["action"] for entry in self.service.list_audit_entries(admin["id"])]
        self.assertEqual(actions[:2], ["period_reopened", "period_closed"])

    def test_month_closure_rejects_duplicate_state_and_invalid_period(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_period_closed(2026, 10, True, admin["id"])
        with self.assertRaisesRegex(ValueError, "bereits abgeschlossen"):
            self.service.set_period_closed(2026, 10, True, admin["id"])
        with self.assertRaisesRegex(ValueError, "zwischen 1 und 12"):
            self.service.period_closure(2026, 13)

    def test_closed_month_blocks_time_events_and_correction_requests(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_period_closed(2026, 10, True, admin["id"])

        with self.assertRaisesRegex(ValueError, "abgeschlossen"):
            self.service.record_event(
                self.user["id"], "work_start", datetime.fromisoformat("2026-10-05T08:00:00+02:00")
            )
        with self.assertRaisesRegex(ValueError, "abgeschlossen"):
            self.service.request_correction(
                self.user["id"], "2026-10-05", "08:00", "16:30", 30, "Nachtrag"
            )

    def test_closed_month_blocks_approval_but_allows_rejection(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-10-05", "2026-10-06"
        )
        request = self.service.list_absences(self.user["id"], pending_only=True)[0]
        self.service.set_period_closed(2026, 10, True, admin["id"])

        with self.assertRaisesRegex(ValueError, "abgeschlossen"):
            self.service.review_absence(request["id"], admin["id"], "approved")
        self.service.review_absence(request["id"], admin["id"], "rejected")
        self.assertEqual(self.service.list_absences(self.user["id"])[0]["status"], "rejected")

    def test_pending_correction_can_only_be_approved_after_reopening(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_correction(
            self.user["id"], "2026-10-05", "08:00", "16:30", 30, "Nachtrag"
        )
        request = self.service.list_corrections(self.user["id"], pending_only=True)[0]
        self.service.set_period_closed(2026, 10, True, admin["id"])

        with self.assertRaisesRegex(ValueError, "abgeschlossen"):
            self.service.review_correction(request["id"], admin["id"], "approved")
        self.assertEqual(self.service.list_corrections(self.user["id"])[0]["status"], "pending")
        self.assertEqual(self.service.events_for_day(self.user["id"], date(2026, 10, 5)), [])

        self.service.set_period_closed(2026, 10, False, admin["id"])
        self.service.review_correction(request["id"], admin["id"], "approved")
        self.assertEqual(len(self.service.events_for_day(self.user["id"], date(2026, 10, 5))), 4)

    def test_vacation_allowance_requires_admin_and_valid_range(self):
        with self.assertRaises(PermissionError):
            self.service.set_vacation_allowance(self.user["id"], 28, self.user["id"])
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        for value in (-1, 366, "viele"):
            with self.assertRaises(ValueError):
                self.service.set_vacation_allowance(self.user["id"], value, admin["id"])

    def test_role_change_requires_admin_and_prevents_self_demotion(self):
        with self.assertRaises(PermissionError):
            self.service.set_user_role(self.user["id"], "admin", self.user["id"])
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        with self.assertRaisesRegex(ValueError, "nicht herabgestuft"):
            self.service.set_user_role(admin["id"], "employee", admin["id"])

    def test_only_admin_can_list_recent_audit_entries(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.change_password(
            self.user["id"], "Sicher123!", "NochSicherer456!"
        )
        self.service.set_user_active(self.user["id"], False, admin["id"])
        entries = self.service.list_audit_entries(admin["id"], limit=1)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["actor_name"], "Admin")
        self.assertEqual(entries[0]["action"], "user_status_changed")
        with self.assertRaisesRegex(PermissionError, "Administratorkonto"):
            self.service.list_audit_entries(self.user["id"])

    def test_admin_can_filter_audit_entries(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.change_password(self.user["id"], "Sicher123!", "NeuSicher456!")
        self.service.set_user_active(self.user["id"], False, admin["id"])
        entries = self.service.list_audit_entries(admin["id"], action="password_changed")
        self.assertEqual([entry["action"] for entry in entries], ["password_changed"])
        entries = self.service.list_audit_entries(admin["id"], search="deaktiviert")
        self.assertEqual([entry["action"] for entry in entries], ["user_status_changed"])
        self.assertIn("password_changed", self.service.list_audit_actions(admin["id"]))

    def test_user_can_change_own_password(self):
        self.service.change_password(self.user["id"], "Sicher123!", "NochSicherer456!")
        self.assertIsNone(self.service.authenticate("anna", "Sicher123!"))
        self.assertIsNotNone(self.service.authenticate("anna", "NochSicherer456!"))
        audit = self.db.rows(
            "SELECT action FROM audit_log WHERE actor_user_id=? ORDER BY id DESC",
            (self.user["id"],),
        )
        self.assertEqual(audit[0]["action"], "password_changed")

    def test_password_change_rejects_wrong_current_password(self):
        with self.assertRaisesRegex(ValueError, "bisherige Passwort"):
            self.service.change_password(self.user["id"], "falsch", "NochSicherer456!")
        self.assertIsNotNone(self.service.authenticate("anna", "Sicher123!"))

    def test_password_change_rejects_short_or_reused_password(self):
        with self.assertRaisesRegex(ValueError, "mindestens 8"):
            self.service.change_password(self.user["id"], "Sicher123!", "kurz")
        with self.assertRaisesRegex(ValueError, "unterscheiden"):
            self.service.change_password(self.user["id"], "Sicher123!", "Sicher123!")

    def test_admin_can_reset_another_users_password(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.reset_user_password(self.user["id"], "NeuSicher456!", admin["id"])
        self.assertIsNone(self.service.authenticate("anna", "Sicher123!"))
        self.assertIsNotNone(self.service.authenticate("anna", "NeuSicher456!"))
        entries = self.service.list_audit_entries(admin["id"])
        self.assertEqual(entries[0]["action"], "password_reset")

    def test_password_reset_requires_admin_and_rejects_self_reset(self):
        with self.assertRaises(PermissionError):
            self.service.reset_user_password(self.user["id"], "NeuSicher456!", self.user["id"])
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        with self.assertRaisesRegex(ValueError, "Mein Konto"):
            self.service.reset_user_password(admin["id"], "NeuSicher456!", admin["id"])

    def test_event_order_is_enforced(self):
        with self.assertRaises(ValueError):
            self.service.record_event(self.user["id"], "break_start")

    def test_inactive_user_cannot_record_time_event(self):
        with self.db.connect() as connection:
            connection.execute(
                "UPDATE users SET active=0 WHERE id=?", (self.user["id"],)
            )
        with self.assertRaisesRegex(PermissionError, "nicht aktiv"):
            self.service.record_event(
                self.user["id"],
                "work_start",
                datetime.fromisoformat("2026-08-14T08:00:00").astimezone(),
            )
        self.assertEqual(
            self.service.events_for_day(
                self.user["id"], datetime.fromisoformat("2026-08-14").date()
            ),
            [],
        )

    def test_time_event_is_persisted_in_sync_queue(self):
        timestamp = datetime.fromisoformat("2026-08-14T08:00:00").astimezone()
        self.service.record_event(self.user["id"], "work_start", timestamp)
        jobs = self.service.due_sync_jobs(force=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["work_date"], "2026-08-14")
        self.assertEqual(jobs[0]["status"], "pending")

    def test_failed_sync_is_retained_and_can_be_completed(self):
        day = datetime.fromisoformat("2026-08-14").date()
        self.service.enqueue_sync(self.user["id"], day)
        self.service.mark_sync_failure(self.user["id"], day, "Netzwerk nicht erreichbar")
        failed = self.service.due_sync_jobs(force=True)[0]
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["attempts"], 1)
        self.assertIn("Netzwerk", failed["last_error"])
        self.service.mark_sync_success(self.user["id"], day)
        self.assertEqual(self.service.sync_stats(), {"pending": 0, "failed": 0, "synced": 1})

    def test_failed_sync_diagnostics_require_admin(self):
        day = datetime.fromisoformat("2026-08-14").date()
        self.service.enqueue_sync(self.user["id"], day)
        self.service.mark_sync_failure(self.user["id"], day, "Verbindung fehlgeschlagen")
        with self.assertRaises(PermissionError):
            self.service.failed_sync_jobs(self.user["id"])
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        jobs = self.service.failed_sync_jobs(admin["id"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["display_name"], "Anna")
        self.assertEqual(jobs[0]["attempts"], 1)
        self.assertIn("Verbindung", jobs[0]["last_error"])

    def test_admin_can_requeue_failed_sync_job(self):
        day = datetime.fromisoformat("2026-08-14").date()
        self.service.enqueue_sync(self.user["id"], day)
        self.service.mark_sync_failure(self.user["id"], day, "Netzwerkfehler")
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        with self.assertRaises(PermissionError):
            self.service.retry_failed_sync_job(self.user["id"], day, self.user["id"])
        self.service.retry_failed_sync_job(self.user["id"], day, admin["id"])
        self.assertEqual(self.service.sync_stats()["pending"], 1)
        self.assertEqual(self.service.sync_stats()["failed"], 0)
        with self.assertRaisesRegex(ValueError, "nicht mehr offen"):
            self.service.retry_failed_sync_job(self.user["id"], day, admin["id"])

    def test_new_booking_resets_failed_sync_for_same_day(self):
        day = datetime.fromisoformat("2026-08-14").date()
        self.service.enqueue_sync(self.user["id"], day)
        self.service.mark_sync_failure(self.user["id"], day, "vorheriger Fehler")
        self.service.record_event(
            self.user["id"], "work_start", datetime.fromisoformat("2026-08-14T08:00:00").astimezone()
        )
        job = self.service.due_sync_jobs(force=True)[0]
        self.assertEqual(job["status"], "pending")
        self.assertEqual(job["attempts"], 0)
        self.assertEqual(job["last_error"], "")

    def test_existing_events_are_backfilled_on_database_upgrade(self):
        timestamp = datetime.fromisoformat("2026-08-14T08:00:00").astimezone()
        self.service.record_event(self.user["id"], "work_start", timestamp)
        with self.db.connect() as connection:
            connection.execute("DELETE FROM sync_queue")
        upgraded = TimeSheetService(Database(self.db.path))
        jobs = upgraded.due_sync_jobs(force=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["work_date"], "2026-08-14")

    def test_complete_workday_summary(self):
        day = "2026-08-14"
        for kind, stamp in (
            ("work_start", "08:00:00"),
            ("break_start", "12:00:00"),
            ("break_end", "12:30:00"),
            ("work_end", "16:30:00"),
        ):
            self.service.record_event(
                self.user["id"], kind, datetime.fromisoformat(f"{day}T{stamp}").astimezone()
            )
        events = self.service.events_for_day(self.user["id"], datetime.fromisoformat(day).date())
        result = summarize_events(events)
        self.assertEqual(result.work_minutes, 480)
        self.assertEqual(result.break_minutes, 30)
        self.assertEqual(result.overtime_minutes, 0)
        self.assertEqual(result.warnings, ())
        sheet_row = self.service.sheet_row_for_day(
            self.user["id"], datetime.fromisoformat(day).date()
        )
        self.assertEqual(
            sheet_row[:9],
            [day, "Freitag", "08:00:00", "12:00–12:30", 30, "16:30:00", "08:00 h", "00:00 h", "Beendet"],
        )

    def test_break_thresholds(self):
        self.assertEqual(required_break_minutes(360), 0)
        self.assertEqual(required_break_minutes(361), 30)
        self.assertEqual(required_break_minutes(540), 30)
        self.assertEqual(required_break_minutes(541), 45)

    def test_weekday_count_uses_monday_to_friday(self):
        self.assertEqual(
            count_weekdays(date.fromisoformat("2026-08-01"), date.fromisoformat("2026-08-31")),
            21,
        )
        self.assertEqual(
            count_weekdays(date.fromisoformat("2026-08-08"), date.fromisoformat("2026-08-09")),
            0,
        )

    def test_rest_period_violations_detect_less_than_eleven_hours(self):
        events = [
            {"event_type": "work_end", "occurred_at": "2026-08-13T22:00:00+02:00"},
            {"event_type": "work_start", "occurred_at": "2026-08-14T08:00:00+02:00"},
            {"event_type": "work_end", "occurred_at": "2026-08-14T16:30:00+02:00"},
            {"event_type": "work_start", "occurred_at": "2026-08-15T08:00:00+02:00"},
        ]
        violations = rest_period_violations(events)
        self.assertEqual(len(violations), 1)
        self.assertEqual(violations[0].work_date.isoformat(), "2026-08-14")
        self.assertEqual(violations[0].rest_minutes, 10 * 60)

    def test_exactly_eleven_hours_rest_is_allowed(self):
        events = [
            {"event_type": "work_end", "occurred_at": "2026-08-13T21:00:00+02:00"},
            {"event_type": "work_start", "occurred_at": "2026-08-14T08:00:00+02:00"},
        ]
        self.assertEqual(rest_period_violations(events), ())

    def test_report_rejects_invalid_month_and_year(self):
        with self.assertRaisesRegex(ValueError, "zwischen 1 und 12"):
            self.service.report(2026, 13)
        with self.assertRaisesRegex(ValueError, "Jahr und Monat müssen als Zahlen"):
            self.service.report("zweitausend", 8)
        with self.assertRaisesRegex(ValueError, "zwischen 1 und 9998"):
            self.service.report(9999, 8)

    def test_absence_approval(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(self.user["id"], "vacation", "2026-08-17", "2026-08-21")
        request = self.service.list_absences(self.user["id"])[0]
        self.service.review_absence(request["id"], admin["id"], "approved")
        self.assertEqual(self.service.list_absences(self.user["id"])[0]["status"], "approved")
        anna_report = next(
            row for row in self.service.report(2026, 8) if row["display_name"] == "Anna"
        )
        self.assertEqual(anna_report["absence_days"], 5)
        self.assertEqual(anna_report["vacation_days"], 5)
        self.assertEqual(anna_report["holiday_days"], 0)
        self.assertEqual(anna_report["overtime_reduction_days"], 0)
        self.assertEqual(anna_report["scheduled_days"], 21)
        self.assertEqual(anna_report["target_minutes"], 16 * 8 * 60)
        self.assertEqual(anna_report["monthly_balance_minutes"], -(16 * 8 * 60))

    def test_report_breaks_absence_days_down_by_type(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        for absence_type, day in (
            ("vacation", "2026-08-17"),
            ("holiday", "2026-08-18"),
            ("overtime_reduction", "2026-08-19"),
            ("sick_leave", "2026-08-20"),
        ):
            self.service.request_absence(self.user["id"], absence_type, day, day)
            request = next(
                row
                for row in self.service.list_absences(self.user["id"], pending_only=True)
                if row["absence_type"] == absence_type and row["start_date"] == day
            )
            self.service.review_absence(request["id"], admin["id"], "approved")
        report = next(
            row for row in self.service.report(2026, 8) if row["display_name"] == "Anna"
        )
        self.assertEqual(report["absence_days"], 4)
        self.assertEqual(report["vacation_days"], 1)
        self.assertEqual(report["holiday_days"], 1)
        self.assertEqual(report["overtime_reduction_days"], 1)
        self.assertEqual(report["sick_leave_days"], 1)

    def test_sick_leave_uses_regular_approval_workflow(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")

        self.service.request_absence(
            self.user["id"], "sick_leave", "2026-08-24", "2026-08-25", "Erkrankt"
        )
        request = self.service.list_absences(self.user["id"], pending_only=True)[0]
        self.assertEqual(request["absence_type"], "sick_leave")
        self.service.review_absence(request["id"], admin["id"], "approved")

        approved = self.service.list_absences(self.user["id"])[0]
        self.assertEqual(approved["status"], "approved")

    def test_report_excludes_augsburg_holidays_from_monthly_target(self):
        report = next(
            row for row in self.service.report(2026, 5) if row["display_name"] == "Anna"
        )
        self.assertEqual(report["statutory_holiday_days"], 3)
        self.assertEqual(report["scheduled_days"], 18)
        self.assertEqual(report["target_minutes"], 18 * 8 * 60)

    def test_annual_report_sums_all_months_and_validates_year(self):
        for kind, stamp in (
            ("work_start", "2026-01-07T08:00:00"),
            ("work_end", "2026-01-07T16:00:00"),
            ("work_start", "2026-02-02T08:00:00"),
            ("work_end", "2026-02-02T16:00:00"),
        ):
            self.service.record_event(
                self.user["id"], kind, datetime.fromisoformat(stamp).astimezone()
            )

        annual = self.service.annual_report(2026)

        self.assertEqual(len(annual), 1)
        self.assertEqual(annual[0]["display_name"], "Anna")
        self.assertEqual(annual[0]["work_minutes"], 16 * 60)
        self.assertEqual(annual[0]["statutory_holiday_days"], 9)
        self.assertEqual(annual[0]["vacation_allowance_days"], 30)
        self.assertEqual(annual[0]["vacation_remaining_days"], 30)
        self.assertEqual(
            annual[0]["monthly_balance_minutes"],
            annual[0]["work_minutes"] - annual[0]["target_minutes"],
        )
        with self.assertRaisesRegex(ValueError, "als Zahl"):
            self.service.annual_report("zweitausend")

    def test_annual_report_calculates_remaining_vacation(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_vacation_allowance(self.user["id"], 28, admin["id"])
        self.service.request_absence(
            self.user["id"], "vacation", "2026-03-02", "2026-03-06"
        )
        request = self.service.list_absences(self.user["id"], pending_only=True)[0]
        self.service.review_absence(request["id"], admin["id"], "approved")

        annual = next(
            row for row in self.service.annual_report(2026)
            if row["user_id"] == self.user["id"]
        )
        self.assertEqual(annual["vacation_allowance_days"], 28)
        self.assertEqual(annual["vacation_days"], 5)
        self.assertEqual(annual["vacation_remaining_days"], 23)

    def test_individual_daily_target_changes_balances_and_monthly_target(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.set_daily_target_minutes(self.user["id"], 450, admin["id"])
        for kind, stamp in (
            ("work_start", "2026-01-07T08:00:00+01:00"),
            ("work_end", "2026-01-07T16:00:00+01:00"),
        ):
            self.service.record_event(self.user["id"], kind, datetime.fromisoformat(stamp))

        events = self.service.events_for_day(self.user["id"], date(2026, 1, 7))
        summary = summarize_events(
            events,
            datetime.fromisoformat("2026-01-07T16:00:00+01:00"),
            target_minutes=self.service.daily_target_minutes(self.user["id"]),
        )
        report = next(
            row for row in self.service.report(2026, 1) if row["user_id"] == self.user["id"]
        )
        self.assertEqual(summary.overtime_minutes, 30)
        self.assertEqual(report["daily_target_minutes"], 450)
        self.assertEqual(report["target_minutes"], report["scheduled_days"] * 450)

    def test_approved_vacation_does_not_double_count_statutory_holiday(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-05-01", "2026-05-04"
        )
        request = self.service.list_absences(self.user["id"], pending_only=True)[0]
        self.service.review_absence(request["id"], admin["id"], "approved")

        report = next(
            row for row in self.service.report(2026, 5) if row["display_name"] == "Anna"
        )
        self.assertEqual(report["statutory_holiday_days"], 3)
        self.assertEqual(report["vacation_days"], 1)
        self.assertEqual(report["target_minutes"], 17 * 8 * 60)

    def test_report_counts_rest_violation_from_previous_month(self):
        for kind, stamp in (
            ("work_start", "2026-07-31T14:00:00"),
            ("work_end", "2026-07-31T22:00:00"),
            ("work_start", "2026-08-01T08:00:00"),
            ("work_end", "2026-08-01T12:00:00"),
        ):
            self.service.record_event(
                self.user["id"], kind, datetime.fromisoformat(stamp).astimezone()
            )
        report = next(
            row for row in self.service.report(2026, 8) if row["display_name"] == "Anna"
        )
        self.assertEqual(report["rest_violation_days"], 1)

    def test_absence_cannot_be_reviewed_twice(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        request = self.service.list_absences(self.user["id"])[0]
        self.service.review_absence(request["id"], admin["id"], "approved")
        with self.assertRaisesRegex(ValueError, "nicht mehr offen"):
            self.service.review_absence(request["id"], admin["id"], "rejected")
        self.assertEqual(self.service.list_absences(self.user["id"])[0]["status"], "approved")

    def test_employee_cannot_review_absence(self):
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        request = self.service.list_absences(self.user["id"])[0]
        with self.assertRaisesRegex(PermissionError, "Administratorkonto"):
            self.service.review_absence(request["id"], self.user["id"], "approved")
        self.assertEqual(self.service.list_absences(self.user["id"])[0]["status"], "pending")

    def test_absence_rejects_overlapping_active_request(self):
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        with self.assertRaisesRegex(ValueError, "bereits ein offener oder genehmigter"):
            self.service.request_absence(
                self.user["id"], "overtime_reduction", "2026-08-21", "2026-08-24"
            )
        self.service.request_absence(
            self.user["id"], "overtime_reduction", "2026-08-22", "2026-08-24"
        )
        self.assertEqual(len(self.service.list_absences(self.user["id"])), 2)

    def test_absence_rejects_unknown_type(self):
        with self.assertRaisesRegex(ValueError, "Unbekannte Abwesenheitsart"):
            self.service.request_absence(
                self.user["id"], "parental_leave", "2026-08-17", "2026-08-18"
            )
        self.assertEqual(self.service.list_absences(self.user["id"]), [])

    def test_inactive_user_cannot_request_absence(self):
        with self.db.connect() as connection:
            connection.execute(
                "UPDATE users SET active=0 WHERE id=?", (self.user["id"],)
            )
        with self.assertRaisesRegex(PermissionError, "nicht aktiv"):
            self.service.request_absence(
                self.user["id"], "vacation", "2026-08-17", "2026-08-21"
            )
        self.assertEqual(self.service.list_absences(self.user["id"]), [])

    def test_rejected_absence_period_can_be_requested_again(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        request = self.service.list_absences(self.user["id"])[0]
        self.service.review_absence(request["id"], admin["id"], "rejected")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        self.assertEqual(len(self.service.list_absences(self.user["id"])), 2)

    def test_approved_correction_creates_events(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Buchung vergessen"
        )
        request = self.service.list_corrections(self.user["id"])[0]
        self.service.review_correction(request["id"], admin["id"], "approved")
        events = self.service.events_for_day(self.user["id"], datetime.fromisoformat("2026-08-13").date())
        self.assertEqual([row["event_type"] for row in events], ["work_start", "break_start", "break_end", "work_end"])
        self.assertTrue(all(row["source"] == "correction" for row in events))

    def test_approved_zero_break_correction_has_no_fake_break_events(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "12:00", 0, "Halber Tag"
        )
        request = self.service.list_corrections(self.user["id"])[0]
        self.service.review_correction(request["id"], admin["id"], "approved")
        events = self.service.events_for_day(
            self.user["id"], datetime.fromisoformat("2026-08-13").date()
        )
        self.assertEqual(
            [row["event_type"] for row in events], ["work_start", "work_end"]
        )
        self.assertEqual(summarize_events(events).break_minutes, 0)

    def test_correction_audit_records_date_and_replaced_event_count(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        timestamp = datetime.fromisoformat("2026-08-13T07:45:00").astimezone()
        self.service.record_event(self.user["id"], "work_start", timestamp)
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Korrektur"
        )
        request = self.service.list_corrections(self.user["id"])[0]
        self.service.review_correction(request["id"], admin["id"], "approved")
        entry = self.db.rows(
            "SELECT details FROM audit_log WHERE actor_user_id=? AND action='correction_reviewed'",
            (admin["id"],),
        )[0]
        self.assertIn("Arbeitstag 2026-08-13", entry["details"])
        self.assertIn("ersetzte Buchungen: 1", entry["details"])

    def test_reviews_reject_unknown_status(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        absence = self.service.list_absences(self.user["id"])[0]
        with self.assertRaisesRegex(ValueError, "Ungültiger Status"):
            self.service.review_absence(absence["id"], admin["id"], "archived")

        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Test"
        )
        correction = self.service.list_corrections(self.user["id"])[0]
        with self.assertRaisesRegex(ValueError, "Ungültiger Status"):
            self.service.review_correction(correction["id"], admin["id"], "archived")

    def test_employee_cannot_review_correction(self):
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Test"
        )
        correction = self.service.list_corrections(self.user["id"])[0]
        with self.assertRaisesRegex(PermissionError, "Administratorkonto"):
            self.service.review_correction(
                correction["id"], self.user["id"], "approved"
            )
        self.assertEqual(
            self.service.list_corrections(self.user["id"])[0]["status"], "pending"
        )
        events = self.service.events_for_day(
            self.user["id"], datetime.fromisoformat("2026-08-13").date()
        )
        self.assertEqual(events, [])

    def test_admin_reviews_are_written_to_audit_log(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        absence = self.service.list_absences(self.user["id"])[0]
        self.service.review_absence(absence["id"], admin["id"], "rejected")

        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Test"
        )
        correction = self.service.list_corrections(self.user["id"])[0]
        self.service.review_correction(correction["id"], admin["id"], "rejected")

        entries = self.db.rows(
            "SELECT action,details FROM audit_log WHERE actor_user_id=? ORDER BY id",
            (admin["id"],),
        )
        self.assertEqual(
            [entry["action"] for entry in entries],
            ["absence_reviewed", "correction_reviewed"],
        )
        self.assertTrue(all("rejected" in entry["details"] for entry in entries))

    def test_submitted_requests_are_written_to_audit_log(self):
        self.service.request_absence(
            self.user["id"], "vacation", "2026-08-17", "2026-08-21"
        )
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Test"
        )
        entries = self.db.rows(
            "SELECT action,details FROM audit_log WHERE actor_user_id=? ORDER BY id",
            (self.user["id"],),
        )
        self.assertEqual(
            [entry["action"] for entry in entries],
            ["absence_requested", "correction_requested"],
        )
        self.assertIn("2026-08-17 bis 2026-08-21", entries[0]["details"])
        self.assertIn("2026-08-13", entries[1]["details"])

    def test_correction_rejects_end_before_start(self):
        with self.assertRaisesRegex(ValueError, "nach dem Arbeitsbeginn"):
            self.service.request_correction(
                self.user["id"], "2026-08-13", "16:30", "08:00", 30, "Zeiten vertauscht"
            )

    def test_inactive_user_cannot_request_correction(self):
        with self.db.connect() as connection:
            connection.execute(
                "UPDATE users SET active=0 WHERE id=?", (self.user["id"],)
            )
        with self.assertRaisesRegex(PermissionError, "nicht aktiv"):
            self.service.request_correction(
                self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Test"
            )
        self.assertEqual(self.service.list_corrections(self.user["id"]), [])

    def test_correction_rejects_invalid_break_duration(self):
        with self.assertRaisesRegex(ValueError, "ganze Minutenzahl"):
            self.service.request_correction(
                self.user["id"], "2026-08-13", "08:00", "16:30", "eine halbe Stunde", "Test"
            )
        with self.assertRaisesRegex(ValueError, "kürzer als die Anwesenheitszeit"):
            self.service.request_correction(
                self.user["id"], "2026-08-13", "08:00", "08:30", 30, "Test"
            )

    def test_correction_rejects_second_pending_request_for_same_day(self):
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Erster Antrag"
        )
        with self.assertRaisesRegex(ValueError, "bereits ein offener Korrekturantrag"):
            self.service.request_correction(
                self.user["id"], "2026-08-13", "08:15", "16:45", 30, "Zweiter Antrag"
            )
        self.assertEqual(len(self.service.list_corrections(self.user["id"])), 1)

    def test_rejected_correction_can_be_requested_again(self):
        self.service.create_user("admin", "Admin", "Sicher123!", "admin")
        admin = self.service.authenticate("admin", "Sicher123!")
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:00", "16:30", 30, "Erster Antrag"
        )
        request = self.service.list_corrections(self.user["id"])[0]
        self.service.review_correction(request["id"], admin["id"], "rejected")
        self.service.request_correction(
            self.user["id"], "2026-08-13", "08:15", "16:45", 30, "Neuer Antrag"
        )
        self.assertEqual(len(self.service.list_corrections(self.user["id"])), 2)


if __name__ == "__main__":
    unittest.main()
