from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BackupPolicy:
    enabled: bool
    directory: Path
    retention_count: int

    @classmethod
    def from_settings(cls, settings: dict, default_directory: Path):
        enabled = settings.get("automatic_backup_enabled", True)
        if not isinstance(enabled, bool):
            enabled = True
        raw_directory = settings.get("automatic_backup_directory", "")
        directory = default_directory
        if isinstance(raw_directory, str) and raw_directory.strip():
            directory = Path(raw_directory.strip())
        raw_retention = settings.get("automatic_backup_retention", 14)
        try:
            retention = int(raw_retention) if type(raw_retention) in (str, int) else 14
        except ValueError:
            retention = 14
        if not 1 <= retention <= 3650:
            retention = 14
        return cls(enabled, directory, retention)


def run_backup_policy(database, policy: BackupPolicy):
    if not policy.enabled:
        return {"enabled": False, "created": False, "target": None, "removed": ()}
    target, created = database.daily_backup(policy.directory)
    removed = tuple(database.prune_daily_backups(policy.directory, policy.retention_count))
    return {"enabled": True, "created": created, "target": target, "removed": removed}
