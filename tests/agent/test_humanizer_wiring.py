"""Wiring test: the humanizer block reaches the wire system message.

tests/agent/test_humanizer.py covers the module in isolation. This covers the
part that actually matters — that ``build_api_messages`` injects it, in the
right position, and that opting out removes it. Spice's equivalent
(test_spice_wiring.py) follows this pattern.
"""

import pytest

from agent.turn_context import build_api_messages
from hermes_cli.humanizer import _BLOCK, ENV_VAR


@pytest.fixture(autouse=True)
def hermetic_gates(monkeypatch):
    """Control the gate inputs from the test, not from host or conftest state.

    conftest sandboxes HERMES_HOME per test, but these tests assert gate
    behavior, so the inputs belong on the record: an empty config means
    "undecided" and the humanizer gate defaults on — the state asserted
    below — without depending on the sandbox's shape. Spice is switched off
    by env var so the exact-string assertions stay about the humanizer
    block alone, and ``build_api_messages`` never loads a spice pool into
    ``effective`` (or caches one in a module global) during these tests.
    """
    monkeypatch.setenv("HERMES_SPICE", "0")
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly", lambda: {},
    )


class _Agent:
    """Minimal agent stub — the same shape tests/agent/test_image_replay.py uses."""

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


def _build(agent, system_prompt, monkeypatch, env=None):
    """Run build_api_messages with a controlled environment for the gate."""
    if env is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, env)
    messages = [{"role": "user", "content": "hello"}]
    request, effective = build_api_messages(
        agent, messages, current_turn_user_idx=0,
        ext_prefetch_cache="", plugin_user_context="", moa_config=None,
        active_system_prompt=system_prompt,
    )
    return request, effective


def test_block_lands_in_the_system_message(monkeypatch):
    request, effective = _build(_Agent(), "You are helpful.", monkeypatch)
    assert _BLOCK in effective
    assert request[0]["role"] == "system"
    assert request[0]["content"] == effective


def test_block_appended_after_the_session_prompt(monkeypatch):
    """Order matters: the cached session prompt stays the prefix."""
    _, effective = _build(_Agent(), "You are helpful.", monkeypatch)
    assert effective.startswith("You are helpful.")
    assert effective.index("You are helpful.") < effective.index(_BLOCK)


def test_opt_out_removes_the_block(monkeypatch):
    _, effective = _build(_Agent(), "You are helpful.", monkeypatch, env="0")
    assert "Writing style (standing instruction" not in effective
    assert effective == "You are helpful."


def test_no_system_message_is_fabricated_for_an_empty_prompt(monkeypatch):
    """A session with no system prompt keeps its wire shape.

    The block modifies the session's prompt; it does not author one. Prepending
    a system message here would shift every message index for callers that
    never asked for one (the regression that broke test_replay_cleanup).
    """
    request, effective = _build(_Agent(), "", monkeypatch)
    assert effective == ""
    assert _BLOCK not in effective
    assert [m["role"] for m in request] == ["user"]


def test_history_is_untouched(monkeypatch):
    """Injection is API-time only; the durable message list must not change."""
    agent = _Agent()
    messages = [{"role": "user", "content": "hello"}]
    monkeypatch.delenv(ENV_VAR, raising=False)
    build_api_messages(
        agent, messages, current_turn_user_idx=0,
        ext_prefetch_cache="", plugin_user_context="", moa_config=None,
        active_system_prompt="You are helpful.",
    )
    assert messages == [{"role": "user", "content": "hello"}]


def test_ephemeral_prompt_sits_between_session_and_style(monkeypatch):
    """Recall/ephemeral context is injected before the style rules."""
    agent = _Agent()
    agent.ephemeral_system_prompt = "Recalled: Aaron is in Tacoma."
    _, effective = _build(agent, "You are helpful.", monkeypatch)
    assert effective.index("Recalled: Aaron is in Tacoma.") < effective.index(_BLOCK)


def test_injection_is_stable_across_turns(monkeypatch):
    """The block is constant, so the cache prefix does not churn turn to turn."""
    first, _ = _build(_Agent(), "You are helpful.", monkeypatch)
    second, _ = _build(_Agent(), "You are helpful.", monkeypatch)
    assert first[0]["content"] == second[0]["content"]