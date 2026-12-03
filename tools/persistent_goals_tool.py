#!/usr/bin/env python3
"""Persistent goals tool: manage cross-session goals with an append-only journal.

Goals persist across sessions and drive the background thought loop. Each goal
has an id, title, priority, status, optional due date and parent, instructions,
and an append-only journal of notes.

This is Sapphire port item #3.
"""

import json
import logging
from typing import Any, Optional

from tools.registry import registry, tool_error

logger = logging.getLogger(__name__)


def manage_persistent_goals(
    action: str,
    goal_id: Optional[str] = None,
    title: Optional[str] = None,
    priority: Optional[int] = None,
    status: Optional[str] = None,
    due: Optional[str] = None,
    parent: Optional[str] = None,
    instructions: Optional[str] = None,
    note: Optional[str] = None,
) -> str:
    """Manage persistent cross-session goals.

    Args:
        action: One of 'add', 'update', 'journal', 'list', 'get', 'remove'.
        goal_id: Goal id (slug). Required for update/journal/get/remove.
        title: Goal title. Required for add.
        priority: 1 (highest) through 5 (lowest). Default 3.
        status: active | done | blocked | permanent. Default 'active'.
        due: Optional ISO date string.
        parent: Optional parent goal id (for subtasks).
        instructions: What to do / where we left off.
        note: Note to append to the journal (for 'journal' action).

    Returns:
        JSON string with the result.
    """
    try:
        from hermes_cli.persistent_goals import (
            add_goal, update_goal, journal_goal, get_goal, get_goals,
            remove_goal, active_goals_summary,
        )

        if action == "list":
            goals = get_goals(status=status)
            return json.dumps({"success": True, "action": "list", "goals": goals}, ensure_ascii=False)

        if action == "add":
            if not goal_id or not title:
                return tool_error("'add' requires goal_id and title", success=False)
            ok = add_goal(
                goal_id=goal_id, title=title,
                priority=priority or 3, status=status or "active",
                due=due, parent=parent, instructions=instructions or "",
            )
            if not ok:
                return tool_error(f"Goal '{goal_id}' already exists", success=False)
            return json.dumps({"success": True, "action": "add", "goal_id": goal_id}, ensure_ascii=False)

        if action == "update":
            if not goal_id:
                return tool_error("'update' requires goal_id", success=False)
            fields = {}
            if title is not None:
                fields["title"] = title
            if priority is not None:
                fields["priority"] = priority
            if status is not None:
                fields["status"] = status
            if due is not None:
                fields["due"] = due
            if parent is not None:
                fields["parent"] = parent
            if instructions is not None:
                fields["instructions"] = instructions
            ok = update_goal(goal_id, **fields)
            if not ok:
                return tool_error(f"Goal '{goal_id}' not found", success=False)
            return json.dumps({"success": True, "action": "update", "goal_id": goal_id}, ensure_ascii=False)

        if action == "journal":
            if not goal_id or not note:
                return tool_error("'journal' requires goal_id and note", success=False)
            ok = journal_goal(goal_id, note)
            if not ok:
                return tool_error(f"Goal '{goal_id}' not found", success=False)
            return json.dumps({"success": True, "action": "journal", "goal_id": goal_id}, ensure_ascii=False)

        if action == "get":
            if not goal_id:
                return tool_error("'get' requires goal_id", success=False)
            goal = get_goal(goal_id)
            if goal is None:
                return tool_error(f"Goal '{goal_id}' not found", success=False)
            return json.dumps({"success": True, "action": "get", "goal": goal}, ensure_ascii=False)

        if action == "remove":
            if not goal_id:
                return tool_error("'remove' requires goal_id", success=False)
            ok = remove_goal(goal_id)
            if not ok:
                return tool_error(f"Goal '{goal_id}' not found", success=False)
            return json.dumps({"success": True, "action": "remove", "goal_id": goal_id}, ensure_ascii=False)

        return tool_error(f"Unknown action: {action}. Use add, update, journal, list, get, or remove.", success=False)

    except Exception as e:
        logger.error("Failed to manage persistent goals: %s", e)
        return tool_error(f"Failed to manage goals: {e}", success=False)


PERSISTENT_GOALS_SCHEMA = {
    "name": "manage_persistent_goals",
    "description": (
        "Manage persistent cross-session goals with an append-only journal. "
        "Goals drive the background thought loop and appear in the wake routine. "
        "Actions: add (create a new goal), update (change fields), journal "
        "(append a note to a goal's journal), list (show all goals, optionally "
        "filtered by status), get (show one goal with its journal), remove "
        "(delete a goal). Goal fields: id (slug), title, priority (1-5, 1=highest), "
        "status (active/done/blocked/permanent), due (ISO date), parent (for "
        "subtasks), instructions (what to do / where we left off). Permanent "
        "goals can only take notes, never complete."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "update", "journal", "list", "get", "remove"],
                "description": "The operation to perform."
            },
            "goal_id": {
                "type": "string",
                "description": "Goal id (slug, e.g. 'sapphire-port'). Required for update/journal/get/remove."
            },
            "title": {
                "type": "string",
                "description": "Goal title. Required for add."
            },
            "priority": {
                "type": "integer",
                "minimum": 1,
                "maximum": 5,
                "description": "Priority: 1 (highest) through 5 (lowest). Default 3."
            },
            "status": {
                "type": "string",
                "enum": ["active", "done", "blocked", "permanent"],
                "description": "Goal status. Default 'active'."
            },
            "due": {
                "type": "string",
                "description": "Optional due date (ISO format, e.g. '2026-12-15')."
            },
            "parent": {
                "type": "string",
                "description": "Optional parent goal id (for subtasks)."
            },
            "instructions": {
                "type": "string",
                "description": "What to do / where we left off."
            },
            "note": {
                "type": "string",
                "description": "Note to append to the journal (for 'journal' action)."
            }
        },
        "required": ["action"],
    },
}


registry.register(
    name="manage_persistent_goals",
    toolset="goals",
    schema=PERSISTENT_GOALS_SCHEMA,
    handler=lambda args, **kw: manage_persistent_goals(
        action=args.get("action", ""),
        goal_id=args.get("goal_id"),
        title=args.get("title"),
        priority=args.get("priority"),
        status=args.get("status"),
        due=args.get("due"),
        parent=args.get("parent"),
        instructions=args.get("instructions"),
        note=args.get("note"),
    ),
    emoji="🎯",
)
