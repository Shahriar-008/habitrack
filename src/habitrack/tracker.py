"""Core habit-tracking logic.

Provides functions for marking tasks done/undone, querying status, calculating
streaks and completion percentages, and generating trend reports.

All functions operate on a **state dict** with the following schema::

    {
        "tasks": {
            "<slug>": {
                "name": str,
                "icon": str,
                "times": [str, ...],       # HH:MM format
                "category": str,
                "active": bool,
                "created": str,             # ISO date
            },
            ...
        },
        "days": {
            "YYYY-MM-DD": {
                "<slug>": {"done": bool, "at": str},
                ...
            },
            ...
        }
    }
"""

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def slugify(name: str) -> str:
    """Convert a human-readable *name* into a URL-safe slug.

    Examples:
        >>> slugify("Vitamin D")
        'vitamind'
        >>> slugify("Read 30 min!")
        'read30min'
    """
    s = "".join(c.lower() if c.isalnum() else "" for c in name).strip()
    return s or f"task{int(datetime.now().timestamp())}"


def active_tasks(data: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """Return (slug, task) pairs for all active (non-archived) tasks.

    Args:
        data: The state dictionary.

    Returns:
        List of (slug, task_dict) tuples.
    """
    return [
        (slug, t)
        for slug, t in data.get("tasks", {}).items()
        if t.get("active", True)
    ]


def ensure_today(data: Dict[str, Any]) -> Dict[str, Any]:
    """Get or create today's entry in the ``days`` map.

    Args:
        data: The state dictionary.

    Returns:
        The day dict for today (mutates *data* in place).
    """
    today_str = date.today().isoformat()
    if today_str not in data["days"]:
        data["days"][today_str] = {}
    return data["days"][today_str]


def today_str() -> str:
    """Return today's date as an ISO string."""
    return date.today().isoformat()


# ---------------------------------------------------------------------------
# Mutators
# ---------------------------------------------------------------------------


def mark_done(
    data: Dict[str, Any],
    slugs: List[str],
) -> Dict[str, Any]:
    """Mark tasks as done for today.

    Special slug ``"all"`` marks every active task.

    Args:
        data: The state dictionary (mutated in place).
        slugs: List of task slugs to mark done.

    Returns:
        The updated state dict.
    """
    day = ensure_today(data)
    now = datetime.now().strftime("%H:%M")

    expanded: List[str] = []
    for slug in slugs:
        if slug == "all":
            expanded.extend(s for s, _ in active_tasks(data))
        else:
            expanded.append(slug)

    for slug in expanded:
        if slug not in data.get("tasks", {}):
            continue
        day[slug] = {"done": True, "at": now}
    return data


def mark_undone(
    data: Dict[str, Any],
    slugs: List[str],
) -> Dict[str, Any]:
    """Revert tasks to pending for today.

    Args:
        data: The state dictionary (mutated in place).
        slugs: List of task slugs to revert.

    Returns:
        The updated state dict.
    """
    day = ensure_today(data)
    for slug in slugs:
        day[slug] = {"done": False, "at": ""}
    return data


def reset_today(data: Dict[str, Any]) -> Dict[str, Any]:
    """Clear all completions for today.

    Args:
        data: The state dictionary (mutated in place).

    Returns:
        The updated state dict.
    """
    data["days"][today_str()] = {}
    return data


def add_task(
    data: Dict[str, Any],
    name: str,
    slug: Optional[str] = None,
    icon: str = "✅",
    times: Optional[List[str]] = None,
    category: str = "general",
) -> Tuple[Dict[str, Any], str]:
    """Add a new habit task.

    Args:
        data: The state dictionary (mutated in place).
        name: Human-readable task name.
        slug: Machine identifier.  Auto-generated from *name* if None.
        icon: Emoji or text icon.
        times: List of reminder times in ``HH:MM`` format.
        category: Task category (e.g. "health", "learning").

    Returns:
        (data, slug) tuple.

    Raises:
        ValueError: If *slug* already exists in *data["tasks"]*.
    """
    slug = slug or slugify(name)
    if slug in data.get("tasks", {}):
        raise ValueError(f"Task '{slug}' already exists.")

    data["tasks"][slug] = {
        "name": name,
        "icon": icon or "✅",
        "times": list(times) if times else [],
        "category": category or "general",
        "active": True,
        "created": date.today().isoformat(),
    }
    return data, slug


def remove_task(data: Dict[str, Any], slug: str) -> Dict[str, Any]:
    """Archive a task (set active=False).  History is preserved.

    Args:
        data: The state dictionary (mutated in place).
        slug: Task slug to archive.

    Returns:
        The updated state dict.

    Raises:
        KeyError: If *slug* does not exist in *data["tasks"]*.
    """
    if slug not in data.get("tasks", {}):
        raise KeyError(f"Unknown task: {slug}")
    data["tasks"][slug]["active"] = False
    return data


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def get_today_status(
    data: Dict[str, Any],
) -> Tuple[List[Tuple[str, Dict[str, Any], bool, str]], List, List]:
    """Build today's task list with completion info.

    Args:
        data: The state dictionary.

    Returns:
        Tuple of (items, pending_lines, done_lines) where each item is
        (slug, task_dict, is_done, completed_at).
    """
    tasks = active_tasks(data)
    day = data["days"].get(today_str(), {})
    items: List[Tuple[str, Dict[str, Any], bool, str]] = []
    pending: List = []
    done: List = []

    for slug, t in tasks:
        entry = day.get(slug, {})
        is_done = bool(entry.get("done"))
        at_time = entry.get("at", "")
        items.append((slug, t, is_done, at_time))
        if is_done:
            done.append(items[-1])
        else:
            pending.append(items[-1])

    return items, pending, done


def get_pending_tasks(
    data: Dict[str, Any],
) -> List[Tuple[str, Dict[str, Any]]]:
    """Return active tasks that are not yet done today.

    Args:
        data: The state dictionary.

    Returns:
        List of (slug, task_dict) tuples for pending tasks.
    """
    day = data["days"].get(today_str(), {})
    return [
        (s, t)
        for s, t in active_tasks(data)
        if not day.get(s, {}).get("done")
    ]


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


def streak(data: Dict[str, Any], slug: str) -> int:
    """Compute the current streak for a task.

    The streak is the number of **consecutive days ending today** on which the
    task was marked done.

    Args:
        data: The state dictionary.
        slug: Task slug.

    Returns:
        Number of consecutive days (0 if not done today).
    """
    count = 0
    d = date.today()
    while True:
        key = d.isoformat()
        if data["days"].get(key, {}).get(slug, {}).get("done"):
            count += 1
            d -= timedelta(days=1)
        else:
            break
    return count


def completion_pct(
    data: Dict[str, Any],
    slug: str,
    days: int,
) -> Tuple[float, int, int]:
    """Calculate completion percentage over the last *days* days.

    Args:
        data: The state dictionary.
        slug: Task slug.
        days: Number of days to look back (including today).

    Returns:
        (percentage as float 0-100, number of days done, total days counted).
    """
    today = date.today()
    done_count = 0
    total = 0
    for i in range(days):
        d = (today - timedelta(days=i)).isoformat()
        # Only count days that the task was active — but always count today
        if not data["tasks"].get(slug, {}).get("active", True) and i != 0:
            continue
        total += 1
        if data["days"].get(d, {}).get(slug, {}).get("done"):
            done_count += 1
    return (done_count / total * 100) if total else 0.0, done_count, total


def prior_window_pct(
    data: Dict[str, Any],
    slug: str,
    days: int,
) -> Tuple[float, int, int]:
    """Calculate completion for the *days*-day window immediately before the
    most recent *days* days.

    Used for trend comparison.

    Args:
        data: The state dictionary.
        slug: Task slug.
        days: Size of the prior window (same length as current).

    Returns:
        (percentage, done count, total count) for the prior window.
    """
    today = date.today()
    # Prior window starts `days` days before the current window
    prior_end = today - timedelta(days=days)
    done_count = 0
    total = 0
    for i in range(days):
        d = (prior_end - timedelta(days=i)).isoformat()
        if not data["tasks"].get(slug, {}).get("active", True):
            continue
        total += 1
        if data["days"].get(d, {}).get(slug, {}).get("done"):
            done_count += 1
    return (done_count / total * 100) if total else 0.0, done_count, total


def compute_report(
    data: Dict[str, Any],
    days: int = 7,
) -> Dict[str, Any]:
    """Compute a full analytics report for the last *days* days.

    Args:
        data: The state dictionary.
        days: Number of days for the report window (7, 14, or 30).

    Returns:
        A dict with keys::

            {
                "window_days": int,
                "today": str,                       # ISO date
                "total_tasks": int,
                "done_today": int,
                "daily_pct": float,
                "tasks": [                          # one per active task
                    {
                        "slug": str,
                        "name": str,
                        "icon": str,
                        "category": str,
                        "pct": float,               # 0-100
                        "done": int,
                        "total": int,
                        "bar": str,                 # visual bar ███░░
                        "streak": int,
                        "trend_arrow": str,          # 📈 📉 ➡️
                        "trend_delta": float,        # percentage points
                        "prior_pct": float,
                    },
                    ...
                ],
            }
    """
    tasks = active_tasks(data)
    today_iso = today_str()
    day = data["days"].get(today_iso, {})

    report_tasks = []
    for slug, t in tasks:
        pct, done_c, total_c = completion_pct(data, slug, days)
        bar = "█" * int(pct // 10) + "░" * (10 - int(pct // 10))

        s = streak(data, slug)

        # Trend
        prior_pct, _, _ = prior_window_pct(data, slug, days)
        delta = pct - prior_pct
        if delta > 5:
            arrow = "📈"
        elif delta < -5:
            arrow = "📉"
        else:
            arrow = "➡️"

        report_tasks.append({
            "slug": slug,
            "name": t["name"],
            "icon": t["icon"],
            "category": t["category"],
            "pct": pct,
            "done": done_c,
            "total": total_c,
            "bar": bar,
            "streak": s,
            "trend_arrow": arrow,
            "trend_delta": round(delta, 1),
            "prior_pct": round(prior_pct, 1),
        })

    # Sort: highest completion first, then highest streak
    report_tasks.sort(key=lambda r: (-r["pct"], -r["streak"]))

    total_tasks = len(tasks)
    done_today = sum(1 for slug, _ in tasks if day.get(slug, {}).get("done"))

    return {
        "window_days": days,
        "today": today_iso,
        "total_tasks": total_tasks,
        "done_today": done_today,
        "daily_pct": (done_today / total_tasks * 100) if total_tasks else 0.0,
        "tasks": report_tasks,
    }
