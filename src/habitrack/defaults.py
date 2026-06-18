"""Default seed tasks used when initializing a fresh habit tracker."""

from typing import List, Dict, Any

DEFAULT_TASKS: List[Dict[str, Any]] = [
    {
        "slug": "vitd",
        "name": "Vitamin D",
        "icon": "💊",
        "times": ["09:00"],
        "category": "health",
    },
    {
        "slug": "zinc",
        "name": "Zinc",
        "icon": "💊",
        "times": ["09:00"],
        "category": "health",
    },
    {
        "slug": "vocal",
        "name": "Vocal Exercise",
        "icon": "🎵",
        "times": ["10:00"],
        "category": "health",
    },
]


def seed_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    """Seed data dict with default tasks if no tasks exist.

    Args:
        data: The state dictionary (must have a "tasks" key).

    Returns:
        The same data dict with default tasks added.
    """
    if data.get("tasks"):
        return data
    for t in DEFAULT_TASKS:
        data["tasks"][t["slug"]] = {
            "name": t["name"],
            "icon": t["icon"],
            "times": list(t["times"]),
            "category": t["category"],
            "active": True,
            "created": "",  # will be filled on first save if empty
        }
    return data
