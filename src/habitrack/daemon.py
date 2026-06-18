"""Background daemon that checks pending tasks at scheduled times and sends
desktop notifications.

Supports Linux (``notify-send``), macOS (``osascript``), and a plain-text
fallback.  Stores a PID file so that ``habit daemon --stop`` can terminate the
running process.
"""

import os
import signal
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from habitrack.storage import get_data_dir, load_habits, load_config, ensure_dir
from habitrack.tracker import active_tasks


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------


def _notify_linux(title: str, message: str) -> bool:
    """Send a desktop notification via ``notify-send`` (Linux).

    Returns True if the command succeeded.
    """
    import subprocess
    try:
        subprocess.run(
            ["notify-send", title, message],
            timeout=5,
            capture_output=True,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _notify_macos(title: str, message: str) -> bool:
    """Send a desktop notification via ``osascript`` (macOS).

    Returns True if the command succeeded.
    """
    import subprocess
    try:
        subprocess.run(
            ["osascript", "-e",
             f'display notification "{message}" with title "{title}"'],
            timeout=5,
            capture_output=True,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def notify(title: str, message: str) -> None:
    """Send a desktop notification using the best available method.

    Tries ``notify-send`` (Linux), then ``osascript`` (macOS), and falls back
    to printing to stdout.

    Args:
        title: Notification title.
        message: Notification body.
    """
    if _notify_linux(title, message):
        return
    if _notify_macos(title, message):
        return
    # Fallback
    print(f"[{datetime.now().strftime('%H:%M')}] {title}: {message}")


# ---------------------------------------------------------------------------
# PID file
# ---------------------------------------------------------------------------


def _pid_path() -> str:
    return os.path.join(get_data_dir(), "daemon.pid")


def _write_pid() -> None:
    ensure_dir(get_data_dir())
    with open(_pid_path(), "w") as f:
        f.write(str(os.getpid()))


def _read_pid() -> Optional[int]:
    try:
        with open(_pid_path()) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def _remove_pid() -> None:
    try:
        os.remove(_pid_path())
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Daemon loop
# ---------------------------------------------------------------------------

def _get_reminder_times(data: Dict[str, Any]) -> List[Tuple[str, str, str, str]]:
    """Return list of (slug, name, icon, time_str) for tasks with reminder times."""
    reminders = []
    for slug, t in active_tasks(data):
        for t_str in t.get("times", []):
            if t_str:
                reminders.append((slug, t["name"], t["icon"], t_str))
    return reminders


def _check_and_notify(data: Dict[str, Any], notified: set) -> None:
    """Check if any pending task has a reminder time matching the current minute.

    Args:
        data: The state dictionary.
        notified: Set of ``(slug, time_str)`` tuples already notified today.
    """
    now = datetime.now()
    current_time = now.strftime("%H:%M")
    today_str = now.strftime("%Y-%m-%d")
    day = data["days"].get(today_str, {})

    for slug, name, icon, t_str in _get_reminder_times(data):
        if t_str != current_time:
            continue
        key = (slug, today_str, t_str)
        if key in notified:
            continue
        # Only notify if the task is still pending
        if day.get(slug, {}).get("done"):
            continue
        notify(
            "Habit Tracker",
            f"⏰ {icon} {name} is pending!  (scheduled: {t_str})",
        )
        notified.add(key)


def run_daemon(foreground: bool = True) -> None:
    """Run the habit reminder daemon.

    Polls every 60 seconds, checks pending tasks against scheduled reminder
    times, and sends a notification when a task becomes due.

    Args:
        foreground: If True, run in the foreground.  If False, fork to
            background (Unix only).
    """
    if not foreground:
        pid = os.fork()
        if pid > 0:
            # Parent exits, child continues
            sys.exit(0)

    _write_pid()
    notified: set = set()

    try:
        while True:
            now = datetime.now()
            data = load_habits()
            _check_and_notify(data, notified)

            # Sleep until the next minute boundary (≈60s)
            next_min = 60 - now.second
            time.sleep(next_min)
    except KeyboardInterrupt:
        pass
    finally:
        _remove_pid()


def stop_daemon() -> bool:
    """Stop a running daemon by reading its PID file and sending SIGTERM.

    Returns:
        True if the daemon was stopped, False if no PID file was found.
    """
    pid = _read_pid()
    if pid is None:
        print("No running daemon found (no PID file).")
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Sent stop signal to daemon (PID {pid}).")
        _remove_pid()
        return True
    except ProcessLookupError:
        print(f"Daemon PID {pid} not found (already stopped?).")
        _remove_pid()
        return False
    except PermissionError:
        print(f"Permission denied stopping PID {pid}.")
        return False
