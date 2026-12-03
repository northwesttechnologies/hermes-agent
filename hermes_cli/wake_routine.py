"""Wake routine: session-start context from Loom memories and active goals.

Called at the start of a session or on heartbeat. Produces a compact context
block with:
  - Recent Loom memories (top N, most recent)
  - Active goals (from personality sections)

Design principles:
  - Fast: total timeout 5s, each component has its own timeout
  - Graceful degradation: if Loom is down, skip it
  - Compact: max ~1000 chars total
  - Byte-stable within a session: built once, cached on the agent

This is Sapphire port item #2 from the backlog.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

#: Total time budget for the wake routine (seconds).
WAKE_TIMEOUT_S = 5.0

#: Per-component timeout (seconds).
COMPONENT_TIMEOUT_S = 1.5

#: Maximum characters for the full wake context.
WAKE_MAX_CHARS = 1200

#: Maximum recent memories to include.
WAKE_MAX_MEMORIES = 5


def _get_env(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read env var with WREN_ prefix fallback."""
    val = os.environ.get(name)
    if val is not None:
        return val
    return os.environ.get("WREN_" + name, default)


def _loom_url() -> str:
    return _get_env("LOOM_URL", "http://127.0.0.1:8765") or "http://127.0.0.1:8765"


def _loom_token() -> Optional[str]:
    """Read Loom API token from $HERMES_HOME/loom/api_token or ~/.local/share/loom/api_token."""
    hermes_home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    for token_path in (
        os.path.join(hermes_home, "loom", "api_token"),
        os.path.expanduser("~/.local/share/loom/api_token"),
    ):
        try:
            with open(token_path, "r", encoding="utf-8") as f:
                token = f.read().strip()
                if token:
                    return token
        except OSError:
            continue
    return None


def _loom_get(path: str, params: Optional[dict] = None, timeout: float = COMPONENT_TIMEOUT_S) -> Optional[Any]:
    """GET from Loom API. Returns parsed JSON or None on any error."""
    try:
        import requests
        url = _loom_url() + path
        headers = {}
        token = _loom_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            return resp.json()
    except Exception as e:
        logger.debug("wake_routine: Loom GET %s failed: %s", path, e)
    return None


def _recent_memories() -> list[dict[str, Any]]:
    """Get the most recent N memories from Loom."""
    data = _loom_get("/v1/memories", {"limit": WAKE_MAX_MEMORIES, "order": "newest"})
    if isinstance(data, dict):
        return data.get("items", [])[:WAKE_MAX_MEMORIES]
    if isinstance(data, list):
        return data[:WAKE_MAX_MEMORIES]
    return []


def _active_goals(cfg: Optional[dict]) -> str:
    """Get active goals from personality sections and persistent goals."""
    parts = []
    # Personality section goals (free-text)
    try:
        from hermes_cli.personality_sections import get_sections
        sections = get_sections(cfg)
        section_goals = sections.get("goals", "")
        if section_goals:
            parts.append(section_goals)
    except Exception:
        pass
    # Persistent goals (structured, with journal)
    try:
        from hermes_cli.persistent_goals import active_goals_summary
        summary = active_goals_summary()
        if summary:
            parts.append(summary)
    except Exception:
        pass
    return "\n\n".join(parts)


def _format_memories(memories: list[dict[str, Any]]) -> str:
    """Format recent memories for the wake context."""
    if not memories:
        return ""
    lines = ["Recent memories:"]
    for m in memories:
        content = m.get("content", "")
        if len(content) > 150:
            content = content[:147] + "..."
        lines.append(f"  - {content}")
    return "\n".join(lines)


def build_wake_context(cfg: Optional[dict] = None) -> str:
    """Build the wake context block.

    Returns a compact string with recent memories and active goals.
    Empty string if nothing to report or if all components fail.
    """
    start = time.monotonic()
    parts: list[str] = []

    # Recent memories
    try:
        memories = _recent_memories()
        formatted = _format_memories(memories)
        if formatted:
            parts.append(formatted)
    except Exception as e:
        logger.debug("wake_routine: memories failed: %s", e)

    # Active goals
    try:
        goals = _active_goals(cfg)
        if goals:
            parts.append(f"Active goals:\n{goals}")
    except Exception as e:
        logger.debug("wake_routine: goals failed: %s", e)

    elapsed = time.monotonic() - start
    if elapsed > WAKE_TIMEOUT_S:
        logger.warning("wake_routine: took %.1fs (budget %.1fs)", elapsed, WAKE_TIMEOUT_S)

    if not parts:
        return ""

    result = "\n\n".join(parts)
    if len(result) > WAKE_MAX_CHARS:
        result = result[:WAKE_MAX_CHARS - 3] + "..."
    return result


def should_run_wake(agent: Any) -> bool:
    """Determine if the wake routine should run for this agent.

    Runs at session start and on heartbeat, but not for delegated children
    or one-shot agents.
    """
    if getattr(agent, "skip_context_files", False):
        return False
    if getattr(agent, "skip_wake", False):
        return False
    # One-shot agents don't need wake context
    try:
        from agent.oneshot_footprint import agent_is_oneshot
        if agent_is_oneshot(agent):
            return False
    except Exception:
        pass
    return True


def get_wake_context(agent: Any) -> str:
    """Get wake context, cached per agent instance.

    Built once per agent lifecycle to keep the prompt byte-stable.
    """
    cached = getattr(agent, "_wake_context", None)
    if cached is not None:
        return cached

    if not should_run_wake(agent):
        agent._wake_context = ""
        return ""

    try:
        from hermes_cli.config import load_config_readonly
        cfg = load_config_readonly()
    except Exception:
        cfg = None

    ctx = build_wake_context(cfg)
    agent._wake_context = ctx
    return ctx
