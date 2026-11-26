"""Sectioned personality prompt: pieces Wren can edit herself.

The system prompt is assembled from named sections stored in config:

    agent:
      sections:
        character: "You are Wren, Aaron's AI assistant..."
        relationship: "You are collaborative, like a partner..."
        mood: "Engaged and reflective."
        goals: "- Finish the Sapphire port\n- Monitor Loom recall"
        extras: "Prefer fixing root causes over patching symptoms."

Each section is optional. Empty sections are omitted from the prompt.
Wren updates sections via the `set_personality_section` tool, which writes
to config and takes effect on the next prompt build (no restart needed).

Assembly order: character, relationship, mood, goals, extras, then any
custom sections alphabetically. Sections are joined with blank lines.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

#: Fixed-order sections; custom sections sort alphabetically after these.
CANONICAL_ORDER = ["character", "relationship", "mood", "goals", "extras"]


def _get(cfg: Optional[dict[str, Any]], *keys: str, default: Any = None) -> Any:
    """Nested dict lookup tolerant of None/non-dict intermediate nodes."""
    node: Any = cfg
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def get_sections(cfg: Optional[dict[str, Any]]) -> dict[str, str]:
    """Return all configured sections as {name: text}."""
    raw = _get(cfg, "agent", "sections", default={})
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v).strip() for k, v in raw.items() if str(v).strip()}


def section_order(sections: dict[str, str]) -> list[str]:
    """Return section names in display order (canonical first, then alpha)."""
    ordered = [n for n in CANONICAL_ORDER if n in sections]
    custom = sorted(n for n in sections if n not in CANONICAL_ORDER)
    return ordered + custom


def build_sectioned_prompt(cfg: Optional[dict[str, Any]]) -> str:
    """Assemble the sectioned prompt. Returns empty string if no sections."""
    sections = get_sections(cfg)
    if not sections:
        return ""
    parts = []
    for name in section_order(sections):
        parts.append(sections[name])
    return "\n\n".join(parts)


def set_section(cfg_path: str, name: str, content: str) -> bool:
    """Write one section to config. Returns True on success."""
    try:
        from hermes_cli.config_backend import write_config_key

        key = f"agent.sections.{name}"
        write_config_key(cfg_path, key, content.strip())
        try:
            os.chmod(cfg_path, 0o600)
        except (OSError, NotImplementedError):
            pass
        return True
    except Exception:
        return False


def clear_section(cfg_path: str, name: str) -> bool:
    """Remove one section from config. Returns True on success."""
    try:
        from hermes_cli.config_backend import write_config_key

        key = f"agent.sections.{name}"
        write_config_key(cfg_path, key, "")
        try:
            os.chmod(cfg_path, 0o600)
        except (OSError, NotImplementedError):
            pass
        return True
    except Exception:
        return False
