from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .database import Database
from .holidays import augsburg_holidays
from .security import hash_password, verify_password


EVENT_LABELS = {
    "work_start": "Arbeitsbeginn",
    "break_start": "Pausenbeginn",
    "break_end": "Pausenende",
    "work_end": "Arbeitsende",
}
ABSENCE_LABELS = {
    "vacation": "Urlaub",
    "holiday": "Feiertag",
    "overtime_reduction": "Überstundenabbau",
    "sick_leave": "Krankheit",
}
EXPECTED_NEXT = {
    None: "work_start",
    "work_start": "break_start",
    "break_start": "break_end",
    "break_end": "break_start",
    "work_end": "work_start",
}


@dataclass(frozen=True)
class DaySummary:
    work_minutes: int
    break_minutes: int
    overtime_minutes: int
    required_break_minutes: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class RestViolation:
    work_date: date
    rest_minutes: int


@dataclass(frozen=True)
class BreakReminder:
    level: str
    continuous_minutes: int
    message: str


def break_reminder(
    events, now: datetime | None = None, upcoming_notice_minutes: int = 30
) -> BreakReminder | None:
    try:
        upcoming_notice_minutes = int(upcoming_notice_minutes)
    except (TypeError, ValueError) as error:
        raise ValueError("Der Vorwarnzeitraum muss eine ganze Zahl sein.") from error
    if not 5 <= upcoming_notice_minutes <= 60:
        raise ValueError("Der Vorwarnzeitraum muss zwischen 5 und 60 Minuten liegen.")
    now = now or datetime.now().astimezone()
    block_started = None
    for event in events:
        occurred = datetime.fromisoformat(event["occurred_at"])
        if event["event_type"] in {"work_start", "break_end"}:
            block_started = occurred
        elif event["event_type"] in {"break_start", "work_end"}:
            block_started = None
    if block_started is None:
        return None
    continuous_minutes = max(0, int((now - block_started).total_seconds() // 60))
    if continuous_minutes >= 6 * 60:
        return BreakReminder(
            "overdue",
            continuous_minutes,
            "Seit mindestens 6 Stunden wurde keine Pause gebucht. Bitte jetzt pausieren.",
        )
    if continuous_minutes >= 6 * 60 - upcoming_notice_minutes:
        return BreakReminder(
            "upcoming",
            continuous_minutes,
            f"In spätestens {6 * 60 - continuous_minutes} Minuten sollte eine Pause beginnen.",
        )
    return None


def required_break_minutes(work_minutes: int) -> int:
    if work_minutes > 9 * 60:
        return 45
    if work_minutes > 6 * 60:
        return 30
    return 0


def count_weekdays(start: date, end: date) -> int:
    if end < start:
        return 0
    weeks, remainder = divmod((end - start).days + 1, 7)
    return weeks * 5 + sum((start.weekday() + offset) % 7 < 5 for offset in range(remainder))


def rest_period_violations(events, minimum_minutes: int = 11 * 60):
    previous_work_end = None
    violations = []
    for event in events:
        occurred = datetime.fromisoformat(event["occurred_at"])
        if event["event_type"] == "work_end":
            previous_work_end = occurred
        elif event["event_type"] == "work_start" and previous_work_end:
            rest_minutes = int((occurred - previous_work_end).total_seconds() // 60)
            if 0 <= rest_minutes < minimum_minutes:
                violations.append(RestViolation(occurred.date(), rest_minutes))
            previous_work_end = None
    return tuple(violations)


def summarize_events(
    events, now: datetime | None = None, target_minutes: int = 8 * 60
) -> DaySummary:
    now = now or datetime.now().astimezone()
    work = 0
    breaks = 0
    work_started = None
    break_started = None
    longest_work_block = 0
    block_started = None

    for event in events:
        occurred = datetime.fromisoformat(event["occurred_at"])
        kind = event["event_type"]
        if kind == "work_start":
            work_started = occurred
            block_started = occurred
        elif kind == "break_start" and work_started:
            work += max(0, int((occurred - work_started).total_seconds() // 60))
            if block_started:
                longest_work_block = max(longest_work_block, int((occurred - block_started).total_seconds() // 60))
            work_started = None
            block_started = None
            break_started = occurred
        elif kind == "break_end" and break_started:
            breaks += max(0, int((occurred - break_started).total_seconds() // 60))
            break_started = None
            work_started = occurred
            block_started = occurred
        elif kind == "work_end":
            if work_started:
                work += max(0, int((occurred - work_started).total_seconds() // 60))
                if block_started:
                    longest_work_block = max(longest_work_block, int((occurred - block_started).total_seconds() // 60))
            work_started = break_started = block_started = None

    if work_started:
        work += max(0, int((now - work_started).total_seconds() // 60))
        if block_started:
            longest_work_block = max(longest_work_block, int((now - block_started).total_seconds() // 60))
    if break_started:
        breaks += max(0, int((now - break_started).total_seconds() // 60))

    required = required_break_minutes(work)
    warnings = []
    if breaks < required:
        warnings.append(f"Pausenzeit unterschritten: {breaks} von {required} Minuten")
    if longest_work_block > 6 * 60:
        warnings.append("Mehr als 6 Stunden ohne Pause")
    if work > 10 * 60:
        warnings.append("Mehr als 10 Stunden Arbeitszeit")
    return DaySummary(work, breaks, work - target_minutes, required, tuple(warnings))


class TimeSheetService:
    def __init__(self, db: Database):
        self.db = db

    def has_users(self) -> bool:
        return bool(self.db.scalar("SELECT COUNT(*) FROM users"))

    def backup_database(self, destination, admin_id: int):
        self._require_admin(admin_id)
        target = self.db.backup(destination)
        with self.db.connect() as con:
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (admin_id, "database_backup", f"Sicherung erstellt: {target.name}", self.db.now()),
            )
        return target

    def automatic_backup_inventory(self, directory, admin_id: int):
        self._require_admin(admin_id)
        return self.db.automatic_backups(directory)

    def _require_admin(self, user_id: int):
        role = self.db.scalar(
            "SELECT role FROM users WHERE id=? AND active=1", (user_id,)
        )
        if role != "admin":
            raise PermissionError("Diese Aktion erfordert ein aktives Administratorkonto.")

    def _require_active_user(self, user_id: int):
        if not self.db.scalar(
            "SELECT COUNT(*) FROM users WHERE id=? AND active=1", (user_id,)
        ):
            raise PermissionError("Das Benutzerkonto ist nicht aktiv.")

    def create_user(
        self,
        username: str,
        display_name: str,
        password: str,
        role="employee",
        actor_user_id: int | None = None,
    ):
        username, display_name = username.strip(), display_name.strip()
        if not username or not display_name or len(password) < 8:
            raise ValueError("Name erforderlich; Passwort muss mindestens 8 Zeichen haben.")
        if role not in {"employee", "admin"}:
            raise ValueError("Ungültige Benutzerrolle.")
        if self.db.scalar("SELECT COUNT(*) FROM users WHERE username=?", (username,)):
            raise ValueError("Dieser Benutzername ist bereits vergeben.")
        with self.db.connect() as con:
            result = con.execute(
                "INSERT INTO users(username,display_name,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                (username, display_name, hash_password(password), role, self.db.now()),
            )
            if actor_user_id is not None:
                con.execute(
                    "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                    (
                        actor_user_id,
                        "user_created",
                        f"Benutzer #{result.lastrowid} ({username}), Rolle: {role}",
                        self.db.now(),
                    ),
                )

    def authenticate(self, username: str, password: str):
        rows = self.db.rows("SELECT * FROM users WHERE username=? AND active=1", (username.strip(),))
        return rows[0] if rows and verify_password(password, rows[0]["password_hash"]) else None

    def change_password(self, user_id: int, current_password: str, new_password: str):
        rows = self.db.rows(
            "SELECT password_hash FROM users WHERE id=? AND active=1", (user_id,)
        )
        if not rows or not verify_password(current_password, rows[0]["password_hash"]):
            raise ValueError("Das bisherige Passwort ist nicht korrekt.")
        if len(new_password) < 8:
            raise ValueError("Das neue Passwort muss mindestens 8 Zeichen haben.")
        if new_password == current_password:
            raise ValueError("Das neue Passwort muss sich vom bisherigen unterscheiden.")
        with self.db.connect() as con:
            con.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (hash_password(new_password), user_id),
            )
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (user_id, "password_changed", "Lokales Passwort geändert", self.db.now()),
            )

    def reset_user_password(self, target_user_id: int, new_password: str, admin_id: int):
        self._require_admin(admin_id)
        if target_user_id == admin_id:
            raise ValueError("Das eigene Passwort muss im Reiter 'Mein Konto' geändert werden.")
        if len(new_password) < 8:
            raise ValueError("Das neue Passwort muss mindestens 8 Zeichen haben.")
        rows = self.db.rows("SELECT username,password_hash FROM users WHERE id=?", (target_user_id,))
        if not rows:
            raise ValueError("Benutzerkonto nicht gefunden.")
        if verify_password(new_password, rows[0]["password_hash"]):
            raise ValueError("Das neue Passwort muss sich vom bisherigen unterscheiden.")
        with self.db.connect() as con:
            con.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new_password), target_user_id))
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (admin_id, "password_reset", f"Passwort für Benutzer #{target_user_id} ({rows[0]['username']}) zurückgesetzt", self.db.now()),
            )

    def list_users(self):
        return self.db.rows(
            """SELECT id,username,display_name,role,active,annual_vacation_days,
                      daily_target_minutes
               FROM users ORDER BY display_name"""
        )

    def set_daily_target_minutes(self, target_user_id: int, minutes: int, admin_id: int):
        self._require_admin(admin_id)
        try:
            minutes = int(minutes)
        except (TypeError, ValueError) as error:
            raise ValueError("Die tägliche Sollzeit muss als ganze Minutenzahl angegeben werden.") from error
        if not 1 <= minutes <= 1440:
            raise ValueError("Die tägliche Sollzeit muss zwischen 1 und 1440 Minuten liegen.")
        with self.db.connect() as con:
            result = con.execute(
                """UPDATE users SET daily_target_minutes=?
                   WHERE id=? AND daily_target_minutes<>?""",
                (minutes, target_user_id, minutes),
            )
            if result.rowcount != 1:
                exists = con.execute(
                    "SELECT 1 FROM users WHERE id=?", (target_user_id,)
                ).fetchone()
                if not exists:
                    raise ValueError("Benutzerkonto nicht gefunden.")
                raise ValueError("Diese tägliche Sollzeit ist bereits eingetragen.")
            con.execute(
                """INSERT INTO audit_log(actor_user_id,action,details,created_at)
                   VALUES(?,?,?,?)""",
                (
                    admin_id,
                    "daily_target_changed",
                    f"Benutzer #{target_user_id}: tägliche Sollzeit auf {format_minutes(minutes)} gesetzt",
                    self.db.now(),
                ),
            )

    @staticmethod
    def _validate_period(year: int, month: int):
        try:
            year, month = int(year), int(month)
        except (TypeError, ValueError) as error:
            raise ValueError("Jahr und Monat müssen als Zahlen angegeben werden.") from error
        if not 1 <= year <= 9998:
            raise ValueError("Das Jahr muss zwischen 1 und 9998 liegen.")
        if not 1 <= month <= 12:
            raise ValueError("Der Monat muss zwischen 1 und 12 liegen.")
        return year, month

    def period_closure(self, year: int, month: int):
        year, month = self._validate_period(year, month)
        rows = self.db.rows(
            """SELECT p.*,u.display_name AS closed_by_name
               FROM period_closures p JOIN users u ON u.id=p.closed_by
               WHERE p.year=? AND p.month=?""",
            (year, month),
        )
        return rows[0] if rows else None

    def set_period_closed(self, year: int, month: int, closed: bool, admin_id: int):
        self._require_admin(admin_id)
        year, month = self._validate_period(year, month)
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            existing = con.execute(
                "SELECT 1 FROM period_closures WHERE year=? AND month=?", (year, month)
            ).fetchone()
            if closed:
                if existing:
                    raise ValueError("Dieser Monat ist bereits abgeschlossen.")
                con.execute(
                    "INSERT INTO period_closures(year,month,closed_by,closed_at) VALUES(?,?,?,?)",
                    (year, month, admin_id, self.db.now()),
                )
                action, detail = "period_closed", "abgeschlossen"
            else:
                if not existing:
                    raise ValueError("Dieser Monat ist nicht abgeschlossen.")
                con.execute(
                    "DELETE FROM period_closures WHERE year=? AND month=?", (year, month)
                )
                action, detail = "period_reopened", "wieder geöffnet"
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (admin_id, action, f"Zeitraum {year:04d}-{month:02d} {detail}", self.db.now()),
            )

    def set_vacation_allowance(self, target_user_id: int, days: int, admin_id: int):
        self._require_admin(admin_id)
        try:
            days = int(days)
        except (TypeError, ValueError) as error:
            raise ValueError("Der Urlaubsanspruch muss als ganze Zahl angegeben werden.") from error
        if not 0 <= days <= 365:
            raise ValueError("Der Urlaubsanspruch muss zwischen 0 und 365 Tagen liegen.")
        with self.db.connect() as con:
            result = con.execute(
                """UPDATE users SET annual_vacation_days=?
                   WHERE id=? AND annual_vacation_days<>?""",
                (days, target_user_id, days),
            )
            if result.rowcount != 1:
                exists = con.execute(
                    "SELECT 1 FROM users WHERE id=?", (target_user_id,)
                ).fetchone()
                if not exists:
                    raise ValueError("Benutzerkonto nicht gefunden.")
                raise ValueError("Dieser Urlaubsanspruch ist bereits eingetragen.")
            con.execute(
                """INSERT INTO audit_log(actor_user_id,action,details,created_at)
                   VALUES(?,?,?,?)""",
                (
                    admin_id,
                    "vacation_allowance_changed",
                    f"Benutzer #{target_user_id}: Jahresurlaub auf {days} Tage gesetzt",
                    self.db.now(),
                ),
            )

    def set_user_active(self, target_user_id: int, active: bool, admin_id: int):
        self._require_admin(admin_id)
        if target_user_id == admin_id and not active:
            raise ValueError("Das eigene Administratorkonto kann nicht deaktiviert werden.")
        with self.db.connect() as con:
            result = con.execute(
                "UPDATE users SET active=? WHERE id=? AND active<>?",
                (int(active), target_user_id, int(active)),
            )
            if result.rowcount != 1:
                exists = con.execute(
                    "SELECT 1 FROM users WHERE id=?", (target_user_id,)
                ).fetchone()
                if not exists:
                    raise ValueError("Benutzerkonto nicht gefunden.")
                raise ValueError("Der gewünschte Kontostatus ist bereits gesetzt.")
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (
                    admin_id,
                    "user_status_changed",
                    f"Benutzer #{target_user_id}: {'aktiviert' if active else 'deaktiviert'}",
                    self.db.now(),
                ),
            )

    def set_user_role(self, target_user_id: int, role: str, admin_id: int):
        self._require_admin(admin_id)
        if role not in {"employee", "admin"}:
            raise ValueError("Ungültige Benutzerrolle.")
        if target_user_id == admin_id and role != "admin":
            raise ValueError("Das eigene Administratorkonto kann nicht herabgestuft werden.")
        with self.db.connect() as con:
            result = con.execute(
                "UPDATE users SET role=? WHERE id=? AND role<>?",
                (role, target_user_id, role),
            )
            if result.rowcount != 1:
                exists = con.execute("SELECT 1 FROM users WHERE id=?", (target_user_id,)).fetchone()
                if not exists:
                    raise ValueError("Benutzerkonto nicht gefunden.")
                raise ValueError("Die gewünschte Benutzerrolle ist bereits gesetzt.")
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (admin_id, "user_role_changed", f"Benutzer #{target_user_id}: Rolle auf {role} geändert", self.db.now()),
            )

    def list_audit_entries(self, admin_id: int, limit: int = 100, action="", search=""):
        self._require_admin(admin_id)
        safe_limit = max(1, min(int(limit), 500))
        conditions, parameters = [], []
        if action:
            conditions.append("l.action=?")
            parameters.append(action)
        if search.strip():
            conditions.append("(l.details LIKE ? OR COALESCE(u.display_name,'System') LIKE ?)")
            pattern = f"%{search.strip()}%"
            parameters.extend((pattern, pattern))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        parameters.append(safe_limit)
        return self.db.rows(
            f"""SELECT l.id,l.action,l.details,l.created_at,
                      COALESCE(u.display_name,'System') AS actor_name
               FROM audit_log l
               LEFT JOIN users u ON u.id=l.actor_user_id
               {where}
               ORDER BY l.id DESC
               LIMIT ?""",
            parameters,
        )

    def list_audit_actions(self, admin_id: int):
        self._require_admin(admin_id)
        return [row["action"] for row in self.db.rows(
            "SELECT DISTINCT action FROM audit_log ORDER BY action"
        )]

    def event_days(self, user_id: int):
        return [
            date.fromisoformat(row["work_date"])
            for row in self.db.rows(
                "SELECT DISTINCT substr(occurred_at,1,10) AS work_date FROM time_events "
                "WHERE user_id=? ORDER BY work_date",
                (user_id,),
            )
        ]

    def sheet_row_for_day(self, user_id: int, day: date) -> list:
        events = self.events_for_day(user_id, day)
        if not events:
            raise ValueError("Für diesen Tag sind keine Arbeitszeiten vorhanden.")
        summary = summarize_events(events, target_minutes=self.daily_target_minutes(user_id))
        first_start = next(
            (row for row in events if row["event_type"] == "work_start"), None
        )
        work_end = next(
            (row for row in reversed(events) if row["event_type"] == "work_end"), None
        )
        last_type = events[-1]["event_type"]
        status = {
            "work_start": "Arbeitet",
            "break_start": "Pause",
            "break_end": "Arbeitet",
            "work_end": "Beendet",
        }[last_type]
        break_periods = []
        break_start = None
        for event in events:
            if event["event_type"] == "break_start":
                break_start = datetime.fromisoformat(event["occurred_at"]).strftime("%H:%M")
            elif event["event_type"] == "break_end" and break_start:
                break_end = datetime.fromisoformat(event["occurred_at"]).strftime("%H:%M")
                break_periods.append(f"{break_start}–{break_end}")
                break_start = None
        if break_start:
            break_periods.append(f"{break_start}–offen")
        weekdays = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
        return [
            day.isoformat(),
            weekdays[day.weekday()],
            datetime.fromisoformat(first_start["occurred_at"]).strftime("%H:%M:%S") if first_start else "",
            "; ".join(break_periods),
            summary.break_minutes,
            datetime.fromisoformat(work_end["occurred_at"]).strftime("%H:%M:%S") if work_end else "",
            format_minutes(summary.work_minutes),
            format_minutes(summary.overtime_minutes),
            status,
            " | ".join(summary.warnings),
            datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        ]

    def record_event(self, user_id: int, event_type: str, occurred_at: datetime | None = None):
        self._require_active_user(user_id)
        occurred_at = occurred_at or datetime.now().astimezone()
        if occurred_at.utcoffset() is None:
            occurred_at = occurred_at.astimezone()
        day = occurred_at.date().isoformat()
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            self._require_open_day(con, occurred_at.date())
            previous = con.execute(
                """SELECT event_type,occurred_at FROM time_events
                   WHERE user_id=? AND occurred_at>=? AND occurred_at<?
                   ORDER BY occurred_at DESC,id DESC LIMIT 1""",
                (user_id, day + "T", day + "T24"),
            ).fetchone()
            last = previous["event_type"] if previous else None
            expected = EXPECTED_NEXT[last]
            can_finish = event_type == "work_end" and last in {"work_start", "break_end"}
            if event_type != expected and not can_finish:
                raise ValueError(f"Aktion nicht möglich. Erwartet: {EVENT_LABELS[expected]}.")
            if previous and occurred_at < datetime.fromisoformat(previous["occurred_at"]):
                raise ValueError("Die Buchung liegt vor der letzten Buchung dieses Tages.")
            con.execute(
                "INSERT INTO time_events(user_id,event_type,occurred_at) VALUES(?,?,?)",
                (user_id, event_type, occurred_at.isoformat(timespec="seconds")),
            )
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (user_id, "time_event", f"{event_type} am {day}", self.db.now()),
            )
            self._enqueue_sync(con, user_id, occurred_at.date())

    def _enqueue_sync(self, connection, user_id: int, day: date):
        now = self.db.now()
        connection.execute(
            """INSERT INTO sync_queue(user_id,work_date,status,attempts,last_error,next_attempt_at,updated_at)
               VALUES(?,?,'pending',0,'',?,?)
               ON CONFLICT(user_id,work_date) DO UPDATE SET
                 status='pending', attempts=0, last_error='', next_attempt_at=excluded.next_attempt_at,
                 updated_at=excluded.updated_at""",
            (user_id, day.isoformat(), now, now),
        )

    def enqueue_sync(self, user_id: int, day: date):
        with self.db.connect() as con:
            self._enqueue_sync(con, user_id, day)

    def due_sync_jobs(self, force: bool = False):
        where = "q.status IN ('pending','failed')"
        parameters = []
        if not force:
            where += " AND q.next_attempt_at<=?"
            parameters.append(self.db.now())
        return self.db.rows(
            f"""SELECT q.*,u.display_name,u.username,u.role,u.active
                FROM sync_queue q JOIN users u ON u.id=q.user_id
                WHERE {where} AND u.active=1
                ORDER BY q.updated_at""",
            parameters,
        )

    def mark_sync_success(self, user_id: int, day: date):
        with self.db.connect() as con:
            con.execute(
                "UPDATE sync_queue SET status='synced',last_error='',updated_at=? WHERE user_id=? AND work_date=?",
                (self.db.now(), user_id, day.isoformat()),
            )

    def mark_sync_failure(self, user_id: int, day: date, error: str):
        with self.db.connect() as con:
            row = con.execute(
                "SELECT attempts FROM sync_queue WHERE user_id=? AND work_date=?",
                (user_id, day.isoformat()),
            ).fetchone()
            attempts = (row["attempts"] if row else 0) + 1
            delay = min(60 * (2 ** min(attempts - 1, 6)), 3600)
            next_attempt = datetime.now().astimezone() + timedelta(seconds=delay)
            con.execute(
                """INSERT INTO sync_queue(user_id,work_date,status,attempts,last_error,next_attempt_at,updated_at)
                   VALUES(?,?,'failed',?,?,?,?)
                   ON CONFLICT(user_id,work_date) DO UPDATE SET
                     status='failed',attempts=excluded.attempts,last_error=excluded.last_error,
                     next_attempt_at=excluded.next_attempt_at,updated_at=excluded.updated_at""",
                (user_id, day.isoformat(), attempts, str(error)[:1000], next_attempt.isoformat(timespec="seconds"), self.db.now()),
            )

    def sync_stats(self):
        rows = self.db.rows(
            "SELECT status,COUNT(*) AS count FROM sync_queue GROUP BY status"
        )
        result = {"pending": 0, "failed": 0, "synced": 0}
        result.update({row["status"]: row["count"] for row in rows})
        return result

    def system_diagnostics(self, admin_id: int):
        """Return a read-only health summary for an active administrator."""
        self._require_admin(admin_id)
        diagnostics = self.db.diagnostics()
        diagnostics.update(
            active_users=self.db.scalar("SELECT COUNT(*) FROM users WHERE active=1"),
            total_users=self.db.scalar("SELECT COUNT(*) FROM users"),
            time_events=self.db.scalar("SELECT COUNT(*) FROM time_events"),
            pending_absences=self.db.scalar(
                "SELECT COUNT(*) FROM absence_requests WHERE status='pending'"
            ),
            pending_corrections=self.db.scalar(
                "SELECT COUNT(*) FROM correction_requests WHERE status='pending'"
            ),
            sync=self.sync_stats(),
        )
        return diagnostics

    def failed_sync_jobs(self, admin_id: int):
        self._require_admin(admin_id)
        return self.db.rows(
            """SELECT q.user_id,q.work_date,q.attempts,q.last_error,
                      q.next_attempt_at,u.display_name
               FROM sync_queue q JOIN users u ON u.id=q.user_id
               WHERE q.status='failed'
               ORDER BY q.updated_at DESC,q.id DESC"""
        )

    def retry_failed_sync_job(self, user_id: int, day: date, admin_id: int):
        self._require_admin(admin_id)
        with self.db.connect() as con:
            result = con.execute(
                """UPDATE sync_queue SET status='pending',next_attempt_at=?,updated_at=?
                   WHERE user_id=? AND work_date=? AND status='failed'""",
                (self.db.now(), self.db.now(), user_id, day.isoformat()),
            )
            if result.rowcount != 1:
                raise ValueError("Dieser Sync-Fehler ist nicht mehr offen.")

    def events_for_day(self, user_id: int, day: date):
        start = day.isoformat() + "T"
        end = start + "24"
        return self.db.rows(
            "SELECT * FROM time_events WHERE user_id=? AND occurred_at>=? AND occurred_at<? ORDER BY occurred_at,id",
            (user_id, start, end),
        )

    def current_state(self, user_id: int):
        events = self.events_for_day(user_id, date.today())
        return (events[-1]["event_type"] if events else None), summarize_events(
            events, target_minutes=self.daily_target_minutes(user_id)
        )

    def daily_target_minutes(self, user_id: int) -> int:
        target = self.db.scalar("SELECT daily_target_minutes FROM users WHERE id=?", (user_id,))
        if target is None:
            raise ValueError("Benutzerkonto nicht gefunden.")
        return int(target)

    def _require_open_day(self, con, day: date):
        if con.execute(
            "SELECT COUNT(*) FROM period_closures WHERE year=? AND month=?",
            (day.year, day.month),
        ).fetchone()[0]:
            raise ValueError(
                f"Der Zeitraum {day.year:04d}-{day.month:02d} ist abgeschlossen."
            )

    def _require_open_range(self, con, start: date, end: date):
        current = date(start.year, start.month, 1)
        last = date(end.year, end.month, 1)
        while current <= last:
            self._require_open_day(con, current)
            if current == last:
                break
            current = date(
                current.year + (current.month == 12),
                1 if current.month == 12 else current.month + 1,
                1,
            )

    def request_absence(self, user_id, absence_type, start_date, end_date, reason=""):
        self._require_active_user(user_id)
        if absence_type not in ABSENCE_LABELS:
            raise ValueError("Unbekannte Abwesenheitsart.")
        try:
            start = date.fromisoformat(start_date.strip())
            end = date.fromisoformat(end_date.strip())
        except (AttributeError, ValueError) as error:
            raise ValueError("Bitte Beginn und Ende als Datum im Format JJJJ-MM-TT eingeben.") from error
        if end < start:
            raise ValueError("Das Enddatum liegt vor dem Startdatum.")
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            overlap = con.execute(
                """SELECT id FROM absence_requests
                   WHERE user_id=? AND status IN ('pending','approved')
                     AND start_date<=? AND end_date>=?
                   LIMIT 1""",
                (user_id, end.isoformat(), start.isoformat()),
            ).fetchone()
            if overlap:
                raise ValueError(
                    "Für diesen Zeitraum besteht bereits ein offener oder genehmigter Abwesenheitsantrag."
                )
            result = con.execute(
                "INSERT INTO absence_requests(user_id,absence_type,start_date,end_date,reason,created_at) VALUES(?,?,?,?,?,?)",
                (user_id, absence_type, start.isoformat(), end.isoformat(), reason.strip(), self.db.now()),
            )
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (
                    user_id,
                    "absence_requested",
                    f"Antrag #{result.lastrowid}: {absence_type}, {start.isoformat()} bis {end.isoformat()}",
                    self.db.now(),
                ),
            )

    def list_absences(self, user_id=None, pending_only=False):
        conditions, params = [], []
        if user_id is not None:
            conditions.append("a.user_id=?")
            params.append(user_id)
        if pending_only:
            conditions.append("a.status='pending'")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        return self.db.rows(
            "SELECT a.*,u.display_name FROM absence_requests a JOIN users u ON u.id=a.user_id"
            + where + " ORDER BY a.created_at DESC,a.id DESC", params,
        )

    def review_absence(self, request_id, admin_id, status):
        self._require_admin(admin_id)
        if status not in {"approved", "rejected"}:
            raise ValueError("Ungültiger Status")
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            request = con.execute(
                "SELECT start_date,end_date FROM absence_requests WHERE id=? AND status='pending'",
                (request_id,),
            ).fetchone()
            if not request:
                raise ValueError("Antrag nicht mehr offen.")
            if status == "approved":
                self._require_open_range(
                    con,
                    date.fromisoformat(request["start_date"]),
                    date.fromisoformat(request["end_date"]),
                )
            result = con.execute(
                "UPDATE absence_requests SET status=?,reviewed_by=?,reviewed_at=? WHERE id=? AND status='pending'",
                (status, admin_id, self.db.now(), request_id),
            )
            if result.rowcount != 1:
                raise ValueError("Antrag nicht mehr offen.")
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (admin_id, "absence_reviewed", f"Antrag #{request_id}: {status}", self.db.now()),
            )

    def request_correction(self, user_id, work_date, start, end, break_minutes, reason):
        self._require_active_user(user_id)
        try:
            work_day = date.fromisoformat(work_date.strip())
        except (AttributeError, ValueError) as error:
            raise ValueError("Bitte das Korrekturdatum im Format JJJJ-MM-TT eingeben.") from error
        try:
            start_time = datetime.strptime(start.strip(), "%H:%M").time()
            end_time = datetime.strptime(end.strip(), "%H:%M").time()
        except (AttributeError, ValueError) as error:
            raise ValueError("Bitte Beginn und Ende als Uhrzeit im Format HH:MM eingeben.") from error
        start_at = datetime.combine(work_day, start_time)
        end_at = datetime.combine(work_day, end_time)
        if end_at <= start_at:
            raise ValueError("Das Arbeitsende muss nach dem Arbeitsbeginn liegen.")
        try:
            if type(break_minutes) not in (int, str):
                raise ValueError
            pause = int(break_minutes)
        except (TypeError, ValueError) as error:
            raise ValueError("Die Pausenzeit muss als ganze Minutenzahl angegeben werden.") from error
        attendance_minutes = int((end_at - start_at).total_seconds() // 60)
        if pause < 0:
            raise ValueError("Die Pausenzeit darf nicht negativ sein.")
        if pause >= attendance_minutes:
            raise ValueError("Die Pausenzeit muss kürzer als die Anwesenheitszeit sein.")
        if not reason.strip():
            raise ValueError("Für die Zeitkorrektur ist eine Begründung erforderlich.")
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            self._require_open_day(con, work_day)
            pending = con.execute(
                """SELECT id FROM correction_requests
                   WHERE user_id=? AND work_date=? AND status='pending'
                   LIMIT 1""",
                (user_id, work_day.isoformat()),
            ).fetchone()
            if pending:
                raise ValueError("Für diesen Arbeitstag besteht bereits ein offener Korrekturantrag.")
            result = con.execute(
                "INSERT INTO correction_requests(user_id,work_date,proposed_start,proposed_end,proposed_break_minutes,reason,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    user_id,
                    work_day.isoformat(),
                    start_time.strftime("%H:%M"),
                    end_time.strftime("%H:%M"),
                    pause,
                    reason.strip(),
                    self.db.now(),
                ),
            )
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (
                    user_id,
                    "correction_requested",
                    f"Antrag #{result.lastrowid}: {work_day.isoformat()}",
                    self.db.now(),
                ),
            )

    def list_corrections(self, user_id=None, pending_only=False):
        conditions, params = [], []
        if user_id is not None:
            conditions.append("c.user_id=?")
            params.append(user_id)
        if pending_only:
            conditions.append("c.status='pending'")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        return self.db.rows(
            "SELECT c.*,u.display_name FROM correction_requests c JOIN users u ON u.id=c.user_id"
            + where + " ORDER BY c.created_at DESC,c.id DESC", params,
        )

    def review_correction(self, request_id, admin_id, status):
        self._require_admin(admin_id)
        if status not in {"approved", "rejected"}:
            raise ValueError("Ungültiger Status")
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT * FROM correction_requests WHERE id=? AND status='pending'",
                (request_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Antrag nicht mehr offen.")
            if status == "approved":
                self._require_open_day(con, date.fromisoformat(row["work_date"]))
            con.execute(
                "UPDATE correction_requests SET status=?,reviewed_by=?,reviewed_at=? WHERE id=?",
                (status, admin_id, self.db.now(), request_id),
            )
            replaced_events = 0
            if status == "approved":
                start = datetime.fromisoformat(f"{row['work_date']}T{row['proposed_start']}").astimezone()
                end = datetime.fromisoformat(f"{row['work_date']}T{row['proposed_end']}").astimezone()
                replaced_events = con.execute(
                    "DELETE FROM time_events WHERE user_id=? AND substr(occurred_at,1,10)=?",
                    (row["user_id"], row["work_date"]),
                ).rowcount
                events = [("work_start", start)]
                if row["proposed_break_minutes"]:
                    working_minutes = int((end - start).total_seconds() // 60) - row["proposed_break_minutes"]
                    break_start = start + timedelta(minutes=working_minutes // 2)
                    break_end = break_start + timedelta(minutes=row["proposed_break_minutes"])
                    events.extend((("break_start", break_start), ("break_end", break_end)))
                events.append(("work_end", end))
                for kind, stamp in events:
                    con.execute("INSERT INTO time_events(user_id,event_type,occurred_at,source,note) VALUES(?,?,?,?,?)", (row["user_id"],kind,stamp.isoformat(timespec="seconds"),"correction",f"Korrekturantrag #{request_id}"))
                self._enqueue_sync(con, row["user_id"], date.fromisoformat(row["work_date"]))
            con.execute(
                "INSERT INTO audit_log(actor_user_id,action,details,created_at) VALUES(?,?,?,?)",
                (
                    admin_id,
                    "correction_reviewed",
                    f"Antrag #{request_id}: {status}, Arbeitstag {row['work_date']}, "
                    f"ersetzte Buchungen: {replaced_events}",
                    self.db.now(),
                ),
            )
        return row["user_id"], date.fromisoformat(row["work_date"])

    def report(self, year: int, month: int):
        try:
            year, month = int(year), int(month)
        except (TypeError, ValueError) as error:
            raise ValueError("Jahr und Monat müssen als Zahlen angegeben werden.") from error
        if not 1 <= month <= 12:
            raise ValueError("Der Monat muss zwischen 1 und 12 liegen.")
        if not 1 <= year <= 9998:
            raise ValueError("Das Jahr muss zwischen 1 und 9998 liegen.")
        prefix = f"{year:04d}-{month:02d}"
        first = date(year, month, 1)
        next_month = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
        now = datetime.now().astimezone()
        statutory_holidays = augsburg_holidays(year)
        holiday_count = sum(first <= day < next_month and day.weekday() < 5
                            for day in statutory_holidays)
        scheduled_days = count_weekdays(first, next_month - timedelta(days=1)) - holiday_count
        result = []
        for user in self.list_users():
            if not user["active"]:
                continue
            rows = self.db.rows(
                """SELECT * FROM time_events
                   WHERE user_id=? AND occurred_at>=? AND occurred_at<?
                   ORDER BY occurred_at,id""",
                (user["id"], prefix, next_month.isoformat()),
            )
            grouped = {}
            for row in rows:
                grouped.setdefault(row["occurred_at"][:10], []).append(row)
            summaries = [
                summarize_events(
                    events,
                    min(now, datetime.fromisoformat(day + "T23:59:59").astimezone()),
                    user["daily_target_minutes"],
                )
                for day, events in grouped.items()
            ]
            absence_days = self._approved_absence_weekdays_by_type(
                user["id"], year, month
            )
            rest_events = self.db.rows(
                """SELECT event_type,occurred_at FROM time_events
                   WHERE user_id=? AND occurred_at>=? AND occurred_at<?
                   ORDER BY occurred_at,id""",
                (
                    user["id"],
                    (
                        datetime.combine(first - timedelta(days=1), time.min)
                        .astimezone().isoformat()
                        if first > date.min else first.isoformat()
                    ),
                    datetime.combine(next_month, time.min).astimezone().isoformat(),
                ),
            )
            rest_violations = len({
                violation.work_date
                for violation in rest_period_violations(rest_events)
                if first <= violation.work_date < next_month
            })
            absence_total = sum(absence_days.values())
            target_minutes = (
                max(0, scheduled_days - absence_total) * user["daily_target_minutes"]
            )
            work_minutes = sum(s.work_minutes for s in summaries)
            result.append({
                "user_id": user["id"],
                "display_name": user["display_name"],
                "vacation_allowance_days": user["annual_vacation_days"],
                "daily_target_minutes": user["daily_target_minutes"],
                "work_minutes": work_minutes,
                "overtime_minutes": sum(s.overtime_minutes for s in summaries),
                "scheduled_days": scheduled_days,
                "statutory_holiday_days": holiday_count,
                "target_minutes": target_minutes,
                "monthly_balance_minutes": work_minutes - target_minutes,
                "warning_days": sum(bool(s.warnings) for s in summaries),
                "rest_violation_days": rest_violations,
                "absence_days": absence_total,
                "vacation_days": absence_days["vacation"],
                "holiday_days": absence_days["holiday"],
                "overtime_reduction_days": absence_days["overtime_reduction"],
                "sick_leave_days": absence_days["sick_leave"],
            })
        return result

    def annual_report(self, year: int):
        try:
            year = int(year)
        except (TypeError, ValueError) as error:
            raise ValueError("Das Jahr muss als Zahl angegeben werden.") from error
        if not 1 <= year <= 9998:
            raise ValueError("Das Jahr muss zwischen 1 und 9998 liegen.")

        summed_fields = (
            "work_minutes",
            "scheduled_days",
            "statutory_holiday_days",
            "target_minutes",
            "monthly_balance_minutes",
            "overtime_minutes",
            "warning_days",
            "rest_violation_days",
            "absence_days",
            "vacation_days",
            "holiday_days",
            "overtime_reduction_days",
            "sick_leave_days",
        )
        result = {}
        for month in range(1, 13):
            for monthly in self.report(year, month):
                summary = result.setdefault(
                    monthly["user_id"],
                    {
                        "user_id": monthly["user_id"],
                        "display_name": monthly["display_name"],
                        "vacation_allowance_days": monthly["vacation_allowance_days"],
                        "daily_target_minutes": monthly["daily_target_minutes"],
                        **{field: 0 for field in summed_fields},
                    },
                )
                for field in summed_fields:
                    summary[field] += monthly[field]
        for summary in result.values():
            summary["vacation_remaining_days"] = (
                summary["vacation_allowance_days"] - summary["vacation_days"]
            )
        return list(result.values())

    def _approved_absence_weekdays(self, user_id, year, month):
        return sum(
            self._approved_absence_weekdays_by_type(user_id, year, month).values()
        )

    def _approved_absence_weekdays_by_type(self, user_id, year, month):
        first = date(year, month, 1)
        next_month = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
        days = {absence_type: set() for absence_type in ABSENCE_LABELS}
        statutory_holidays = set(augsburg_holidays(year))
        rows = self.db.rows(
            """SELECT absence_type,start_date,end_date FROM absence_requests
               WHERE user_id=? AND status='approved' AND start_date<? AND end_date>=?""",
            (user_id, next_month.isoformat(), first.isoformat()),
        )
        for row in rows:
            current, end = max(date.fromisoformat(row["start_date"]), first), min(date.fromisoformat(row["end_date"]), next_month - timedelta(days=1))
            while current <= end:
                if current.weekday() < 5 and current not in statutory_holidays:
                    days[row["absence_type"]].add(current)
                current += timedelta(days=1)
        return {absence_type: len(dates) for absence_type, dates in days.items()}


def format_minutes(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60:02d}:{minutes % 60:02d} h"
