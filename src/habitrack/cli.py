"""CLI entry point for the habit tracker.

Provides the ``habit`` command with subcommands for all tracker operations.
Uses only stdlib ``argparse`` for clean, dependency-free command-line parsing.
"""

import argparse
import json
import os
import sys
from datetime import date
from typing import Any, Dict, List, Optional

from habitrack.storage import (
    get_data_dir,
    ensure_dir,
    load_habits,
    save_habits,
    load_config,
    save_config,
)
from habitrack.tracker import (
    active_tasks,
    add_task,
    compute_report,
    get_pending_tasks,
    get_today_status,
    mark_done,
    mark_undone,
    remove_task,
    reset_today,
    slugify,
    streak,
)
from habitrack.defaults import seed_defaults
from habitrack.daemon import run_daemon, stop_daemon


# ---------------------------------------------------------------------------
# CLI helpers
# ---------------------------------------------------------------------------


def _load_save_habits(
    data_dir: Optional[str] = None,
    seed: bool = False,
) -> Dict[str, Any]:
    """Load habits, optionally seed defaults, and return the data dict.

    Args:
        data_dir: Data directory override.
        seed: If True, seed default tasks when tasks are empty.

    Returns:
        The loaded (and possibly seeded) data dict.
    """
    data = load_habits(data_dir)
    if seed:
        data = seed_defaults(data)
    return data


def _save_and_report(data: Dict[str, Any], data_dir: Optional[str] = None) -> None:
    """Save habits data and commit the change."""
    save_habits(data, data_dir)


def _ensure_habits_exist(data: Dict[str, Any]) -> bool:
    """Print an error and return False if no tasks exist."""
    if not data.get("tasks"):
        print("No habits yet — run `habit init` to set up.")
        return False
    return True


def _find_slug(data: Dict[str, Any], raw: str) -> Optional[str]:
    """Try to find a task slug by exact match or partial name match.

    Returns the matched slug, or None.
    """
    # Exact match
    if raw in data.get("tasks", {}):
        return raw
    # Partial name match (case-insensitive)
    raw_lower = raw.lower()
    for slug, t in data.get("tasks", {}).items():
        if raw_lower in t["name"].lower():
            return slug
        if raw_lower in slug:
            return slug
    return None


# ---------------------------------------------------------------------------
# Command implementations
# ---------------------------------------------------------------------------


def cmd_init(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Interactive initialization wizard."""
    data_dir = get_data_dir()
    ensure_dir(data_dir)

    print("🎯 Habit Tracker — Quick Setup\n")

    # Load existing config or start fresh
    config = load_config(data_dir)

    # Ask for name
    existing_name = config.get("user_name", "")
    prompt = f"Your name [{existing_name}]: " if existing_name else "Your name: "
    try:
        name = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        name = ""
    if name:
        config["user_name"] = name
    elif not existing_name:
        config["user_name"] = "User"

    print()

    # Interactive habit entry
    print("Let's set up some habits (one at a time). Press Enter with no name to finish.\n")

    new_habits = []
    while True:
        try:
            h_name = input("  Habit name (or blank to finish): ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not h_name:
            break

        try:
            h_icon = input(f"  Icon for '{h_name}' [✅]: ").strip() or "✅"
        except (EOFError, KeyboardInterrupt):
            h_icon = "✅"

        try:
            h_times = input(f"  Reminder times (comma-sep HH:MM, e.g. 09:00,21:00) [none]: ").strip()
        except (EOFError, KeyboardInterrupt):
            h_times = ""
        h_times_list = [t.strip() for t in h_times.split(",") if t.strip()] if h_times else []

        try:
            h_cat = input(f"  Category [general]: ").strip() or "general"
        except (EOFError, KeyboardInterrupt):
            h_cat = "general"

        new_habits.append((h_name, h_icon, h_times_list, h_cat))
        print(f"    ✅ Added '{h_name}' to the list.\n")

    # Build tasks
    data = {"tasks": {}, "days": {}}

    if new_habits:
        for name, icon, times, cat in new_habits:
            try:
                data, _ = add_task(data, name, icon=icon, times=times, category=cat)
            except ValueError as e:
                print(f"  ⚠️  {e}")
    else:
        # Seed defaults
        data = seed_defaults(data)
        # Set created date
        today = date.today().isoformat()
        for t in data["tasks"].values():
            if not t.get("created"):
                t["created"] = today
        print("  Seeded default habits: Vitamin D, Zinc, Vocal Exercise")

    # Save
    save_habits(data, data_dir)
    save_config(config, data_dir)

    print(f"\n✅ Setup complete!  Your habits are ready at {data_dir}")
    print("   Run `habit status` to see today's view.")
    return data


def cmd_status(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Show today's status view."""
    if not _ensure_habits_exist(data):
        return data

    items, pending, done = get_today_status(data)
    today_iso = date.today().isoformat()

    print(f"📋 Today — {today_iso}")
    if not items:
        print("  _(no active tasks — add some with `habit add`)_")
        return data

    for i, (slug, t, is_done, at_time) in enumerate(items, 1):
        mark = "✅" if is_done else "⬜"
        suffix = f" — _{at_time}_" if at_time else ""
        print(f"  {i}. {mark} {t['icon']} {t['name']}{suffix}")

    if pending:
        print(f"\n⏳ Pending: {len(pending)} item(s)")
    elif done:
        print("\n🎉 All done today!")
    return data


def cmd_done(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Mark tasks as done."""
    if not _ensure_habits_exist(data):
        return data

    if not args.slugs:
        print("Usage: habit done <slug|all> [more slugs...]")
        return data

    # Handle "all" specially
    if "all" in args.slugs:
        active = [s for s, _ in active_tasks(data)]
        if not active:
            print("No active tasks to mark done.")
            return data
        data = mark_done(data, active)
        _save_and_report(data)
        print("✅ Marked all tasks done!")
        return data

    resolved = []
    unknown = []
    for raw in args.slugs:
        slug = _find_slug(data, raw)
        if slug:
            resolved.append(slug)
        else:
            unknown.append(raw)

    if unknown:
        print(f"⚠️  Unknown tasks: {', '.join(unknown)}")
        if not resolved:
            return data

    data = mark_done(data, resolved)
    _save_and_report(data)

    names = [
        data["tasks"].get(s, {}).get("name", s)
        for s in resolved
    ]
    print(f"✅ Marked done: {', '.join(names)}")
    return data


def cmd_undone(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Revert tasks to pending."""
    if not _ensure_habits_exist(data):
        return data

    if not args.slugs:
        print("Usage: habit undone <slug> [more slugs...]")
        return data

    resolved = []
    unknown = []
    for raw in args.slugs:
        slug = _find_slug(data, raw)
        if slug:
            resolved.append(slug)
        else:
            unknown.append(raw)

    if unknown:
        print(f"⚠️  Unknown tasks: {', '.join(unknown)}")
        if not resolved:
            return data

    data = mark_undone(data, resolved)
    _save_and_report(data)
    print(f"↩️  Reverted: {', '.join(resolved)}")
    return data


def cmd_pending(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Show only pending tasks."""
    if not _ensure_habits_exist(data):
        return data

    pending = get_pending_tasks(data)
    if not pending:
        print("🎉 Everything checked off — nothing pending.")
        return data

    print(f"⏰ Heads up — {len(pending)} still pending for {date.today().isoformat()}:")
    for i, (slug, t) in enumerate(pending, 1):
        times = ", ".join(t.get("times", [])) or "—"
        print(f"  {i}. {t['icon']} {t['name']}  (scheduled: {times})")
    print("\nReply like: `habit done vitd zinc` — or `habit done all` to mark all done.")
    return data


def cmd_add(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Add a new habit."""
    if not args.name:
        print("Usage: habit add <name> [--icon] [--times] [--category]")
        return data

    slug = args.slug or slugify(args.name)

    times_list: List[str] = []
    if args.times:
        times_list = [t.strip() for t in args.times.split(",") if t.strip()]

    try:
        data, final_slug = add_task(
            data,
            args.name,
            slug=slug,
            icon=args.icon,
            times=times_list,
            category=args.category,
        )
    except ValueError as e:
        print(f"⚠️  {e}")
        return data

    _save_and_report(data)
    times_str = ", ".join(times_list) if times_list else "none"
    print(f"➕ Added '{args.icon} {args.name}' as '{final_slug}' (reminders: {times_str})")
    return data


def cmd_remove(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Archive a habit (keep history, hide from status)."""
    if not _ensure_habits_exist(data):
        return data

    slug = _find_slug(data, args.slug) if args.slug else None
    if not slug:
        print(f"❌ Unknown task: {args.slug}")
        return data

    try:
        name = data["tasks"][slug].get("name", slug)
        data = remove_task(data, slug)
        _save_and_report(data)
        print(f"📦 Archived '{name}' (history preserved)")
    except KeyError as e:
        print(f"❌ {e}")
    return data


def cmd_reset(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Clear today's completions."""
    if not _ensure_habits_exist(data):
        return data

    data = reset_today(data)
    _save_and_report(data)
    print(f"🔄 Reset today ({date.today().isoformat()})")
    return data


def cmd_report(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Show trend report."""
    if not _ensure_habits_exist(data):
        return data

    n = args.days or 7
    report = compute_report(data, n)

    print(f"📊 Habit Report — last {n} days ({report['today']})\n")

    if not report["tasks"]:
        print("No active tasks. Add some with `habit add`.")
        return data

    # Header
    print(f"{'Task':<30} {'Completion':<18} {'Done':<8} {'Streak':<8}")
    print("-" * 70)

    for t in report["tasks"]:
        name = f"{t['icon']} {t['name']}"
        print(f"{name:<30} `{t['bar']}` {t['pct']:5.1f}%   {t['done']}/{t['total']:<3}   {t['streak']}d 🔥")

    # Trend arrows
    has_trend = any(abs(t["trend_delta"]) >= 5 for t in report["tasks"])
    if has_trend and n in (7, 14, 30):
        print()
        for t in report["tasks"]:
            if abs(t["trend_delta"]) >= 5:
                print(f"  {t['trend_arrow']} {t['name']}: {t['prior_pct']:.0f}% → {t['pct']:.0f}% (Δ {t['trend_delta']:+.0f}%)")

    # Today's summary
    print(f"\n📅 Today: {report['done_today']}/{report['total_tasks']} done "
          f"({report['daily_pct']:.0f}%)")
    return data


def cmd_daemon(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Run or stop the background notifier daemon."""
    if args.stop:
        stop_daemon()
    elif args.background:
        print("Starting daemon in background...")
        run_daemon(foreground=False)
    else:
        print("Daemon running (Ctrl+C to stop)...")
        run_daemon(foreground=True)
    return data


def cmd_export(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Export data as JSON to stdout."""
    print(json.dumps(data, indent=2, default=str, ensure_ascii=False))
    return data


def cmd_import(data: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """Import data from a JSON file."""
    path = args.file
    if not os.path.isfile(path):
        print(f"❌ File not found: {path}")
        return data

    try:
        with open(path, "r") as f:
            imported = json.load(f)
    except json.JSONDecodeError as e:
        print(f"❌ Invalid JSON in {path}: {e}")
        return data

    # Validate structure
    if "tasks" not in imported or "days" not in imported:
        print("❌ Invalid data format — expected {'tasks': ..., 'days': ...}")
        return data

    # Merge: overwrite tasks and days
    data["tasks"] = imported["tasks"]
    data["days"] = imported["days"]
    _save_and_report(data)
    task_count = len(data["tasks"])
    day_count = len(data["days"])
    print(f"✅ Imported {task_count} tasks and {day_count} days of history from {path}")
    return data


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the CLI.

    Returns:
        An ``argparse.ArgumentParser`` instance.
    """
    p = argparse.ArgumentParser(
        prog="habit",
        description="Smart daily habit tracker — CLI, analytics, streaks, and daemon notifications.",
    )
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("status", help="Today's overview — completed/pending tasks")
    sub.add_parser("pending", help="Show only pending tasks (reminder view)")

    p_init = sub.add_parser("init", help="Interactive setup wizard")
    p_init.add_argument("--force", action="store_true",
                        help="Re-initialize even if habits exist")

    p_done = sub.add_parser("done", help="Mark task(s) done")
    p_done.add_argument("slugs", nargs="+", help="Task slug(s) or 'all'")

    p_undone = sub.add_parser("undone", help="Revert task to pending")
    p_undone.add_argument("slugs", nargs="+", help="Task slug(s)")

    p_add = sub.add_parser("add", help="Add a new habit")
    p_add.add_argument("name", help="Human-readable habit name")
    p_add.add_argument("--slug", help="Machine slug (auto-generated from name if omitted)")
    p_add.add_argument("--icon", default="✅", help="Emoji or text icon")
    p_add.add_argument("--times", help="Comma-separated reminder times, e.g. 09:00,21:00")
    p_add.add_argument("--category", default="general", help="Category (health, learning, etc.)")

    p_rem = sub.add_parser("remove", help="Archive a habit (keep history)")
    p_rem.add_argument("slug", help="Task slug to archive")

    sub.add_parser("reset", help="Clear today's completions")

    p_rep = sub.add_parser("report", help="Trend report with bars, streaks, and arrows")
    p_rep.add_argument("--days", type=int, default=7, choices=[7, 14, 30],
                       help="Report window in days (default: 7)")

    p_daemon = sub.add_parser("daemon", help="Background notifier daemon")
    p_daemon.add_argument("--background", action="store_true",
                          help="Fork to background")
    p_daemon.add_argument("--stop", action="store_true",
                          help="Stop the running daemon")

    sub.add_parser("export", help="Export all data as JSON to stdout")

    p_import = sub.add_parser("import", help="Import data from a JSON file")
    p_import.add_argument("file", help="Path to JSON file")

    return p


def main(argv: Optional[List[str]] = None) -> None:
    """Main entry point — parse args, dispatch to the appropriate command.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``).
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.cmd:
        args.cmd = "status"

    # For init, load/create data differently
    if args.cmd == "init":
        data = {"tasks": {}, "days": {}}
        cmd_init(data, args)
        return

    # Load data (without default seeding — status will show message)
    data = load_habits()

    # For import, load existing data and merge
    if args.cmd == "import":
        data = load_habits() or {"tasks": {}, "days": {}}

    dispatch = {
        "status": cmd_status,
        "pending": cmd_pending,
        "done": cmd_done,
        "undone": cmd_undone,
        "add": cmd_add,
        "remove": cmd_remove,
        "reset": cmd_reset,
        "report": cmd_report,
        "daemon": cmd_daemon,
        "export": cmd_export,
        "import": cmd_import,
    }

    handler = dispatch.get(args.cmd)
    if handler:
        handler(data, args)
    else:
        parser.print_help()
