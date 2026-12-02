"""Spice: random prompt snippets to break repetitive patterns.

Ported from Sapphire's spice system. Each turn, one random snippet is
injected into the system prompt to keep responses fresh and varied.

The spice pool is loaded from hermes_cli/spice_pool.json (repo default)
and can be overridden by ~/.hermes/spice/spice_pool.json.
"""

from __future__ import annotations

import json
import logging
import os
import random
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Path to the default spice pool (shipped with the repo)
_DEFAULT_POOL_PATH = Path(__file__).parent / "spice_pool.json"

#: Path to the user-overridable spice pool
_USER_POOL_PATH = Path(os.path.expanduser("~/.hermes/spice/spice_pool.json"))


def _load_pool(path: Path) -> Optional[dict[str, list[str]]]:
    """Load a spice pool JSON file. Returns None on failure."""
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("spice pool must be a JSON object")
        # Filter out comment keys and validate structure
        pool = {}
        for key, value in data.items():
            if key.startswith("_"):
                continue
            if isinstance(value, list) and all(isinstance(s, str) for s in value):
                pool[key] = value
        return pool if pool else None
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning("Failed to load spice pool from %s: %s", path, e)
        return None


def load_spice_pool() -> dict[str, list[str]]:
    """Load the spice pool, preferring user override over repo default."""
    user_pool = _load_pool(_USER_POOL_PATH)
    if user_pool:
        logger.debug("Loaded user spice pool from %s", _USER_POOL_PATH)
        return user_pool
    default_pool = _load_pool(_DEFAULT_POOL_PATH)
    if default_pool:
        logger.debug("Loaded default spice pool from %s", _DEFAULT_POOL_PATH)
        return default_pool
    logger.warning("No spice pool found; returning empty pool")
    return {}


def _flatten_pool(pool: dict[str, list[str]]) -> list[str]:
    """Flatten all categories into a single list of snippets."""
    snippets = []
    for category_snippets in pool.values():
        snippets.extend(category_snippets)
    return snippets


def get_spice(pool: Optional[dict[str, list[str]]] = None) -> Optional[str]:
    """Get one random spice snippet. Returns None if pool is empty."""
    if pool is None:
        pool = load_spice_pool()
    snippets = _flatten_pool(pool)
    if not snippets:
        return None
    return random.choice(snippets)


def get_spice_block(pool: Optional[dict[str, list[str]]] = None) -> str:
    """Get a spice snippet formatted for system prompt injection.

    Returns an empty string if no spice is available.
    """
    snippet = get_spice(pool)
    if snippet is None:
        return ""
    return f"Spice for this turn: {snippet}"


# Module-level pool loaded once; can be reloaded if the file changes
_spice_pool: Optional[dict[str, list[str]]] = None


def reload_pool() -> dict[str, list[str]]:
    """Reload the spice pool from disk. Useful after editing the JSON."""
    global _spice_pool
    _spice_pool = load_spice_pool()
    return _spice_pool


def get_pool() -> dict[str, list[str]]:
    """Get the current spice pool (loading on first access)."""
    global _spice_pool
    if _spice_pool is None:
        _spice_pool = load_spice_pool()
    return _spice_pool


def spice_for_prompt() -> str:
    """Convenience: get a spice block using the module-level pool."""
    return get_spice_block(get_pool())
