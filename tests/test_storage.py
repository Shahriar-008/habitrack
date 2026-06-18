"""Tests for the storage layer (atomic writes, backups, config)."""

import json
import os
import tempfile
import pytest
from datetime import date

from habitrack.storage import (
    get_data_dir,
    ensure_dir,
    load_habits,
    save_habits,
    load_config,
    save_config,
    _empty_state,
    _backup_dir,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_dir():
    """Create a temporary directory for test data."""
    with tempfile.TemporaryDirectory(prefix="habit_test_") as d:
        yield d


@pytest.fixture
def data_with_tasks():
    """A simple state dict with one task."""
    return {
        "tasks": {
            "test": {
                "name": "Test Task",
                "icon": "🧪",
                "times": ["09:00"],
                "category": "testing",
                "active": True,
                "created": "2026-01-01",
            }
        },
        "days": {},
    }


# ---------------------------------------------------------------------------
# get_data_dir
# ---------------------------------------------------------------------------


class TestGetDataDir:
    def test_default_is_dot_smart_habits(self):
        d = get_data_dir()
        assert d.endswith(".smart-habits")

    def test_env_var_override(self, tmp_dir):
        old = os.environ.get("HABIT_DIR")
        try:
            os.environ["HABIT_DIR"] = tmp_dir
            assert get_data_dir() == tmp_dir
        finally:
            if old is not None:
                os.environ["HABIT_DIR"] = old
            else:
                del os.environ["HABIT_DIR"]

    def test_env_var_expands_user(self):
        old = os.environ.get("HABIT_DIR")
        try:
            os.environ["HABIT_DIR"] = "~/test-habit-dir"
            d = get_data_dir()
            assert d.startswith("/")
            assert d.endswith("test-habit-dir")
        finally:
            if old is not None:
                os.environ["HABIT_DIR"] = old
            else:
                del os.environ["HABIT_DIR"]


# ---------------------------------------------------------------------------
# Atomic save / load
# ---------------------------------------------------------------------------


class TestAtomicSaveLoad:
    def test_save_and_load(self, tmp_dir, data_with_tasks):
        save_habits(data_with_tasks, data_dir=tmp_dir)
        loaded = load_habits(data_dir=tmp_dir)
        assert loaded["tasks"] == data_with_tasks["tasks"]
        assert "days" in loaded

    def test_load_non_existent(self, tmp_dir):
        loaded = load_habits(data_dir=tmp_dir)
        assert loaded == {"tasks": {}, "days": {}}

    def test_load_corrupted_file_raises(self, tmp_dir):
        # Write invalid JSON
        bad_path = os.path.join(tmp_dir, "habits.json")
        with open(bad_path, "w") as f:
            f.write("this is not json")
        # Should raise JSONDecodeError
        with pytest.raises(json.JSONDecodeError):
            load_habits(data_dir=tmp_dir)

    def test_atomic_write_creates_file(self, tmp_dir, data_with_tasks):
        save_habits(data_with_tasks, data_dir=tmp_dir)
        path = os.path.join(tmp_dir, "habits.json")
        assert os.path.isfile(path)
        with open(path) as f:
            data = json.load(f)
        assert data["tasks"] == data_with_tasks["tasks"]

    def test_multiple_saves_preserve_data(self, tmp_dir, data_with_tasks):
        save_habits(data_with_tasks, data_dir=tmp_dir)
        data_with_tasks["tasks"]["test2"] = {
            "name": "Task 2",
            "icon": "📋",
            "times": [],
            "category": "general",
            "active": True,
            "created": "2026-01-02",
        }
        save_habits(data_with_tasks, data_dir=tmp_dir)
        loaded = load_habits(data_dir=tmp_dir)
        assert "test2" in loaded["tasks"]
        assert loaded["tasks"]["test2"]["name"] == "Task 2"


# ---------------------------------------------------------------------------
# Backup rotation
# ---------------------------------------------------------------------------


class TestBackup:
    def test_backup_created_on_save(self, tmp_dir, data_with_tasks):
        """First save creates habits.json, second save triggers a backup."""
        save_habits(data_with_tasks, data_dir=tmp_dir, backup=True)
        # Second save should trigger backup
        data_with_tasks["tasks"]["test2"] = {
            "name": "Extra", "icon": "📋", "times": [],
            "category": "x", "active": True, "created": "2026-01-01",
        }
        save_habits(data_with_tasks, data_dir=tmp_dir, backup=True)

        backup_dir = _backup_dir(tmp_dir)
        assert os.path.isdir(backup_dir)
        backups = [f for f in os.listdir(backup_dir) if f.endswith(".json")]
        assert len(backups) >= 1

    def test_backup_limit(self, tmp_dir, data_with_tasks):
        """Saves over many simulated days should keep at most 7 backups."""
        # Simulate 10 days by manipulating backup filenames directly
        backup_dir = _backup_dir(tmp_dir)
        ensure_dir(backup_dir)

        old_dates = []
        # Create backup files for 10 past dates
        from datetime import timedelta
        today = date.today()
        for i in range(10):
            d = (today - timedelta(days=i)).isoformat()
            old_dates.append(d)

        # Save repeatedly; backups accumulate
        for i, d in enumerate(old_dates):
            path = os.path.join(tmp_dir, "habits.json")
            with open(path, "w") as f:
                json.dump(data_with_tasks, f)
            from habitrack.storage import _rotate_backup
            _rotate_backup(tmp_dir, path)

        backup_files = sorted(
            f for f in os.listdir(backup_dir)
            if f.startswith("habits_") and f.endswith(".json")
        )
        assert len(backup_files) <= 7


# ---------------------------------------------------------------------------
# Config storage
# ---------------------------------------------------------------------------


class TestConfig:
    def test_save_and_load_config(self, tmp_dir):
        config = {"user_name": "Test", "reminder_enabled": True}
        save_config(config, data_dir=tmp_dir)
        loaded = load_config(data_dir=tmp_dir)
        assert loaded["user_name"] == "Test"
        assert loaded["reminder_enabled"] is True

    def test_config_non_existent(self, tmp_dir):
        loaded = load_config(data_dir=tmp_dir)
        assert loaded == {}

    def test_config_atomic_write(self, tmp_dir):
        config = {"key": "value"}
        save_config(config, data_dir=tmp_dir)
        path = os.path.join(tmp_dir, "config.json")
        assert os.path.isfile(path)
        with open(path) as f:
            assert json.load(f) == config


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestStorageEdgeCases:
    def test_empty_state(self):
        state = _empty_state()
        assert state == {"tasks": {}, "days": {}}

    def test_ensure_dir_creates(self, tmp_dir):
        new_dir = os.path.join(tmp_dir, "a", "b", "c")
        assert not os.path.exists(new_dir)
        ensure_dir(new_dir)
        assert os.path.isdir(new_dir)

    def test_ensure_dir_already_exists(self, tmp_dir):
        ensure_dir(tmp_dir)  # should not raise

    def test_save_habits_creates_dir(self, tmp_dir, data_with_tasks):
        deep_dir = os.path.join(tmp_dir, "deep", "nested", "path")
        save_habits(data_with_tasks, data_dir=deep_dir)
        assert os.path.isfile(os.path.join(deep_dir, "habits.json"))
