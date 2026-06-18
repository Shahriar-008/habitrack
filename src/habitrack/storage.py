"""JSON storage with atomic writes, auto-backup, and environment-based config dir.

Data lives in ``~/.smart-habits/`` by default, overridable via the ``HABIT_DIR``
environment variable.

Files:
    habits.json   — All tasks + daily completion log
    config.json   — User preferences (reminder settings, name)
    backups/      — Rotating daily backups (last 7 kept)
"""

import json
import os
import shutil
import tempfile
from datetime import date
from typing import Any, Dict, Optional


def get_data_dir() -> str:
    """Return the data directory, resolving the ``HABIT_DIR`` env var if set.

    Returns:
        Absolute path to the data directory.
    """
    env = os.environ.get("HABIT_DIR")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    return os.path.join(os.path.expanduser("~"), ".smart-habits")


def ensure_dir(path: str) -> None:
    """Create directory *path* (and parents) if it doesn't exist."""
    os.makedirs(path, exist_ok=True)


def _habits_path(data_dir: str) -> str:
    return os.path.join(data_dir, "habits.json")


def _config_path(data_dir: str) -> str:
    return os.path.join(data_dir, "config.json")


def _backup_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "backups")


def _empty_state() -> Dict[str, Any]:
    """Return a fresh empty state dictionary."""
    return {"tasks": {}, "days": {}}


def load_habits(data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load habits data from ``habits.json``.

    If the file does not exist an empty state is returned (no auto-seeding —
    that is the caller's responsibility).

    Args:
        data_dir: Override the data directory.  If None, *get_data_dir()* is used.

    Returns:
        A dict with ``tasks`` and ``days`` keys.
    """
    dir_path = data_dir or get_data_dir()
    path = _habits_path(dir_path)
    if not os.path.isfile(path):
        return _empty_state()
    with open(path, "r") as f:
        data = json.load(f)
    if "tasks" not in data:
        data["tasks"] = {}
    if "days" not in data:
        data["days"] = {}
    return data


def save_habits(
    data: Dict[str, Any],
    data_dir: Optional[str] = None,
    *,
    backup: bool = True,
) -> None:
    """Atomically save habits data to ``habits.json``.

    Uses a tempfile + rename pattern to prevent data loss.  Optionally
    creates a rotating daily backup in ``backups/`` (last 7 copies kept).

    Args:
        data: The state dict to persist.
        data_dir: Override the data directory.
        backup: Whether to create a daily backup of the previous file.
    """
    dir_path = data_dir or get_data_dir()
    ensure_dir(dir_path)
    path = _habits_path(dir_path)

    # Daily auto-backup
    if backup and os.path.isfile(path):
        _rotate_backup(dir_path, path)

    # Atomic write
    fd, tmp = tempfile.mkstemp(dir=dir_path, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, default=str, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        # Clean up the temp file on error
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _rotate_backup(dir_path: str, habits_path: str) -> None:
    """Copy *habits_path* into the backups directory, keeping at most 7 copies.

    Only one backup per calendar day is created.
    """
    backup_dir = _backup_dir(dir_path)
    ensure_dir(backup_dir)

    today = date.today().isoformat()
    backup_name = f"habits_{today}.json"
    backup_path = os.path.join(backup_dir, backup_name)

    # Skip if we already backed up today
    if os.path.isfile(backup_path):
        return

    shutil.copy2(habits_path, backup_path)

    # Prune old backups: keep only the 7 most recent
    backups = sorted(
        (f for f in os.listdir(backup_dir) if f.startswith("habits_") and f.endswith(".json")),
        reverse=True,
    )
    for old in backups[7:]:
        try:
            os.remove(os.path.join(backup_dir, old))
        except OSError:
            pass


# --- config.json helpers ---


def load_config(data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load user preferences from ``config.json``.

    Args:
        data_dir: Override the data directory.

    Returns:
        A dict of configuration values.  Returns an empty dict if the file
        doesn't exist.
    """
    dir_path = data_dir or get_data_dir()
    path = _config_path(dir_path)
    if not os.path.isfile(path):
        return {}
    with open(path, "r") as f:
        return json.load(f)


def save_config(config: Dict[str, Any], data_dir: Optional[str] = None) -> None:
    """Save user preferences to ``config.json`` (atomic write).

    Args:
        config: The config dict to persist.
        data_dir: Override the data directory.
    """
    dir_path = data_dir or get_data_dir()
    ensure_dir(dir_path)
    path = _config_path(dir_path)

    fd, tmp = tempfile.mkstemp(dir=dir_path, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(config, f, indent=2, default=str, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
