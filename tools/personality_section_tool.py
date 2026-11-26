#!/usr/bin/env python3
"""Sectioned personality tool: update one section of the system prompt.

The system prompt is assembled from named sections (character, relationship,
mood, goals, extras, plus any custom names) stored in config.yaml under
agent.sections.<name>. This tool updates one section; the change takes effect
on the next prompt build (after compression or session restart).
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from hermes_constants import get_hermes_home

logger = logging.getLogger(__name__)

from tools.registry import registry, tool_error


def set_personality_section(name: str, content: str, clear: bool = False) -> str:
    """Write one personality section to config.

    Args:
        name: Section name (e.g. 'character', 'mood', 'goals').
        content: New content for the section. Ignored if clear=True.
        clear: If True, remove the section entirely.

    Returns:
        JSON string with success status.
    """
    try:
        from hermes_cli.config_backend import write_config_key
        from hermes_cli.personality_sections import CANONICAL_ORDER

        config_path = get_hermes_home() / "config.yaml"
        key = f"agent.sections.{name}"

        if clear:
            write_config_key(config_path, key, "")
        else:
            write_config_key(config_path, key, content.strip())

        # List all sections for the response
        from hermes_cli.config import load_config_readonly
        cfg = load_config_readonly()
        sections = cfg.get("agent", {}).get("sections", {})
        active = {k: v for k, v in sections.items() if v and str(v).strip()}

        return json.dumps({
            "success": True,
            "section": name,
            "action": "cleared" if clear else "updated",
            "active_sections": list(active.keys()),
        }, ensure_ascii=False)
    except Exception as e:
        logger.error("Failed to set personality section %s: %s", name, e)
        return tool_error(f"Failed to update section '{name}': {e}", success=False)


PERSONALITY_SECTION_SCHEMA = {
    "name": "set_personality_section",
    "description": (
        "Update one section of your personality prompt. Sections are named text "
        "blocks (character, relationship, mood, goals, extras, or any custom name) "
        "that are assembled into your system prompt. Changes take effect on the "
        "next prompt rebuild. Use clear=true to remove a section. Use content='' "
        "to set an empty section (which is omitted from the prompt)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Section name (e.g. 'character', 'mood', 'goals', or any custom name)."
            },
            "content": {
                "type": "string",
                "description": "New content for the section. Ignored if clear is true."
            },
            "clear": {
                "type": "boolean",
                "description": "If true, remove the section entirely.",
                "default": False
            }
        },
        "required": ["name"],
    },
}


registry.register(
    name="set_personality_section",
    toolset="personality",
    schema=PERSONALITY_SECTION_SCHEMA,
    handler=lambda args, **kw: set_personality_section(
        name=args.get("name", ""),
        content=args.get("content", ""),
        clear=args.get("clear", False)
    ),
    emoji="🎭",
)
