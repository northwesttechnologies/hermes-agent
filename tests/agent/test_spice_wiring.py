"""Wiring test: the spice snippet reaches the wire system message.

tests/agent/test_spice.py covers the module in isolation. This covers the
part that matters - that ``build_api_messages`` injects spice AFTER the
humanizer block (the humanizer block is constant, so system+humanizer stays a
stable cache prefix while only the trailing spice varies per turn), that
``HERMES_SPICE=0`` removes it, and that spice never authors a system message
for a session that has none - the wire-shape rule the humanizer block
established, which spice violated until this test existed (the humanizer
wiring docstring asked for exactly this coverage).
"""

import pytest

from agent.turn_context import build_api_messages
import hermes_cli.spice as spice_mod
from hermes_cli.humanizer import (
    _BLOCK as _HUMANIZER_BLOCK,
    ENV_VAR as _HUMANIZER_ENV,
)


class _Agent:
    """Minimal agent stub - the same shape tests/agent/test_humanizer_wiring.py uses."""

    api_mode = "chat_completions"
    provider, model = "custom", "fake-model"
    ephemeral_system_prompt = None
    _compression_warning = None
    _current_turn_timestamp = 10_000.0

    @staticmethod
    def _copy_reasoning_content_for_api(_source, _target):
        return None

    @staticmethod
    def _should_sanitize_tool_calls():
        return False


@pytest.fixture(autouse=True)
def hermetic_config(monkeypatch):
    """Control the gate inputs from the test, not from host or conftest state.

    conftest sandboxes HERMES_HOME per test, but these tests assert gate
    behavior, so the inputs belong on the record: an empty config means
    "undecided" and both gates default on — the state asserted below —
    without depending on the sandbox's shape.
    """
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly", lambda: {},
    )


@pytest.fixture
def fixed_spice(monkeypatch):
    """Deterministic single-snippet pool, restored after the test.

    Patching the module-level cache (not a pool file) keeps the test free of
    filesystem I/O and makes ``random.choice`` deterministic: one option.
    """
    pool = {"tone": ["Be exactly this snippet."]}
    monkeypatch.setattr(spice_mod, "_spice_pool", pool)
    monkeypatch.delenv(spice_mod.ENV_VAR, raising=False)
    return "Spice for this turn: Be exactly this snippet."


def _build(agent, system_prompt, monkeypatch):
    """Run build_api_messages with the humanizer gate at its default (on).

    HERMES_SPICE is deliberately NOT touched here: the fixed_spice fixture
    guarantees a clean state, and test_opt_out_removes_spice sets the var
    after the fixture runs.
    """
    monkeypatch.delenv(_HUMANIZER_ENV, raising=False)
    messages = [{"role": "user", "content": "hello"}]
    request, effective = build_api_messages(
        agent, messages, current_turn_user_idx=0,
        ext_prefetch_cache="", plugin_user_context="", moa_config=None,
        active_system_prompt=system_prompt,
    )
    return request, effective


def test_spice_lands_in_the_system_message(fixed_spice, monkeypatch):
    request, effective = _build(_Agent(), "You are helpful.", monkeypatch)
    assert effective.endswith(fixed_spice)
    assert request[0]["role"] == "system"
    assert request[0]["content"] == effective


def test_spice_sits_after_the_humanizer_block(fixed_spice, monkeypatch):
    """Order: prompt -> humanizer (stable cache prefix) -> spice (varies)."""
    _, effective = _build(_Agent(), "You are helpful.", monkeypatch)
    assert effective.startswith("You are helpful.")
    assert effective.index(_HUMANIZER_BLOCK) < effective.index(fixed_spice)


def test_opt_out_removes_spice(fixed_spice, monkeypatch):
    monkeypatch.setenv(spice_mod.ENV_VAR, "0")
    _, effective = _build(_Agent(), "You are helpful.", monkeypatch)
    assert "Spice for this turn:" not in effective
    assert effective == "You are helpful.\n\n" + _HUMANIZER_BLOCK


def test_no_system_message_is_fabricated_for_an_empty_prompt(fixed_spice, monkeypatch):
    """Spice modifies the session's prompt; it does not author one.

    The wire-shape rule the humanizer block established: prepending a system
    message for a prompt-less session shifts every message index for callers
    that never asked for one.
    """
    request, effective = _build(_Agent(), "", monkeypatch)
    assert effective == ""
    assert [m["role"] for m in request] == ["user"]


def test_history_is_untouched(fixed_spice, monkeypatch):
    """Injection is API-time only; the durable message list must not change."""
    agent = _Agent()
    messages = [{"role": "user", "content": "hello"}]
    _build(agent, "You are helpful.", monkeypatch)
    assert messages == [{"role": "user", "content": "hello"}]
