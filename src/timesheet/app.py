from __future__ import annotations

import calendar
import os
import re
import sqlite3
import threading
import tkinter as tk
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .backup_policy import BackupPolicy, run_backup_policy
from .database import Database
from .google_gateway import GoogleConfig, GoogleGateway, automatic_sync_ready
from .reporting import (
    annual_report_csv,
    audit_entries_csv,
    backup_inventory_csv,
    monthly_report_csv,
    system_diagnostics_text,
)
from .reminder_settings import BreakReminderSettings
from .settings import SettingsStore
from .service import (
    ABSENCE_LABELS,
    EVENT_LABELS,
    TimeSheetService,
    break_reminder,
    format_minutes,
)


STATUS_LABELS = {"pending": "Offen", "approved": "Genehmigt", "rejected": "Abgelehnt"}
AUDIT_ACTION_LABELS = {
    "password_changed": "Eigenes Passwort geändert",
    "password_reset": "Passwort zurückgesetzt",
    "user_created": "Benutzer angelegt",
    "user_status_changed": "Kontostatus geändert",
    "user_role_changed": "Benutzerrolle geändert",
    "vacation_allowance_changed": "Urlaubsanspruch geändert",
    "daily_target_changed": "Tägliche Sollzeit geändert",
    "time_event": "Zeitbuchung",
    "absence_requested": "Abwesenheit beantragt",
    "absence_reviewed": "Abwesenheit geprüft",
    "correction_requested": "Zeitkorrektur beantragt",
    "correction_reviewed": "Zeitkorrektur geprüft",
    "database_backup": "Datenbank gesichert",
    "period_closed": "Monat abgeschlossen",
    "period_reopened": "Monat wieder geöffnet",
}


def audit_action_label(action: str) -> str:
    return AUDIT_ACTION_LABELS.get(action, action)


def parse_target_time(value: str) -> int:
    match = re.fullmatch(r"(\d{1,2}):([0-5]\d)", value.strip())
    if not match:
        raise ValueError("Bitte die Sollzeit im Format HH:MM eingeben, zum Beispiel 07:30.")
    minutes = int(match.group(1)) * 60 + int(match.group(2))
    if not 1 <= minutes <= 1440:
        raise ValueError("Die tägliche Sollzeit muss zwischen 00:01 und 24:00 liegen.")
    return minutes

THEMES = {
    "dark": {
        "bg": "#212121",
        "surface": "#2f2f2f",
        "surface_alt": "#383838",
        "text": "#ececec",
        "muted": "#b4b4b4",
        "accent": "#68d5ff",
        "accent_hover": "#9be5ff",
        "selected": "#164e63",
        "danger": "#ff8b8b",
    },
    "light": {
        "bg": "#f4f7f9",
        "surface": "#ffffff",
        "surface_alt": "#e8eef2",
        "text": "#17212b",
        "muted": "#52606d",
        "accent": "#008fbd",
        "accent_hover": "#00b7eb",
        "selected": "#c9effc",
        "danger": "#b42318",
    },
}
NAVIGATION_TAB_PADDING = (14, 10)
NAVIGATION_TAB_WIDTH = 18


def app_data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return base / "TimeSheetManagement"


class TimeSheetApp(tk.Tk):
    def __init__(self, db_path: Path | None = None):
        super().__init__()
        self.title("TimeSheet Management")
        self.geometry("1050x700")
        self.minsize(900, 600)
        self.db = Database(db_path or app_data_dir() / "timesheet.db")
        self.service = TimeSheetService(self.db)
        self.settings = SettingsStore(app_data_dir() / "settings.json")
        self.backup_status = "Automatische Sicherung noch nicht ausgeführt."
        self.run_automatic_backup()
        self.user = None
        self._shown_break_reminder = None
        self._sync_worker_running = False
        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self.theme_name = self.load_theme()
        self.apply_theme()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        if self.service.has_users():
            self.show_login()
        else:
            self.show_first_run()
        self.after(2000, self.schedule_sync_retries)
        self.after(10000, self.check_break_reminder)

    def run_automatic_backup(self):
        policy = BackupPolicy.from_settings(
            self.settings.load(), app_data_dir() / "backups"
        )
        try:
            result = run_backup_policy(self.db, policy)
            if not result["enabled"]:
                self.backup_status = "Automatische Sicherungen sind deaktiviert."
            elif result["created"]:
                self.backup_status = f"Automatische Sicherung erstellt: {result['target']}"
            else:
                self.backup_status = f"Heutige Sicherung bereits vorhanden: {result['target']}"
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.backup_status = f"Automatische Sicherung fehlgeschlagen: {exc}"

    def clear(self):
        for child in self.winfo_children():
            child.destroy()

    @property
    def settings_path(self) -> Path:
        return self.settings.path

    def load_theme(self) -> str:
        try:
            value = self.settings.load().get("theme")
            return value if value in THEMES else "dark"
        except (OSError, ValueError, TypeError):
            return "dark"

    def set_theme(self, display_name: str):
        self.theme_name = "light" if display_name.lower().startswith("hell") else "dark"
        self.apply_theme()
        try:
            self.settings.update(theme=self.theme_name)
        except OSError as exc:
            messagebox.showerror("Design-Einstellungen", f"Speichern fehlgeschlagen: {exc}")

    def apply_theme(self):
        colors = THEMES[self.theme_name]
        self.configure(background=colors["bg"])
        common = {"background": colors["bg"], "foreground": colors["text"]}
        self.style.configure("TFrame", background=colors["bg"])
        self.style.configure("TLabel", **common, font=("Segoe UI", 10))
        self.style.configure("Title.TLabel", **common, font=("Segoe UI", 20, "bold"))
        self.style.configure("Heading.TLabel", **common, font=("Segoe UI", 12, "bold"))
        self.style.configure(
            "Muted.TLabel", background=colors["bg"], foreground=colors["muted"]
        )
        self.style.configure(
            "Warning.TLabel", background=colors["bg"], foreground=colors["danger"],
            font=("Segoe UI", 11, "bold")
        )
        self.style.configure(
            "TButton", background=colors["surface"], foreground=colors["text"],
            bordercolor=colors["accent"], lightcolor=colors["accent"], darkcolor=colors["accent"],
            padding=(10, 7), font=("Segoe UI", 10), relief="solid", borderwidth=1,
        )
        self.style.map("TButton", background=[("active", colors["surface_alt"]), ("pressed", colors["selected"])], foreground=[("active", colors["accent_hover"])])
        self.style.configure("Action.TButton", padding=(15, 12), font=("Segoe UI", 11, "bold"), foreground=colors["accent"])
        self.style.configure("TEntry", fieldbackground=colors["surface"], foreground=colors["text"], insertcolor=colors["text"], bordercolor=colors["accent"], padding=6)
        self.style.configure("TCombobox", fieldbackground=colors["surface"], background=colors["surface"], foreground=colors["text"], arrowcolor=colors["accent"], bordercolor=colors["accent"], padding=5)
        self.style.map("TCombobox", fieldbackground=[("readonly", colors["surface"])], foreground=[("readonly", colors["text"])])
        self.option_add("*TCombobox*Listbox.background", colors["surface"])
        self.option_add("*TCombobox*Listbox.foreground", colors["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", colors["selected"])
        self.style.configure("App.TNotebook", background=colors["bg"], borderwidth=0)
        self.style.configure(
            "App.TNotebook.Tab",
            background=colors["surface"],
            foreground=colors["muted"],
            padding=NAVIGATION_TAB_PADDING,
            width=NAVIGATION_TAB_WIDTH,
            anchor="center",
            borderwidth=1,
            relief="flat",
            bordercolor=colors["bg"],
            lightcolor=colors["bg"],
            darkcolor=colors["bg"],
        )
        self.style.map(
            "App.TNotebook.Tab",
            background=[("selected", colors["surface_alt"]), ("!selected", colors["surface"])],
            foreground=[("selected", colors["accent"]), ("!selected", colors["muted"])],
            padding=[("selected", NAVIGATION_TAB_PADDING), ("!selected", NAVIGATION_TAB_PADDING)],
            expand=[("selected", (0, 0, 0, 0)), ("!selected", (0, 0, 0, 0))],
            bordercolor=[("selected", colors["accent"]), ("!selected", colors["bg"])],
            lightcolor=[("selected", colors["accent"]), ("!selected", colors["bg"])],
            darkcolor=[("selected", colors["accent"]), ("!selected", colors["bg"])],
        )
        self.style.configure("Treeview", background=colors["surface"], fieldbackground=colors["surface"], foreground=colors["text"], bordercolor=colors["accent"], rowheight=27)
        self.style.configure("Treeview.Heading", background=colors["surface_alt"], foreground=colors["accent"], bordercolor=colors["accent"], font=("Segoe UI", 10, "bold"))
        self.style.map("Treeview", background=[("selected", colors["selected"])], foreground=[("selected", colors["text"])])
        self.style.configure("TLabelframe", background=colors["bg"], bordercolor=colors["accent"], relief="solid", borderwidth=1)
        self.style.configure(
            "TLabelframe.Label", background=colors["bg"], foreground=colors["accent"],
            font=("Segoe UI", 10, "bold")
        )
        self.style.configure("TPanedwindow", background=colors["bg"])

    def add_theme_selector(self, parent):
        wrapper = ttk.Frame(parent)
        ttk.Label(wrapper, text="Darstellung", style="Muted.TLabel").pack(side="left", padx=(0, 7))
        selector = ttk.Combobox(wrapper, state="readonly", width=9, values=("Dunkel", "Hell"))
        selector.set("Dunkel" if self.theme_name == "dark" else "Hell")
        selector.bind("<<ComboboxSelected>>", lambda _event: self.set_theme(selector.get()))
        selector.pack(side="left")
        return wrapper

    def google_config(self) -> GoogleConfig:
        settings = self.settings.load()
        return GoogleConfig(
            credentials_path=Path(
                settings.get("google_credentials_path")
                or app_data_dir() / "credentials.json"
            ),
            token_path=app_data_dir() / "token.json",
            spreadsheet_id=settings.get("google_spreadsheet_id", ""),
        )

    def sync_user_day(self, user, day: date, interactive=False):
        gateway = GoogleGateway(self.google_config())
        row = self.service.sheet_row_for_day(user["id"], day)
        return gateway.sync_day(user["display_name"], row, interactive=interactive)

    def sync_in_background(self, user, day: date):
        self.retry_pending_syncs(force=True)

    def retry_pending_syncs(self, force=False):
        if self._sync_worker_running:
            return
        config = self.google_config()
        try:
            ready = automatic_sync_ready(config)
        except Exception as exc:
            self.google_status(f"Google-Sync nicht verfügbar: {exc}", True)
            return
        if not ready:
            return
        jobs = self.service.due_sync_jobs(force=force)
        if not jobs:
            self.refresh_sync_status()
            return
        self._sync_worker_running = True

        def work():
            successes = 0
            failures = 0
            last_error = ""
            for job in jobs:
                work_day = date.fromisoformat(job["work_date"])
                try:
                    self.sync_user_day(job, work_day)
                    self.service.mark_sync_success(job["user_id"], work_day)
                    successes += 1
                except Exception as exc:
                    last_error = str(exc)
                    self.service.mark_sync_failure(job["user_id"], work_day, last_error)
                    failures += 1

            def complete():
                self._sync_worker_running = False
                if failures:
                    self.google_status(
                        f"Google Sheets: {successes} übertragen, {failures} ausstehend · {last_error}",
                        True,
                    )
                else:
                    self.google_status(
                        f"Google Sheets: {successes} Tageszeile(n) synchronisiert", False
                    )
                self.refresh_sync_status()

            self.after(0, complete)

        threading.Thread(target=work, daemon=True).start()

    def schedule_sync_retries(self):
        self.retry_pending_syncs()
        self.after(60_000, self.schedule_sync_retries)

    def refresh_sync_status(self):
        stats = self.service.sync_stats()
        text = (
            f"Syncstatus: {stats['pending']} ausstehend · "
            f"{stats['failed']} Fehler · {stats['synced']} synchronisiert"
        )
        if hasattr(self, "queue_status_label") and self.queue_status_label.winfo_exists():
            self.queue_status_label.configure(
                text=text,
                style="Warning.TLabel" if stats["failed"] else "Muted.TLabel",
            )
        if hasattr(self, "failed_sync_tree") and self.failed_sync_tree.winfo_exists() and self.user and self.user["role"] == "admin":
            self.refresh_failed_syncs()

    def google_status(self, text: str, error: bool):
        for attribute in ("time_sync_label", "sync_status_label"):
            label = getattr(self, attribute, None)
            if label is not None and label.winfo_exists():
                label.configure(
                    text=text, style="Warning.TLabel" if error else "Muted.TLabel"
                )

    def show_first_run(self):
        self.clear()
        frame = ttk.Frame(self, padding=40)
        frame.place(relx=.5, rely=.45, anchor="center")
        ttk.Label(frame, text="Ersteinrichtung", style="Title.TLabel").grid(row=0, column=0, columnspan=2, pady=(0, 10))
        ttk.Label(frame, text="Lege das lokale Administratorkonto an.").grid(row=1, column=0, columnspan=2, pady=(0, 20))
        fields = [("Benutzername", "username"), ("Anzeigename", "name"), ("Passwort (mind. 8 Zeichen)", "password")]
        entries = {}
        for row, (label, key) in enumerate(fields, 2):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 15), pady=6)
            entry = ttk.Entry(frame, width=32, show="*" if key == "password" else "")
            entry.grid(row=row, column=1, pady=6)
            entries[key] = entry

        def create():
            try:
                self.service.create_user(entries["username"].get(), entries["name"].get(), entries["password"].get(), "admin")
                messagebox.showinfo("Erstellt", "Administratorkonto wurde angelegt.")
                self.show_login()
            except Exception as exc:
                messagebox.showerror("Nicht möglich", str(exc))

        ttk.Button(frame, text="Einrichtung abschließen", command=create, style="Action.TButton").grid(row=5, column=0, columnspan=2, pady=20)
        self.add_theme_selector(frame).grid(row=6, column=0, columnspan=2, pady=(5, 0))

    def show_login(self):
        self.clear()
        self.user = None
        self._shown_break_reminder = None
        frame = ttk.Frame(self, padding=40)
        frame.place(relx=.5, rely=.45, anchor="center")
        ttk.Label(frame, text="TimeSheet Management", style="Title.TLabel").grid(row=0, column=0, columnspan=2, pady=(0, 25))
        ttk.Label(frame, text="Benutzername").grid(row=1, column=0, sticky="w", padx=(0, 15), pady=7)
        username = ttk.Entry(frame, width=30)
        username.grid(row=1, column=1, pady=7)
        ttk.Label(frame, text="Passwort").grid(row=2, column=0, sticky="w", padx=(0, 15), pady=7)
        password = ttk.Entry(frame, width=30, show="*")
        password.grid(row=2, column=1, pady=7)

        def login(event=None):
            user = self.service.authenticate(username.get(), password.get())
            if not user:
                messagebox.showerror("Anmeldung fehlgeschlagen", "Benutzername oder Passwort ist falsch.")
                return
            self.user = user
            self.show_dashboard()

        password.bind("<Return>", login)
        ttk.Button(frame, text="Anmelden", command=login, style="Action.TButton").grid(row=3, column=0, columnspan=2, pady=20)
        self.add_theme_selector(frame).grid(row=4, column=0, columnspan=2)
        username.focus_set()

    def show_dashboard(self):
        self.clear()
        header = ttk.Frame(self, padding=(20, 12))
        header.pack(fill="x")
        ttk.Label(header, text=f"Hallo, {self.user['display_name']}", style="Heading.TLabel").pack(side="left")
        ttk.Button(header, text="Abmelden", command=self.show_login).pack(side="right")
        self.add_theme_selector(header).pack(side="right", padx=15)
        notebook = ttk.Notebook(self, style="App.TNotebook")
        notebook.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        self.time_tab = ttk.Frame(notebook, padding=20)
        self.absence_tab = ttk.Frame(notebook, padding=20)
        self.correction_tab = ttk.Frame(notebook, padding=20)
        self.account_tab = ttk.Frame(notebook, padding=20)
        notebook.add(self.time_tab, text="Arbeitszeit")
        notebook.add(self.absence_tab, text="Abwesenheiten")
        notebook.add(self.correction_tab, text="Korrekturen")
        notebook.add(self.account_tab, text="Mein Konto")
        if self.user["role"] == "admin":
            self.admin_tab = ttk.Frame(notebook, padding=20)
            self.report_tab = ttk.Frame(notebook, padding=20)
            notebook.add(self.admin_tab, text="Administration")
            notebook.add(self.report_tab, text="Auswertung")
            self.build_admin_tab()
            self.build_report_tab()
        self.build_time_tab()
        self.build_absence_tab()
        self.build_correction_tab()
        self.build_account_tab()

    def build_account_tab(self):
        tab = self.account_tab
        ttk.Label(tab, text="Mein Konto", style="Title.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        ttk.Label(
            tab,
            text=f"Angemeldet als {self.user['display_name']} ({self.user['username']})",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 24))

        fields = {}
        for row, label in enumerate(
            ("Bisheriges Passwort", "Neues Passwort", "Neues Passwort bestätigen"), 2
        ):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=7)
            entry = ttk.Entry(tab, width=36, show="*")
            entry.grid(row=row, column=1, sticky="w", padx=(18, 0), pady=7)
            fields[label] = entry

        feedback = ttk.Label(tab, style="Muted.TLabel")
        feedback.grid(row=6, column=0, columnspan=2, sticky="w", pady=(12, 0))

        def change_password():
            current = fields["Bisheriges Passwort"].get()
            new = fields["Neues Passwort"].get()
            confirmation = fields["Neues Passwort bestätigen"].get()
            if new != confirmation:
                feedback.configure(
                    text="Die beiden neuen Passwörter stimmen nicht überein.",
                    style="Warning.TLabel",
                )
                return
            try:
                self.service.change_password(self.user["id"], current, new)
            except Exception as exc:
                feedback.configure(text=str(exc), style="Warning.TLabel")
                return
            for entry in fields.values():
                entry.delete(0, "end")
            feedback.configure(
                text="Passwort erfolgreich geändert.", style="Muted.TLabel"
            )
            messagebox.showinfo(
                "Passwort geändert",
                "Das neue Passwort ist ab der nächsten Anmeldung aktiv.",
            )

        ttk.Button(
            tab,
            text="Passwort ändern",
            command=change_password,
            style="Action.TButton",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(20, 0))

        reminder_settings = BreakReminderSettings.from_settings(self.settings.load())
        reminder_enabled = tk.BooleanVar(value=reminder_settings.enabled)
        reminder_notice = tk.StringVar(value=str(reminder_settings.notice_minutes))

        def save_reminder_setting():
            try:
                notice = int(reminder_notice.get())
            except (ValueError, tk.TclError):
                notice = 0
            if not 5 <= notice <= 60:
                messagebox.showerror(
                    "Pausenerinnerungen",
                    "Der Vorwarnzeitraum muss zwischen 5 und 60 Minuten liegen.",
                )
                return
            try:
                self.settings.update(
                    break_reminders_enabled=reminder_enabled.get(),
                    break_reminder_notice_minutes=notice,
                )
            except OSError as exc:
                messagebox.showerror("Pausenerinnerungen", f"Speichern fehlgeschlagen: {exc}")

        ttk.Separator(tab, orient="horizontal").grid(
            row=7, column=0, columnspan=2, sticky="ew", pady=(28, 16)
        )
        ttk.Checkbutton(
            tab,
            text="Pausenerinnerungen anzeigen",
            variable=reminder_enabled,
        ).grid(row=8, column=0, columnspan=2, sticky="w")
        ttk.Label(tab, text="Vorwarnung vor 6 Stunden (Minuten)").grid(
            row=9, column=0, sticky="w", pady=(10, 0)
        )
        ttk.Spinbox(
            tab, from_=5, to=60, increment=5, width=8, textvariable=reminder_notice
        ).grid(row=9, column=1, sticky="w", padx=(18, 0), pady=(10, 0))
        ttk.Button(
            tab, text="Erinnerungseinstellungen speichern", command=save_reminder_setting
        ).grid(row=10, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Label(
            tab,
            text="Die dringende Erinnerung erscheint immer ab 6 Stunden ohne Pause.",
            style="Muted.TLabel",
        ).grid(row=11, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def build_time_tab(self):
        tab = self.time_tab
        ttk.Label(tab, text="Heutiger Arbeitstag", style="Title.TLabel").pack(anchor="w")
        self.clock_label = ttk.Label(tab, font=("Segoe UI", 26))
        self.clock_label.pack(anchor="w", pady=(8, 20))
        self.state_label = ttk.Label(tab, style="Heading.TLabel")
        self.state_label.pack(anchor="w", pady=5)
        self.summary_label = ttk.Label(tab, font=("Segoe UI", 12))
        self.summary_label.pack(anchor="w", pady=5)
        self.warning_label = ttk.Label(tab, style="Warning.TLabel")
        self.warning_label.pack(anchor="w", pady=(5, 8))
        self.break_reminder_label = ttk.Label(tab, style="Muted.TLabel")
        self.break_reminder_label.pack(anchor="w", pady=(0, 20))
        self.time_sync_label = ttk.Label(
            tab, text="Google Sheets: wartet auf eine Buchung", style="Muted.TLabel"
        )
        self.time_sync_label.pack(anchor="w", pady=(0, 12))
        buttons = ttk.Frame(tab)
        buttons.pack(anchor="w", pady=10)
        for col, (text, kind) in enumerate((("Arbeit beginnen", "work_start"), ("Pause beginnen", "break_start"), ("Pause beenden", "break_end"), ("Arbeit beenden", "work_end"))):
            ttk.Button(buttons, text=text, command=lambda k=kind: self.do_event(k), style="Action.TButton").grid(row=0, column=col, padx=(0, 10))
        ttk.Label(tab, text="Buchungen heute", style="Heading.TLabel").pack(anchor="w", pady=(30, 8))
        self.event_tree = ttk.Treeview(tab, columns=("time", "event"), show="headings", height=8)
        self.event_tree.heading("time", text="Uhrzeit")
        self.event_tree.heading("event", text="Ereignis")
        self.event_tree.column("time", width=130, stretch=False)
        self.event_tree.pack(fill="x")
        self.refresh_time()
        self.tick()

    def tick(self):
        if not self.user or not hasattr(self, "clock_label") or not self.clock_label.winfo_exists():
            return
        self.clock_label.configure(text=datetime.now().strftime("%d.%m.%Y  %H:%M:%S"))
        self.after(1000, self.tick)

    def check_break_reminder(self):
        try:
            reminder_settings = BreakReminderSettings.from_settings(self.settings.load())
            if not self.user or not reminder_settings.enabled:
                self._shown_break_reminder = None
                if hasattr(self, "break_reminder_label") and self.break_reminder_label.winfo_exists():
                    self.break_reminder_label.configure(
                        text="Pausenerinnerungen sind deaktiviert.", style="Muted.TLabel"
                    )
                return
            reminder = break_reminder(
                self.service.events_for_day(self.user["id"], date.today()),
                upcoming_notice_minutes=reminder_settings.notice_minutes,
            )
            if reminder is None:
                self._shown_break_reminder = None
                if hasattr(self, "break_reminder_label") and self.break_reminder_label.winfo_exists():
                    self.break_reminder_label.configure(
                        text=f"Pausenerinnerung aktiv · Vorwarnung {reminder_settings.notice_minutes} Minuten vor der 6-Stunden-Grenze.",
                        style="Muted.TLabel",
                    )
                return
            if hasattr(self, "break_reminder_label") and self.break_reminder_label.winfo_exists():
                self.break_reminder_label.configure(
                    text=reminder.message, style="Warning.TLabel"
                )
            reminder_key = (self.user["id"], date.today(), reminder.level)
            if reminder_key == self._shown_break_reminder:
                return
            self._shown_break_reminder = reminder_key
            title = "Pause bald einplanen" if reminder.level == "upcoming" else "Pause erforderlich"
            messagebox.showwarning(title, reminder.message)
        finally:
            self.after(60000, self.check_break_reminder)

    def do_event(self, kind):
        try:
            self.service.record_event(self.user["id"], kind)
            self.refresh_time()
            self.sync_in_background(self.user, date.today())
        except Exception as exc:
            messagebox.showerror("Buchung nicht möglich", str(exc))

    def refresh_time(self):
        state, summary = self.service.current_state(self.user["id"])
        labels = {None: "Noch nicht begonnen", "work_start": "Bei der Arbeit", "break_start": "In Pause", "break_end": "Bei der Arbeit", "work_end": "Arbeitstag beendet"}
        self.state_label.configure(text=f"Status: {labels[state]}")
        self.summary_label.configure(text=f"Arbeitszeit: {format_minutes(summary.work_minutes)}   Pause: {format_minutes(summary.break_minutes)}   Tagessaldo: {format_minutes(summary.overtime_minutes)}")
        self.warning_label.configure(text=" · ".join(summary.warnings))
        for item in self.event_tree.get_children():
            self.event_tree.delete(item)
        for event in self.service.events_for_day(self.user["id"], date.today()):
            stamp = datetime.fromisoformat(event["occurred_at"]).strftime("%H:%M:%S")
            self.event_tree.insert("", "end", values=(stamp, EVENT_LABELS[event["event_type"]]))

    def build_absence_tab(self):
        tab = self.absence_tab
        ttk.Label(tab, text="Abwesenheit beantragen", style="Title.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 15))
        ttk.Label(tab, text="Art").grid(row=1, column=0, sticky="w")
        type_box = ttk.Combobox(tab, state="readonly", values=list(ABSENCE_LABELS.values()), width=22)
        type_box.current(0)
        type_box.grid(row=2, column=0, padx=(0, 10), sticky="w")
        ttk.Label(tab, text="Von (JJJJ-MM-TT)").grid(row=1, column=1, sticky="w")
        start = ttk.Entry(tab, width=16); start.insert(0, date.today().isoformat()); start.grid(row=2, column=1, padx=(0, 10))
        ttk.Label(tab, text="Bis (JJJJ-MM-TT)").grid(row=1, column=2, sticky="w")
        end = ttk.Entry(tab, width=16); end.insert(0, date.today().isoformat()); end.grid(row=2, column=2, padx=(0, 10))
        ttk.Label(tab, text="Bemerkung").grid(row=3, column=0, sticky="w", pady=(12, 0))
        reason = ttk.Entry(tab, width=65); reason.grid(row=4, column=0, columnspan=3, sticky="ew")

        def submit():
            try:
                kind = next(key for key, value in ABSENCE_LABELS.items() if value == type_box.get())
                self.service.request_absence(self.user["id"], kind, start.get(), end.get(), reason.get())
                messagebox.showinfo("Gesendet", "Der Antrag wurde zur Genehmigung eingereicht.")
                reason.delete(0, "end")
                self.refresh_absences()
            except Exception as exc:
                messagebox.showerror("Nicht möglich", str(exc))
        ttk.Button(tab, text="Antrag einreichen", command=submit).grid(row=2, column=3, padx=10)
        ttk.Label(
            tab,
            text="Offene oder genehmigte Anträge dürfen sich zeitlich nicht überschneiden.",
            style="Muted.TLabel",
        ).grid(row=5, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(tab, text="Meine Anträge", style="Heading.TLabel").grid(row=6, column=0, columnspan=4, sticky="w", pady=(24, 8))
        self.absence_tree = ttk.Treeview(tab, columns=("type","start","end","status"), show="headings", height=13)
        for column, label in (("type","Art"),("start","Von"),("end","Bis"),("status","Status")):
            self.absence_tree.heading(column, text=label)
        self.absence_tree.grid(row=7, column=0, columnspan=4, sticky="nsew")
        tab.rowconfigure(7, weight=1); tab.columnconfigure(2, weight=1)
        self.refresh_absences()

    def refresh_absences(self):
        for item in self.absence_tree.get_children(): self.absence_tree.delete(item)
        for row in self.service.list_absences(self.user["id"]):
            self.absence_tree.insert("", "end", values=(ABSENCE_LABELS[row["absence_type"]],row["start_date"],row["end_date"],STATUS_LABELS[row["status"]]))

    def build_correction_tab(self):
        tab = self.correction_tab
        ttk.Label(tab, text="Zeitkorrektur beantragen", style="Title.TLabel").grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 15))
        defaults = (("Datum", date.today().isoformat()),("Beginn", "08:00"),("Ende", "16:30"),("Pause (Min.)", "30"))
        entries = {}
        for col, (label, default) in enumerate(defaults):
            ttk.Label(tab, text=label).grid(row=1, column=col, sticky="w")
            entry = ttk.Entry(tab, width=16); entry.insert(0, default); entry.grid(row=2, column=col, padx=(0,10)); entries[label]=entry
        ttk.Label(tab, text="Begründung").grid(row=3, column=0, sticky="w", pady=(12,0))
        reason = ttk.Entry(tab, width=70); reason.grid(row=4, column=0, columnspan=4, sticky="ew")
        def submit():
            try:
                self.service.request_correction(self.user["id"], entries["Datum"].get(), entries["Beginn"].get(), entries["Ende"].get(), entries["Pause (Min.)"].get(), reason.get())
                messagebox.showinfo("Gesendet", "Die Korrektur wurde zur Genehmigung eingereicht.")
                reason.delete(0, "end")
                self.refresh_corrections()
            except Exception as exc: messagebox.showerror("Nicht möglich", str(exc))
        ttk.Button(tab, text="Korrektur einreichen", command=submit).grid(row=2, column=4)
        ttk.Label(
            tab,
            text="Ende muss nach Beginn liegen; die Pause muss kürzer als die Anwesenheit sein.",
            style="Muted.TLabel",
        ).grid(row=5, column=0, columnspan=5, sticky="w", pady=(10, 0))
        ttk.Label(tab, text="Meine Korrekturen", style="Heading.TLabel").grid(row=6, column=0, columnspan=5, sticky="w", pady=(24,8))
        self.correction_tree = ttk.Treeview(tab, columns=("date","start","end","break","status"), show="headings", height=13)
        for column,label in (("date","Datum"),("start","Beginn"),("end","Ende"),("break","Pause"),("status","Status")): self.correction_tree.heading(column,text=label)
        self.correction_tree.grid(row=7,column=0,columnspan=5,sticky="nsew")
        tab.rowconfigure(7,weight=1); tab.columnconfigure(3,weight=1)
        self.refresh_corrections()

    def refresh_corrections(self):
        for item in self.correction_tree.get_children(): self.correction_tree.delete(item)
        for row in self.service.list_corrections(self.user["id"]):
            self.correction_tree.insert("","end",values=(row["work_date"],row["proposed_start"],row["proposed_end"],row["proposed_break_minutes"],STATUS_LABELS[row["status"]]))

    def build_admin_tab(self):
        tab = self.admin_tab
        ttk.Label(tab, text="Administration", style="Title.TLabel").pack(anchor="w")
        admin_actions = ttk.Frame(tab)
        admin_actions.pack(anchor="w", pady=(8, 0))
        ttk.Button(
            admin_actions, text="Datenbank sichern", command=self.backup_database
        ).pack(side="left")
        ttk.Button(
            admin_actions, text="Systemdiagnose", command=self.show_system_diagnostics
        ).pack(side="left", padx=(8, 0))
        backup_settings = BackupPolicy.from_settings(
            self.settings.load(), app_data_dir() / "backups"
        )
        backup_box = ttk.LabelFrame(tab, text="Automatische Sicherungen", padding=10)
        backup_box.pack(fill="x", pady=(12, 0))
        backup_enabled = tk.BooleanVar(value=backup_settings.enabled)
        ttk.Checkbutton(
            backup_box, text="Tägliche Sicherung aktivieren", variable=backup_enabled
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(backup_box, text="Ordner").grid(row=1, column=0, sticky="w", pady=(8, 0))
        backup_directory = ttk.Entry(backup_box, width=55)
        backup_directory.insert(0, str(backup_settings.directory))
        backup_directory.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        ttk.Label(backup_box, text="Anzahl Sicherungen").grid(
            row=1, column=2, sticky="w", pady=(8, 0)
        )
        backup_retention = ttk.Spinbox(backup_box, from_=1, to=3650, width=8)
        backup_retention.set(backup_settings.retention_count)
        backup_retention.grid(row=2, column=2, sticky="w")

        def choose_backup_directory():
            selected = filedialog.askdirectory(title="Ordner für automatische Sicherungen")
            if selected:
                backup_directory.delete(0, "end")
                backup_directory.insert(0, selected)

        def save_backup_settings():
            try:
                retention = int(backup_retention.get())
                if not 1 <= retention <= 3650:
                    raise ValueError("Die Anzahl muss zwischen 1 und 3650 liegen.")
                if not backup_directory.get().strip():
                    raise ValueError("Bitte einen Sicherungsordner auswählen.")
                self.settings.update(
                    automatic_backup_enabled=backup_enabled.get(),
                    automatic_backup_directory=backup_directory.get().strip(),
                    automatic_backup_retention=retention,
                )
                self.run_automatic_backup()
                backup_status.configure(text=self.backup_status)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Backup-Einstellungen", str(exc))

        ttk.Button(
            backup_box, text="Ordner wählen", command=choose_backup_directory
        ).grid(row=2, column=1, padx=(0, 8))
        ttk.Button(
            backup_box, text="Speichern und jetzt prüfen", command=save_backup_settings
        ).grid(row=2, column=3, padx=(8, 0))
        ttk.Button(
            backup_box, text="Sicherungen anzeigen", command=self.show_automatic_backups
        ).grid(row=2, column=4, padx=(8, 0))
        backup_status = ttk.Label(backup_box, text=self.backup_status, style="Muted.TLabel")
        backup_status.grid(row=3, column=0, columnspan=5, sticky="w", pady=(8, 0))
        backup_box.columnconfigure(0, weight=1)
        user_box = ttk.LabelFrame(tab, text="Mitarbeiter anlegen", padding=12)
        user_box.pack(fill="x", pady=12)
        fields = {}
        for col, label in enumerate(("Benutzername", "Anzeigename", "Passwort")):
            ttk.Label(user_box, text=label).grid(row=0,column=col,sticky="w")
            entry=ttk.Entry(user_box,width=22,show="*" if label=="Passwort" else ""); entry.grid(row=1,column=col,padx=(0,10)); fields[label]=entry
        def add_user():
            try:
                self.service.create_user(
                    fields["Benutzername"].get(),
                    fields["Anzeigename"].get(),
                    fields["Passwort"].get(),
                    actor_user_id=self.user["id"],
                )
                messagebox.showinfo("Erstellt", "Mitarbeiterkonto wurde angelegt.")
                self.refresh_admin()
            except Exception as exc: messagebox.showerror("Nicht möglich", str(exc))
        ttk.Button(user_box,text="Mitarbeiter anlegen",command=add_user).grid(row=1,column=3)
        google_box = ttk.LabelFrame(tab, text="Google Sheets", padding=12)
        google_box.pack(fill="x", pady=(0, 12))
        current_google = self.settings.load()
        ttk.Label(google_box, text="Spreadsheet-ID oder URL").grid(row=0, column=0, sticky="w")
        spreadsheet = ttk.Entry(google_box, width=38)
        spreadsheet.insert(0, current_google.get("google_spreadsheet_id", ""))
        spreadsheet.grid(row=1, column=0, padx=(0, 10), sticky="ew")
        ttk.Label(google_box, text="Google-Zugangsdaten (JSON)").grid(row=0, column=1, sticky="w")
        credentials = ttk.Entry(google_box, width=38)
        credentials.insert(0, current_google.get("google_credentials_path", str(app_data_dir() / "credentials.json")))
        credentials.grid(row=1, column=1, padx=(0, 8), sticky="ew")

        def browse_credentials():
            selected = filedialog.askopenfilename(
                title="Google-Zugangsdaten auswählen",
                filetypes=(("JSON-Dateien", "*.json"), ("Alle Dateien", "*.*")),
            )
            if selected:
                credentials.delete(0, "end")
                credentials.insert(0, selected)

        def save_google_settings():
            raw = spreadsheet.get().strip()
            match = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", raw)
            spreadsheet_id = match.group(1) if match else raw
            self.settings.update(
                google_spreadsheet_id=spreadsheet_id,
                google_credentials_path=credentials.get().strip(),
            )
            spreadsheet.delete(0, "end")
            spreadsheet.insert(0, spreadsheet_id)
            self.google_status("Google-Einstellungen gespeichert.", False)

        def connect_google():
            save_google_settings()
            self.google_status("Google-Verbindung wird geprüft …", False)
            try:
                title = GoogleGateway(self.google_config()).spreadsheet_title(interactive=True)
                self.google_status(f"Verbunden mit: {title}", False)
                self.retry_pending_syncs(force=True)
                messagebox.showinfo("Google Sheets", f"Verbindung erfolgreich: {title}")
            except Exception as exc:
                self.google_status(str(exc), True)
                messagebox.showerror("Google-Verbindung fehlgeschlagen", str(exc))

        def sync_all():
            save_google_settings()
            count = 0
            for employee in self.service.list_users():
                for work_day in self.service.event_days(employee["id"]):
                    self.service.enqueue_sync(employee["id"], work_day)
                    count += 1
            self.google_status(f"{count} Tageszeilen zur Synchronisierung vorgemerkt …", False)
            self.refresh_sync_status()
            self.retry_pending_syncs(force=True)

        ttk.Button(google_box, text="Datei wählen", command=browse_credentials).grid(row=1, column=2, padx=(0, 8))
        ttk.Button(google_box, text="Speichern", command=save_google_settings).grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Button(google_box, text="Verbinden / testen", command=connect_google).grid(row=2, column=1, sticky="w", pady=(8, 0))
        ttk.Button(google_box, text="Alles synchronisieren", command=sync_all).grid(row=2, column=2, sticky="w", pady=(8, 0))
        google_box.columnconfigure(0, weight=1)
        google_box.columnconfigure(1, weight=1)
        self.sync_status_label = ttk.Label(google_box, text="Noch nicht verbunden.", style="Muted.TLabel")
        self.sync_status_label.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.queue_status_label = ttk.Label(google_box, style="Muted.TLabel")
        self.queue_status_label.grid(row=4, column=0, columnspan=3, sticky="w", pady=(4, 0))
        failed_frame = ttk.LabelFrame(google_box, text="Fehlgeschlagene Übertragungen", padding=6)
        failed_frame.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.failed_sync_tree = ttk.Treeview(
            failed_frame, columns=("employee", "day", "attempts", "retry", "error"),
            show="headings", height=4,
        )
        for column, label in (("employee", "Mitarbeiter"), ("day", "Datum"),
                              ("attempts", "Versuche"), ("retry", "Nächster Versuch"),
                              ("error", "Letzter Fehler")):
            self.failed_sync_tree.heading(column, text=label)
        self.failed_sync_tree.pack(fill="x")
        ttk.Button(
            failed_frame, text="Ausgewählten erneut versuchen",
            command=self.retry_selected_sync,
        ).pack(anchor="w", pady=(6, 0))
        self.refresh_sync_status()
        users_frame = ttk.LabelFrame(tab, text="Mitarbeiterkonten", padding=8)
        users_frame.pack(fill="x", pady=(0, 12))
        self.user_tree = ttk.Treeview(
            users_frame,
            columns=("username", "name", "role", "target", "vacation", "status"),
            show="headings",
            height=5,
        )
        for column, label in (
            ("username", "Benutzername"),
            ("name", "Anzeigename"),
            ("role", "Rolle"),
            ("target", "Tägl. Sollzeit"),
            ("vacation", "Jahresurlaub"),
            ("status", "Status"),
        ):
            self.user_tree.heading(column, text=label)
        self.user_tree.pack(fill="x")
        ttk.Button(
            users_frame,
            text="Ausgewähltes Konto aktivieren / deaktivieren",
            command=self.toggle_selected_user,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(
            users_frame, text="Passwort zurücksetzen",
            command=self.reset_selected_user_password,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(
            users_frame, text="Rolle wechseln",
            command=self.toggle_selected_user_role,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(
            users_frame, text="Urlaubsanspruch ändern",
            command=self.change_selected_vacation_allowance,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Button(
            users_frame, text="Tägliche Sollzeit ändern",
            command=self.change_selected_daily_target,
        ).pack(anchor="w", pady=(6, 0))
        panes = ttk.Panedwindow(tab, orient="horizontal"); panes.pack(fill="both",expand=True)
        absence_frame=ttk.LabelFrame(panes,text="Offene Abwesenheiten",padding=8); correction_frame=ttk.LabelFrame(panes,text="Offene Korrekturen",padding=8)
        audit_frame = ttk.LabelFrame(panes, text="Audit-Verlauf", padding=8)
        panes.add(absence_frame,weight=1); panes.add(correction_frame,weight=1); panes.add(audit_frame, weight=1)
        self.pending_absence_tree=ttk.Treeview(absence_frame,columns=("name","type","range"),show="headings",height=12)
        for c,l in (("name","Mitarbeiter"),("type","Art"),("range","Zeitraum")): self.pending_absence_tree.heading(c,text=l)
        self.pending_absence_tree.pack(fill="both",expand=True)
        row=ttk.Frame(absence_frame); row.pack(fill="x",pady=6)
        ttk.Button(row,text="Genehmigen",command=lambda:self.review_selected_absence("approved")).pack(side="left")
        ttk.Button(row,text="Ablehnen",command=lambda:self.review_selected_absence("rejected")).pack(side="left",padx=6)
        self.pending_correction_tree=ttk.Treeview(correction_frame,columns=("name","date","hours"),show="headings",height=12)
        for c,l in (("name","Mitarbeiter"),("date","Datum"),("hours","Vorschlag")): self.pending_correction_tree.heading(c,text=l)
        self.pending_correction_tree.pack(fill="both",expand=True)
        row=ttk.Frame(correction_frame); row.pack(fill="x",pady=6)
        ttk.Button(row,text="Genehmigen",command=lambda:self.review_selected_correction("approved")).pack(side="left")
        ttk.Button(row,text="Ablehnen",command=lambda:self.review_selected_correction("rejected")).pack(side="left",padx=6)
        audit_controls = ttk.Frame(audit_frame)
        audit_controls.pack(fill="x", pady=(0, 6))
        actions = self.service.list_audit_actions(self.user["id"])
        self.audit_action_by_label = {audit_action_label(action): action for action in actions}
        self.audit_action_filter = ttk.Combobox(
            audit_controls, state="readonly", width=24,
            values=("Alle Aktionen", *self.audit_action_by_label),
        )
        self.audit_action_filter.set("Alle Aktionen")
        self.audit_action_filter.pack(side="left")
        self.audit_search = ttk.Entry(audit_controls, width=24)
        self.audit_search.pack(side="left", padx=6)
        ttk.Button(audit_controls, text="Filtern", command=self.refresh_audit_entries).pack(side="left")
        ttk.Button(audit_controls, text="Zurücksetzen", command=self.reset_audit_filters).pack(side="left", padx=6)
        ttk.Button(audit_controls, text="CSV exportieren", command=self.export_audit_csv).pack(side="left")
        self.audit_tree = ttk.Treeview(
            audit_frame,
            columns=("time", "actor", "action", "details"),
            show="headings",
            height=12,
        )
        for column, label in (
            ("time", "Zeitpunkt"),
            ("actor", "Akteur"),
            ("action", "Aktion"),
            ("details", "Details"),
        ):
            self.audit_tree.heading(column, text=label)
        self.audit_tree.pack(fill="both", expand=True)
        self.refresh_admin()

    def backup_database(self):
        destination = filedialog.asksaveasfilename(
            title="Datenbanksicherung speichern",
            defaultextension=".db",
            initialfile=f"timesheet-backup-{datetime.now():%Y%m%d-%H%M%S}.db",
            filetypes=(("SQLite-Datenbank", "*.db"), ("Alle Dateien", "*.*")),
        )
        if not destination:
            return
        try:
            target = self.service.backup_database(destination, self.user["id"])
            self.refresh_admin()
            messagebox.showinfo("Datenbanksicherung", f"Sicherung erfolgreich erstellt:\n{target}")
        except Exception as exc:
            messagebox.showerror("Sicherung nicht möglich", str(exc))

    def show_automatic_backups(self):
        policy = BackupPolicy.from_settings(
            self.settings.load(), app_data_dir() / "backups"
        )
        try:
            backups = self.service.automatic_backup_inventory(
                policy.directory, self.user["id"]
            )
        except (OSError, ValueError, PermissionError) as exc:
            messagebox.showerror("Automatische Sicherungen", str(exc))
            return
        window = tk.Toplevel(self)
        window.title("Automatische Sicherungen")
        window.geometry("780x420")
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=str(policy.directory), style="Muted.TLabel").pack(
            anchor="w", pady=(0, 10)
        )
        tree = ttk.Treeview(
            frame, columns=("date", "name", "size", "integrity"), show="headings"
        )
        for column, label in (
            ("date", "Datum"), ("name", "Dateiname"),
            ("size", "Größe"), ("integrity", "Integrität"),
        ):
            tree.heading(column, text=label)
        tree.pack(fill="both", expand=True)
        for backup in backups:
            tree.insert("", "end", values=(
                backup["backup_date"].strftime("%d.%m.%Y"),
                backup["name"],
                f"{backup['size_bytes'] / 1024:.1f} KiB",
                "OK" if backup["integrity"] == "ok" else "Nicht lesbar",
            ))

        def export_inventory():
            destination = filedialog.asksaveasfilename(
                parent=window,
                title="Backup-Inventar exportieren",
                defaultextension=".csv",
                initialfile=f"backup-inventar-{date.today():%Y%m%d}.csv",
                filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")),
            )
            if not destination:
                return
            try:
                Path(destination).write_text(
                    backup_inventory_csv(backups), encoding="utf-8-sig", newline=""
                )
                messagebox.showinfo(
                    "Backup-Inventar", "Das Backup-Inventar wurde gespeichert.", parent=window
                )
            except OSError as exc:
                messagebox.showerror("Export nicht möglich", str(exc), parent=window)

        ttk.Button(frame, text="Inventar als CSV exportieren", command=export_inventory).pack(
            anchor="e", pady=(10, 0)
        )

    def show_system_diagnostics(self):
        try:
            diagnostics = self.service.system_diagnostics(self.user["id"])
            messagebox.showinfo(
                "Systemdiagnose",
                system_diagnostics_text(diagnostics),
            )
        except Exception as exc:
            messagebox.showerror("Diagnose nicht möglich", str(exc))

    def refresh_failed_syncs(self):
        for item in self.failed_sync_tree.get_children():
            self.failed_sync_tree.delete(item)
        for job in self.service.failed_sync_jobs(self.user["id"]):
            retry = datetime.fromisoformat(job["next_attempt_at"]).strftime("%d.%m.%Y %H:%M")
            self.failed_sync_tree.insert("", "end", iid=f"{job['user_id']}:{job['work_date']}", values=(
                job["display_name"], job["work_date"], job["attempts"],
                retry, job["last_error"],
            ))

    def retry_selected_sync(self):
        selection = self.failed_sync_tree.selection()
        if not selection:
            messagebox.showinfo("Google Sheets", "Bitte zuerst einen fehlgeschlagenen Eintrag auswählen.")
            return
        user_id, day = selection[0].split(":", 1)
        try:
            self.service.retry_failed_sync_job(int(user_id), date.fromisoformat(day), self.user["id"])
            self.refresh_sync_status()
            self.retry_pending_syncs()
        except Exception as exc:
            messagebox.showerror("Wiederholung nicht möglich", str(exc))

    def refresh_admin(self):
        for item in self.user_tree.get_children(): self.user_tree.delete(item)
        for user in self.service.list_users():
            self.user_tree.insert(
                "",
                "end",
                iid=str(user["id"]),
                values=(
                    user["username"],
                    user["display_name"],
                    "Administrator" if user["role"] == "admin" else "Mitarbeiter",
                    format_minutes(user["daily_target_minutes"]),
                    f"{user['annual_vacation_days']} Tage",
                    "Aktiv" if user["active"] else "Deaktiviert",
                ),
            )
        for item in self.pending_absence_tree.get_children(): self.pending_absence_tree.delete(item)
        for row in self.service.list_absences(pending_only=True):
            self.pending_absence_tree.insert("","end",iid=str(row["id"]),values=(row["display_name"],ABSENCE_LABELS[row["absence_type"]],f"{row['start_date']} – {row['end_date']}"))
        for item in self.pending_correction_tree.get_children(): self.pending_correction_tree.delete(item)
        for row in self.service.list_corrections(pending_only=True):
            self.pending_correction_tree.insert("","end",iid=str(row["id"]),values=(row["display_name"],row["work_date"],f"{row['proposed_start']}–{row['proposed_end']}, {row['proposed_break_minutes']} Min."))
        self.refresh_audit_entries()

    def refresh_audit_entries(self):
        for item in self.audit_tree.get_children(): self.audit_tree.delete(item)
        selected = self.audit_action_filter.get()
        action = self.audit_action_by_label.get(selected, "")
        for entry in self.service.list_audit_entries(
            self.user["id"], action=action, search=self.audit_search.get()
        ):
            stamp = datetime.fromisoformat(entry["created_at"]).strftime("%d.%m.%Y %H:%M")
            self.audit_tree.insert(
                "",
                "end",
                values=(stamp, entry["actor_name"], audit_action_label(entry["action"]), entry["details"]),
            )

    def reset_audit_filters(self):
        self.audit_action_filter.set("Alle Aktionen")
        self.audit_search.delete(0, "end")
        self.refresh_audit_entries()

    def export_audit_csv(self):
        action = self.audit_action_by_label.get(self.audit_action_filter.get(), "")
        entries = [dict(entry) for entry in self.service.list_audit_entries(
            self.user["id"], action=action, search=self.audit_search.get()
        )]
        for entry in entries:
            entry["action_label"] = audit_action_label(entry["action"])
        destination = filedialog.asksaveasfilename(
            title="Audit-Verlauf exportieren", defaultextension=".csv",
            initialfile=f"audit-verlauf-{date.today():%Y%m%d}.csv",
            filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")),
        )
        if not destination:
            return
        try:
            Path(destination).write_text(audit_entries_csv(entries), encoding="utf-8-sig", newline="")
            messagebox.showinfo("Audit-Export", f"{len(entries)} Einträge wurden exportiert.")
        except OSError as exc:
            messagebox.showerror("Export nicht möglich", str(exc))

    def toggle_selected_user(self):
        selection = self.user_tree.selection()
        if not selection:
            messagebox.showinfo("Mitarbeiterkonto", "Bitte zuerst ein Konto auswählen.")
            return
        user_id = int(selection[0])
        user = next(row for row in self.service.list_users() if row["id"] == user_id)
        activate = not bool(user["active"])
        action = "aktivieren" if activate else "deaktivieren"
        if not messagebox.askyesno(
            "Mitarbeiterkonto",
            f"Konto von {user['display_name']} wirklich {action}?",
        ):
            return
        try:
            self.service.set_user_active(user_id, activate, self.user["id"])
            self.refresh_admin()
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def reset_selected_user_password(self):
        selection = self.user_tree.selection()
        if not selection:
            messagebox.showinfo("Passwort zurücksetzen", "Bitte zuerst ein Konto auswählen.")
            return
        user_id = int(selection[0])
        user = next(row for row in self.service.list_users() if row["id"] == user_id)
        password = simpledialog.askstring(
            "Passwort zurücksetzen", f"Neues Passwort für {user['display_name']}:",
            show="*", parent=self,
        )
        if password is None:
            return
        confirmation = simpledialog.askstring(
            "Passwort bestätigen", "Neues Passwort erneut eingeben:",
            show="*", parent=self,
        )
        if confirmation != password:
            messagebox.showerror("Nicht möglich", "Die Passwörter stimmen nicht überein.")
            return
        try:
            self.service.reset_user_password(user_id, password, self.user["id"])
            self.refresh_admin()
            messagebox.showinfo("Passwort zurückgesetzt", "Das neue Passwort ist sofort aktiv.")
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def toggle_selected_user_role(self):
        selection = self.user_tree.selection()
        if not selection:
            messagebox.showinfo("Rolle wechseln", "Bitte zuerst ein Konto auswählen.")
            return
        user_id = int(selection[0])
        user = next(row for row in self.service.list_users() if row["id"] == user_id)
        new_role = "admin" if user["role"] == "employee" else "employee"
        role_label = "Administrator" if new_role == "admin" else "Mitarbeiter"
        if not messagebox.askyesno(
            "Rolle wechseln",
            f"Rolle von {user['display_name']} wirklich auf {role_label} ändern?",
        ):
            return
        try:
            self.service.set_user_role(user_id, new_role, self.user["id"])
            self.refresh_admin()
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def change_selected_vacation_allowance(self):
        selection = self.user_tree.selection()
        if not selection:
            messagebox.showinfo("Urlaubsanspruch", "Bitte zuerst ein Konto auswählen.")
            return
        user_id = int(selection[0])
        user = next(row for row in self.service.list_users() if row["id"] == user_id)
        days = simpledialog.askinteger(
            "Urlaubsanspruch ändern",
            f"Jährlicher Urlaubsanspruch für {user['display_name']}:",
            initialvalue=user["annual_vacation_days"],
            minvalue=0,
            maxvalue=365,
            parent=self,
        )
        if days is None:
            return
        try:
            self.service.set_vacation_allowance(user_id, days, self.user["id"])
            self.refresh_admin()
            messagebox.showinfo("Urlaubsanspruch", "Der Urlaubsanspruch wurde gespeichert.")
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def change_selected_daily_target(self):
        selection = self.user_tree.selection()
        if not selection:
            messagebox.showinfo("Tägliche Sollzeit", "Bitte zuerst ein Konto auswählen.")
            return
        user_id = int(selection[0])
        user = next(row for row in self.service.list_users() if row["id"] == user_id)
        minutes = user["daily_target_minutes"]
        value = simpledialog.askstring(
            "Tägliche Sollzeit ändern",
            f"Tägliche Sollzeit für {user['display_name']} (HH:MM):",
            initialvalue=f"{minutes // 60:02d}:{minutes % 60:02d}",
            parent=self,
        )
        if value is None:
            return
        try:
            self.service.set_daily_target_minutes(
                user_id, parse_target_time(value), self.user["id"]
            )
            self.refresh_admin()
            messagebox.showinfo("Tägliche Sollzeit", "Die tägliche Sollzeit wurde gespeichert.")
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def review_selected_absence(self,status):
        selection=self.pending_absence_tree.selection()
        if not selection:
            messagebox.showinfo("Abwesenheit", "Bitte zuerst einen Antrag auswählen.")
            return
        try:
            self.service.review_absence(int(selection[0]), self.user["id"], status)
            self.refresh_admin()
        except Exception as exc:
            messagebox.showerror("Nicht möglich", str(exc))

    def review_selected_correction(self,status):
        selection=self.pending_correction_tree.selection()
        if not selection:
            messagebox.showinfo("Zeitkorrektur", "Bitte zuerst einen Antrag auswählen.")
            return
        try:
            employee_id, work_day = self.service.review_correction(int(selection[0]),self.user["id"],status)
            self.refresh_admin()
            if status == "approved":
                employee = next(row for row in self.service.list_users() if row["id"] == employee_id)
                self.sync_in_background(employee, work_day)
        except Exception as exc: messagebox.showerror("Nicht möglich",str(exc))

    def build_report_tab(self):
        tab=self.report_tab
        ttk.Label(tab,text="Monatsauswertung",style="Title.TLabel").pack(anchor="w")
        controls=ttk.Frame(tab); controls.pack(fill="x",pady=15)
        month=ttk.Spinbox(controls,from_=1,to=12,width=5); month.set(date.today().month); month.pack(side="left")
        year=ttk.Spinbox(controls,from_=2024,to=2100,width=7); year.set(date.today().year); year.pack(side="left",padx=8)
        closure_status = ttk.Label(controls, style="Muted.TLabel")
        self.report_tree=ttk.Treeview(
            tab,
            columns=("name","work","scheduled","statutory_holidays","target","month_balance","overtime","absence","vacation","holiday","reduction","sick","rest","warnings"),
            show="headings",
        )
        for c,l in (
            ("name","Mitarbeiter"),
            ("work","Arbeitszeit"),
            ("scheduled","Soll-Tage"),
            ("statutory_holidays","Ges. Feiertage"),
            ("target","Sollzeit"),
            ("month_balance","Monatssaldo"),
            ("overtime","Tagessalden"),
            ("absence","Abwesend"),
            ("vacation","Urlaub"),
            ("holiday","Feiertage"),
            ("reduction","ÜStd.-Abbau"),
            ("sick","Krankheit"),
            ("rest","Ruhezeitverstöße"),
            ("warnings","Tage mit Verstoß"),
        ):
            self.report_tree.heading(c,text=l)
        self.report_tree.pack(fill="both",expand=True)
        def refresh():
            try:
                rows = self.service.report(year.get(), month.get())
                closure = self.service.period_closure(year.get(), month.get())
            except (TypeError, ValueError) as exc:
                messagebox.showerror("Auswertung nicht möglich", str(exc))
                return
            if closure:
                closed_at = datetime.fromisoformat(closure["closed_at"]).strftime("%d.%m.%Y %H:%M")
                closure_status.configure(
                    text=f"Abgeschlossen von {closure['closed_by_name']} am {closed_at}",
                    style="Warning.TLabel",
                )
                closure_button.configure(text="Monat wieder öffnen")
            else:
                closure_status.configure(text="Monat ist offen", style="Muted.TLabel")
                closure_button.configure(text="Monat abschließen")
            for item in self.report_tree.get_children(): self.report_tree.delete(item)
            for row in rows:
                self.report_tree.insert(
                    "",
                    "end",
                    values=(
                        row["display_name"],
                        format_minutes(row["work_minutes"]),
                        row["scheduled_days"],
                        row["statutory_holiday_days"],
                        format_minutes(row["target_minutes"]),
                        format_minutes(row["monthly_balance_minutes"]),
                        format_minutes(row["overtime_minutes"]),
                        row["absence_days"],
                        row["vacation_days"],
                        row["holiday_days"],
                        row["overtime_reduction_days"],
                        row["sick_leave_days"],
                        row["rest_violation_days"],
                        row["warning_days"],
                    ),
                )
            return rows

        def toggle_period_closure():
            try:
                closure = self.service.period_closure(year.get(), month.get())
                period = f"{int(year.get()):04d}-{int(month.get()):02d}"
            except (TypeError, ValueError) as exc:
                messagebox.showerror("Monatsabschluss", str(exc))
                return
            action = "wieder öffnen" if closure else "abschließen"
            explanation = (
                "Danach sind wieder Zeitbuchungen und Genehmigungen möglich."
                if closure
                else "Danach sind keine Zeitbuchungen, genehmigten Abwesenheiten oder Zeitkorrekturen für diesen Monat möglich."
            )
            if not messagebox.askyesno(
                "Monatsabschluss",
                f"Zeitraum {period} wirklich {action}?\n\n{explanation}",
            ):
                return
            try:
                self.service.set_period_closed(
                    year.get(), month.get(), not bool(closure), self.user["id"]
                )
                refresh()
                self.refresh_audit_entries()
            except Exception as exc:
                messagebox.showerror("Monatsabschluss nicht möglich", str(exc))

        def export_csv():
            rows = refresh()
            if rows is None:
                return
            report_year, report_month = int(year.get()), int(month.get())
            path = filedialog.asksaveasfilename(
                title="Monatsauswertung exportieren",
                defaultextension=".csv",
                initialfile=f"zeiterfassung-{report_year:04d}-{report_month:02d}.csv",
                filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")),
            )
            if not path:
                return
            try:
                content = monthly_report_csv(rows, report_year, report_month)
                Path(path).write_text(content, encoding="utf-8-sig", newline="")
                messagebox.showinfo("CSV-Export", "Die Monatsauswertung wurde gespeichert.")
            except (OSError, TypeError, ValueError) as exc:
                messagebox.showerror("Export nicht möglich", str(exc))

        def show_annual():
            try:
                report_year = int(year.get())
                rows = self.service.annual_report(report_year)
            except (TypeError, ValueError) as exc:
                messagebox.showerror("Jahresübersicht nicht möglich", str(exc))
                return
            window = tk.Toplevel(self)
            window.title(f"Jahresübersicht {report_year}")
            window.geometry("1400x420")
            frame = ttk.Frame(window, padding=16)
            frame.pack(fill="both", expand=True)
            ttk.Label(
                frame, text=f"Jahresübersicht {report_year}", style="Title.TLabel"
            ).pack(anchor="w", pady=(0, 12))
            tree = ttk.Treeview(
                frame,
                columns=("name", "work", "scheduled", "holidays", "target", "balance",
                         "absence", "allowance", "vacation", "remaining", "holiday",
                         "reduction", "sick", "rest", "warnings"),
                show="headings",
            )
            for column, label in (
                ("name", "Mitarbeiter"), ("work", "Arbeitszeit"),
                ("scheduled", "Soll-Tage"), ("holidays", "Ges. Feiertage"),
                ("target", "Sollzeit"), ("balance", "Jahressaldo"),
                ("absence", "Abwesend"), ("allowance", "Urlaubsanspruch"),
                ("vacation", "Urlaub genommen"), ("remaining", "Resturlaub"),
                ("holiday", "Feiertage"), ("reduction", "ÜStd.-Abbau"),
                ("sick", "Krankheit"),
                ("rest", "Ruhezeitverstöße"), ("warnings", "Tage mit Verstoß"),
            ):
                tree.heading(column, text=label)
            tree.pack(fill="both", expand=True)
            for row in rows:
                tree.insert("", "end", values=(
                    row["display_name"], format_minutes(row["work_minutes"]),
                    row["scheduled_days"], row["statutory_holiday_days"],
                    format_minutes(row["target_minutes"]),
                    format_minutes(row["monthly_balance_minutes"]), row["absence_days"],
                    row["vacation_allowance_days"], row["vacation_days"],
                    row["vacation_remaining_days"], row["holiday_days"],
                    row["overtime_reduction_days"], row["sick_leave_days"],
                    row["rest_violation_days"],
                    row["warning_days"],
                ))

            def export_annual_csv():
                path = filedialog.asksaveasfilename(
                    parent=window,
                    title="Jahresübersicht exportieren",
                    defaultextension=".csv",
                    initialfile=f"zeiterfassung-jahr-{report_year}.csv",
                    filetypes=(("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")),
                )
                if not path:
                    return
                try:
                    content = annual_report_csv(rows, report_year)
                    Path(path).write_text(content, encoding="utf-8-sig", newline="")
                    messagebox.showinfo(
                        "CSV-Export", "Die Jahresübersicht wurde gespeichert.", parent=window
                    )
                except (OSError, TypeError, ValueError) as exc:
                    messagebox.showerror("Export nicht möglich", str(exc), parent=window)

            ttk.Button(
                frame, text="Jahresübersicht als CSV exportieren", command=export_annual_csv
            ).pack(anchor="e", pady=(12, 0))

        ttk.Button(controls,text="Anzeigen",command=refresh).pack(side="left")
        ttk.Button(controls,text="CSV exportieren",command=export_csv).pack(side="left",padx=8)
        ttk.Button(controls,text="Jahresübersicht",command=show_annual).pack(side="left")
        closure_button = ttk.Button(controls, command=toggle_period_closure)
        closure_button.pack(side="left", padx=8)
        closure_status.pack(side="left", padx=(8, 0))
        refresh()


def main():
    TimeSheetApp().mainloop()


if __name__ == "__main__":
    main()
