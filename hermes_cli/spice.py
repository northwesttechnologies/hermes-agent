"""Spice: random prompt snippets to break repetitive patterns.

Ported from Sapphire's spice system. Each turn, one random snippet is
injected into the system prompt to keep responses fresh and varied.

The spice pool is loaded from hermes_cli/spice_pool.json (repo default)
and can be overridden by ~/.hermes/spice/spice_pool.json.

Enable/disable, in precedence order (mirrors the humanizer gate):

1. ``HERMES_SPICE`` env var — ``0``/``false``/``off``/``no`` opts out.
2. ``spice.enabled`` in ``config.yaml`` (default ``true``).

A malformed value anywhere leaves it on: a style feature that fails to
parse should not silently switch itself off, and it must never break a turn.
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

#: Environment variable that gates spice injection. Default: on.
ENV_VAR = "HERMES_SPICE"

#: Values that turn spice off. Anything else (including garbage) leaves it on.
_OFF_VALUES = frozenset({"0", "false", "off", "no", "none", ""})

#: config.yaml section + key.
CONFIG_SECTION = "spice"
CONFIG_KEY = "enabled"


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


def _config_enabled() -> Optional[bool]:
    """``spice.enabled`` from config.yaml, or None when absent/unreadable.

    Mirrors the humanizer gate: any import or parse failure yields None
    (fall through to the default), because a config read problem must not
    disable the feature.
    """
    try:
        from hermes_cli.config import load_config_readonly

        cfg: Any = load_config_readonly()
        if not isinstance(cfg, dict):
            return None
        section = cfg.get(CONFIG_SECTION)
        if not isinstance(section, dict):
            return None
        value = section.get(CONFIG_KEY)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() not in _OFF_VALUES
        return None
    except Exception:
        logger.debug("spice config read failed; using default (on)", exc_info=True)
        return None


def spice_enabled(env: Optional[dict[str, str]] = None) -> bool:
    """True unless the env var or config.yaml explicitly turns spice off.

    ``env`` defaults to ``os.environ``; tests pass their own mapping. The env
    var wins over the config file so a single-session override is possible.
    Garbage anywhere leaves spice on: fail toward on, like the humanizer gate.
    """
    source = os.environ if env is None else env
    raw = source.get(ENV_VAR)
    if raw is not None:
        return str(raw).strip().lower() not in _OFF_VALUES
    from_config = _config_enabled()
    return True if from_config is None else from_config


def get_spice_block(pool: Optional[dict[str, list[str]]] = None) -> str:
    """Get a spice snippet formatted for system prompt injection.

    Returns an empty string if spice is disabled or no snippet is available.
    Never raises: a broken style feature must not break a turn.
    """
    try:
        if not spice_enabled():
            return ""
        snippet = get_spice(pool)
    except Exception:  # pragma: no cover - defensive
        logger.debug("spice block failed; skipping injection", exc_info=True)
        return ""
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
