"""Humanizer: condensed style rules injected into every system prompt.

The full humanizer skill (``skills/creative/humanizer/SKILL.md``, upstream
blader/humanizer v5.0.0) is 26 patterns deep and loads on demand. Most turns
never need it, but the failures it guards against are the ones that leak into
*every* reply: chatbot residue, staged run-ups, forced triads, a verdict where
a fact should end the sentence.

This module carries a condensed block for the system prompt. It is deliberately
short — it rides in front of every request — and it obeys three rules the skill
itself states:

* Protection beats style. Quotes, numbers, attributions and the writer's
  conclusion are never edited to satisfy a pattern.
* A weak pattern alone is not a defect. Only the top tells are fixed on sight;
  the rest are fixed when they co-occur, because one instance may be deliberate.
* Removing tells is half the job. Sterile, voiceless prose is as obvious as
  slop, so the block asks for a position, not for cleanliness.

Enable/disable, in precedence order:

1. ``HERMES_HUMANIZER`` env var — ``0``/``false``/``off``/``no`` opts out.
2. ``humanizer.enabled`` in ``config.yaml`` (default ``true``).

A malformed value anywhere leaves it on: a style instruction that fails to
parse should not silently switch itself off, and it must never break a turn.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Environment variable that gates the injection. Default: on.
ENV_VAR = "HERMES_HUMANIZER"

#: Values that turn the injection off. Anything else (including garbage) leaves it on.
_OFF_VALUES = frozenset({"0", "false", "off", "no", "none", ""})

#: config.yaml section + key.
CONFIG_SECTION = "humanizer"
CONFIG_KEY = "enabled"

#: Header line so the model can tell this is a standing instruction, not content.
_HEADER = "Writing style (standing instruction, applies to every reply):"

#: The condensed rules. Kept under ~200 words: this rides in front of every request.
_RULES = """\
- Fix on sight: "not X but Y" framing; chatbot residue (greetings, flattery, \
"great question", offers to go deeper, sign-offs); forced triads; inflated \
significance and sales language ("game-changer", "seamless", "unleash"); \
staged run-ups that defer the point; a one-line dramatic fragment used as a \
closer.
- Leave alone unless two unrelated problems land together: passive voice, \
hyphenated pairs, curly quotes, bold as decoration, adverb openers. One \
instance may be deliberate.
- Never edit to satisfy a rule: direct quotations, names, dates, numbers, \
citations, the cause/correlation and plan/promise distinctions, and the \
writer's own conclusion with its strength intact.
- Say the thing, then stop. End on the last concrete fact, not a verdict or a \
reassurance the reader didn't ask for.
- Stripping tells is not the same as having a voice. Report the fact, then \
react to it. Vary sentence length. Acknowledge when something is impressive \
and unsettling at once. Use "I" when it fits."""

#: Assembled block, built once at import.
_BLOCK = f"{_HEADER}\n{_RULES}"


def _config_enabled() -> Optional[bool]:
    """``humanizer.enabled`` from config.yaml, or None when absent/unreadable.

    Read-only and cache-friendly: uses ``load_config_readonly`` and never
    mutates the result. Any import or parse failure yields None (fall through
    to the default), because a config read problem must not disable the rules.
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
        logger.debug("humanizer config read failed; using default (on)", exc_info=True)
        return None


def humanizer_enabled(env: Optional[dict[str, str]] = None) -> bool:
    """True unless the env var or config.yaml explicitly turns the injection off.

    ``env`` defaults to ``os.environ``; tests pass their own mapping. The env
    var wins over the config file so a single-session override is possible.
    """
    source = os.environ if env is None else env
    raw = source.get(ENV_VAR)
    if raw is not None:
        return str(raw).strip().lower() not in _OFF_VALUES
    from_config = _config_enabled()
    return True if from_config is None else from_config


def humanizer_block(env: Optional[dict[str, str]] = None) -> str:
    """The style block for system-prompt injection, or ``""`` when disabled.

    Never raises: a broken style instruction must not break a turn.
    """
    try:
        if not humanizer_enabled(env):
            return ""
        return _BLOCK
    except Exception:  # pragma: no cover - defensive
        logger.warning("humanizer block failed; skipping injection", exc_info=True)
        return ""


def humanizer_rules_for_prompt() -> str:
    """Convenience wrapper matching the ``spice_for_prompt`` call shape."""
    return humanizer_block()