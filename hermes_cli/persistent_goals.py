"""Persistent cross-session goals with an append-only journal.

Sapphire port item #3. Unlike hermes_cli/goals.py (the per-session /goal Ralph
loop), these are long-term goals that persist across sessions and drive the
background thought loop (autonomous downtime work).

Each goal has:
  - id: stable slug (e.g. "sapphire-port")
  - title: human-readable name
  - priority: 1 (highest) through 5 (lowest)
  - status: active | done | blocked | permanent
  - due: optional ISO date string
  - parent: optional parent goal id (for subtasks)
  - instructions: what to do / where we left off
  - journal: append-only list of {ts, note} entries

Permanent goals (status="permanent") can only take notes — they never
complete. Regular goals can be marked done.

Storage: ~/.hermes/persistent_goals.json (auto-created).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone, UTC
from typing import Any, Dict, List, Optional


def _goals_path() -> str:
    hermes_home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    return os.path.join(hermes_home, "persistent_goals.json")


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load() -> dict[str, Any]:
    path = _goals_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and "goals" in data:
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"goals": []}


def _save(data: dict[str, Any]) -> None:
    path = _goals_path()
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except OSError:
        pass


def get_goals(status: Optional[str] = None, parent: Optional[str] = None) -> list[dict[str, Any]]:
    """Get all goals, optionally filtered by status or parent."""
    data = _load()
    goals = data["goals"]
    if status:
        goals = [g for g in goals if g.get("status") == status]
    if parent:
        goals = [g for g in goals if g.get("parent") == parent]
    return sorted(goals, key=lambda g: (g.get("priority", 3), g.get("title", "")))


def get_goal(goal_id: str) -> Optional[dict[str, Any]]:
    """Get a single goal by id."""
    for g in _load()["goals"]:
        if g.get("id") == goal_id:
            return g
    return None


def add_goal(
    goal_id: str,
    title: str,
    priority: int = 3,
    status: str = "active",
    due: Optional[str] = None,
    parent: Optional[str] = None,
    instructions: str = "",
) -> bool:
    """Add a new goal. Returns False if id already exists."""
    data = _load()
    if any(g.get("id") == goal_id for g in data["goals"]):
        return False
    goal = {
        "id": goal_id,
        "title": title,
        "priority": priority,
        "status": status,
        "instructions": instructions,
        "journal": [{"ts": _now_iso(), "note": f"Goal created: {title}"}],
    }
    if due:
        goal["due"] = due
    if parent:
        goal["parent"] = parent
    data["goals"].append(goal)
    _save(data)
    return True


def update_goal(goal_id: str, **fields) -> bool:
    """Update fields on an existing goal. Returns False if not found."""
    data = _load()
    for g in data["goals"]:
        if g.get("id") == goal_id:
            for k, v in fields.items():
                if k == "journal":
                    continue  # journal is append-only via journal_goal
                g[k] = v
            _save(data)
            return True
    return False


def journal_goal(goal_id: str, note: str) -> bool:
    """Append a note to a goal's journal. Returns False if not found."""
    data = _load()
    for g in data["goals"]:
        if g.get("id") == goal_id:
            g.setdefault("journal", []).append({"ts": _now_iso(), "note": note})
            _save(data)
            return True
    return False


def remove_goal(goal_id: str) -> bool:
    """Remove a goal entirely. Returns False if not found."""
    data = _load()
    before = len(data["goals"])
    data["goals"] = [g for g in data["goals"] if g.get("id") != goal_id]
    if len(data["goals"]) < before:
        _save(data)
        return True
    return False


def active_goals_summary() -> str:
    """Compact text summary of active goals for the wake routine / thought loop."""
    goals = get_goals(status="active")
    if not goals:
        return ""
    lines = ["Active persistent goals:"]
    for g in goals[:5]:
        title = g.get("title", "")
        instr = g.get("instructions", "")
        if instr:
            lines.append(f"  - {title}: {instr}")
        else:
            lines.append(f"  - {title}")
    return "\n".join(lines)
