"""Tests for the core tracker logic (streaks, completion, reports, mutations)."""

import json
import os
import tempfile
import pytest
from datetime import date, timedelta

from habitrack.tracker import (
    slugify,
    active_tasks,
    ensure_today,
    mark_done,
    mark_undone,
    reset_today,
    add_task,
    remove_task,
    get_today_status,
    get_pending_tasks,
    streak,
    completion_pct,
    prior_window_pct,
    compute_report,
)
from habitrack.defaults import seed_defaults


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def empty_data():
    """A completely empty state dict."""
    return {"tasks": {}, "days": {}}


@pytest.fixture
def seeded_data():
    """Data with the three default tasks but no days logged."""
    data = {"tasks": {}, "days": {}}
    data = seed_defaults(data)
    return data


@pytest.fixture
def data_with_history():
    """Data with default tasks and 7 days of history where vitd is done every day."""
    data = {"tasks": {}, "days": {}}
    data = seed_defaults(data)
    today = date.today()
    for i in range(7):
        d = (today - timedelta(days=i)).isoformat()
        data["days"][d] = {
            "vitd": {"done": True, "at": "09:00"},
            "zinc": {"done": True, "at": "09:00"},
            "vocal": {"done": i % 2 == 0, "at": "10:00"},
        }
    return data


# ---------------------------------------------------------------------------
# slugify
# ---------------------------------------------------------------------------


class TestSlugify:
    def test_basic(self):
        assert slugify("Vitamin D") == "vitamind"

    def test_with_symbols(self):
        assert slugify("Read 30 min!") == "read30min"

    def test_unicode(self):
        # Unicode letters are alphanumeric in Python 3
        assert slugify("Café") == "café"

    def test_empty_fallback(self):
        s = slugify("!!!")
        assert s.startswith("task")


# ---------------------------------------------------------------------------
# Mutation
# ---------------------------------------------------------------------------


class TestMarkDone:
    def test_mark_single(self, seeded_data):
        data = mark_done(seeded_data, ["vitd"])
        today = date.today().isoformat()
        assert data["days"][today]["vitd"]["done"] is True

    def test_mark_all(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        today = date.today().isoformat()
        for slug in ("vitd", "zinc", "vocal"):
            assert data["days"][today][slug]["done"] is True

    def test_mark_unknown_slug_is_noop(self, seeded_data):
        data = mark_done(seeded_data, ["nonexistent"])
        # Should not raise, just skip
        today = date.today().isoformat()
        assert "nonexistent" not in data["days"].get(today, {})


class TestMarkUndone:
    def test_undone(self, seeded_data):
        data = mark_done(seeded_data, ["vitd"])
        data = mark_undone(data, ["vitd"])
        today = date.today().isoformat()
        assert data["days"][today]["vitd"]["done"] is False

    def test_undone_then_status(self, seeded_data):
        data = mark_done(seeded_data, ["vitd", "zinc"])
        items, pending, done = get_today_status(data)
        assert len(pending) == 1  # vocal not done
        assert len(done) == 2

        data = mark_undone(data, ["vitd"])
        items, pending, done = get_today_status(data)
        assert len(pending) == 2
        assert len(done) == 1


class TestResetToday:
    def test_reset_clears_day(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        data = reset_today(data)
        today = date.today().isoformat()
        assert data["days"][today] == {}

    def test_reset_does_not_affect_other_days(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        data["days"][yesterday] = {"vitd": {"done": True, "at": "09:00"}}
        data = reset_today(data)
        assert data["days"][yesterday]["vitd"]["done"] is True


class TestAddTask:
    def test_add_new(self, empty_data):
        data, slug = add_task(empty_data, "Exercise", slug="exercise", icon="🏋️")
        assert slug == "exercise"
        assert data["tasks"]["exercise"]["name"] == "Exercise"
        assert data["tasks"]["exercise"]["icon"] == "🏋️"

    def test_add_duplicate_raises(self, seeded_data):
        with pytest.raises(ValueError, match="already exists"):
            add_task(seeded_data, "Vitamin D", slug="vitd")

    def test_add_auto_slug(self, empty_data):
        data, slug = add_task(empty_data, "Read 30 min")
        assert slug == "read30min"


class TestRemoveTask:
    def test_remove_archives(self, seeded_data):
        data = remove_task(seeded_data, "vitd")
        assert data["tasks"]["vitd"]["active"] is False

    def test_remove_inactive_excluded(self, seeded_data):
        data = remove_task(seeded_data, "vitd")
        tasks = active_tasks(data)
        slugs = [s for s, _ in tasks]
        assert "vitd" not in slugs
        assert "zinc" in slugs

    def test_remove_unknown_raises(self, seeded_data):
        with pytest.raises(KeyError, match="Unknown"):
            remove_task(seeded_data, "nobody")


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


class TestGetTodayStatus:
    def test_empty(self, empty_data):
        items, pending, done = get_today_status(empty_data)
        assert items == []
        assert pending == []
        assert done == []

    def test_all_done(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        items, pending, done = get_today_status(data)
        assert len(pending) == 0
        assert len(done) == 3

    def test_some_done(self, seeded_data):
        data = mark_done(seeded_data, ["vitd"])
        items, pending, done = get_today_status(data)
        assert len(pending) == 2
        assert len(done) == 1


class TestGetPendingTasks:
    def test_empty_on_all_done(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        assert get_pending_tasks(data) == []

    def test_pending_count(self, seeded_data):
        data = mark_done(seeded_data, ["vitd"])
        pending = get_pending_tasks(data)
        slugs = [s for s, _ in pending]
        assert "zinc" in slugs
        assert "vocal" in slugs
        assert "vitd" not in slugs


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


class TestStreak:
    def test_no_history(self, seeded_data):
        assert streak(seeded_data, "vitd") == 0

    def test_streak_3(self, data_with_history):
        # vitd is done every day for last 7 -> streak should be 7 (or however many consecutive from today)
        assert streak(data_with_history, "vitd") == 7  # 7 consecutive ending today

    def test_streak_broken(self, data_with_history):
        # vocal is done every other day, so streak is 1 (done today if today is even offset)
        s = streak(data_with_history, "vocal")
        assert s in (0, 1, 2)  # depends on parity of today's offset


class TestCompletionPct:
    def test_no_data(self, seeded_data):
        pct, done, total = completion_pct(seeded_data, "vitd", 7)
        assert pct == 0.0
        assert done == 0

    def test_perfect(self, data_with_history):
        pct, done, total = completion_pct(data_with_history, "vitd", 7)
        assert pct == 100.0
        assert done == 7

    def test_partial(self, data_with_history):
        pct, done, total = completion_pct(data_with_history, "vocal", 7)
        # vocal is done every other day, so ~3-4 out of 7
        assert 3 <= done <= 4
        assert total == 7


class TestPriorWindow:
    def test_prior_window_no_data(self, seeded_data):
        pct, done, total = prior_window_pct(seeded_data, "vitd", 7)
        assert pct == 0.0
        assert done == 0

    def test_prior_window_matches(self, data_with_history):
        # Prior window (days 7-13 before today) has no data, so 0 done
        pct, done, total = prior_window_pct(data_with_history, "vitd", 7)
        assert done == 0  # no data in prior window


class TestComputeReport:
    def test_empty(self, empty_data):
        report = compute_report(empty_data, 7)
        assert report["tasks"] == []
        assert report["total_tasks"] == 0

    def test_with_data(self, data_with_history):
        report = compute_report(data_with_history, 7)
        assert report["total_tasks"] == 3
        assert len(report["tasks"]) == 3

        # vitd should be 100%
        vitd = [t for t in report["tasks"] if t["slug"] == "vitd"][0]
        assert vitd["pct"] == 100.0
        assert vitd["streak"] == 7

    def test_report_sorting(self, data_with_history):
        report = compute_report(data_with_history, 7)
        # Should be sorted by pct desc, then streak desc
        pcts = [t["pct"] for t in report["tasks"]]
        assert pcts == sorted(pcts, reverse=True)

    def test_bar_visual(self, data_with_history):
        report = compute_report(data_with_history, 7)
        vitd = [t for t in report["tasks"] if t["slug"] == "vitd"][0]
        assert "█" in vitd["bar"]
        # 100% completion fills all 10 blocks
        assert len(vitd["bar"]) == 10


# ---------------------------------------------------------------------------
# Export / Import round-trip (via JSON serialization)
# ---------------------------------------------------------------------------


class TestExportImport:
    def test_round_trip(self, seeded_data):
        data = mark_done(seeded_data, ["vitd", "zinc"])
        # Serialize to JSON and back
        serialized = json.dumps(data, indent=2, default=str)
        loaded = json.loads(serialized)
        assert loaded["tasks"] == data["tasks"]
        today = date.today().isoformat()
        assert today in loaded["days"]
        assert loaded["days"][today]["vitd"]["done"] is True

    def test_export_days_structure(self, data_with_history):
        serialized = json.dumps(data_with_history, indent=2, default=str)
        loaded = json.loads(serialized)
        assert len(loaded["days"]) == 7


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_empty_data_status(self, empty_data):
        items, pending, done = get_today_status(empty_data)
        assert items == []

    def test_unknown_slug_mark_done(self, seeded_data):
        # Should not raise
        data = mark_done(seeded_data, ["nonexistent"])
        assert "nonexistent" not in data["days"].get(date.today().isoformat(), {})

    def test_remove_active_exclusion(self, seeded_data):
        data = remove_task(seeded_data, "vitd")
        tasks = active_tasks(data)
        assert len(tasks) == 2

    def test_report_no_tasks(self, empty_data):
        report = compute_report(empty_data, 7)
        assert report["total_tasks"] == 0
        assert report["tasks"] == []

    def test_streak_zero_if_not_done_today(self, seeded_data):
        """No completions at all -> streak 0."""
        assert streak(seeded_data, "vitd") == 0

    def test_slugify_non_alnum(self):
        # Only non-alnum chars -> falls back to timestamp-generated slug
        s = slugify("   ")
        assert s.startswith("task")

    def test_reset_twice(self, seeded_data):
        data = mark_done(seeded_data, ["all"])
        data = reset_today(data)
        data = reset_today(data)  # second reset should be fine
        today = date.today().isoformat()
        assert data["days"][today] == {}
