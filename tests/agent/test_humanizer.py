"""Tests for hermes_cli.humanizer — always-on style injection.

Mirrors tests/agent/test_spice.py: the block rides in front of every request, so
the tests pin the things that must not drift — the gate semantics, the protection
rules outranking the style rules, and the fact that a failure here can never
break a turn.
"""

import pytest

from hermes_cli.humanizer import (
    CONFIG_KEY,
    CONFIG_SECTION,
    ENV_VAR,
    _BLOCK,
    _OFF_VALUES,
    _config_enabled,
    humanizer_block,
    humanizer_enabled,
    humanizer_rules_for_prompt,
)


# --- gate: environment -------------------------------------------------------


@pytest.mark.parametrize("value", ["0", "false", "FALSE", "off", "no", "none", "", "  0  "])
def test_off_values_disable(value):
    assert humanizer_enabled(env={ENV_VAR: value}) is False


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "maybe", "garbage"])
def test_on_or_unparseable_values_leave_it_on(value):
    """A malformed value must not silently switch the rules off."""
    assert humanizer_enabled(env={ENV_VAR: value}) is True


def test_absent_env_var_defaults_on():
    assert humanizer_enabled(env={}) is True


def test_env_var_wins_over_config(monkeypatch):
    """Env is the single-session override; it must beat config.yaml either way."""
    monkeypatch.setattr(
        "hermes_cli.humanizer._config_enabled", lambda: False
    )
    assert humanizer_enabled(env={ENV_VAR: "1"}) is True

    monkeypatch.setattr(
        "hermes_cli.humanizer._config_enabled", lambda: True
    )
    assert humanizer_enabled(env={ENV_VAR: "0"}) is False


# --- gate: config.yaml -------------------------------------------------------


def test_config_true_enables(monkeypatch):
    monkeypatch.setattr(
        "hermes_cli.humanizer._config_enabled", lambda: True
    )
    assert humanizer_enabled(env={}) is True


def test_config_false_disables(monkeypatch):
    monkeypatch.setattr(
        "hermes_cli.humanizer._config_enabled", lambda: False
    )
    assert humanizer_enabled(env={}) is False


def test_config_absent_defaults_on(monkeypatch):
    monkeypatch.setattr(
        "hermes_cli.humanizer._config_enabled", lambda: None
    )
    assert humanizer_enabled(env={}) is True


def test_config_read_failure_does_not_disable(monkeypatch):
    """A broken config read means "undecided", never "off".

    Patched at the config boundary rather than ``builtins.__import__``: a global
    import hook poisons ``sys.modules`` for every later test in the session.
    """
    import hermes_cli.config as config_mod

    def boom():
        raise RuntimeError("config unreadable")

    monkeypatch.setattr(config_mod, "load_config_readonly", boom)
    # _config_enabled swallows the failure into None; the default stays on.
    assert _config_enabled() is None
    assert humanizer_enabled(env={}) is True


def test_config_section_shape(monkeypatch):
    """``humanizer: {enabled: ...}`` is the documented key path."""
    import hermes_cli.humanizer as mod

    calls = {}

    def fake_load():
        return {CONFIG_SECTION: {CONFIG_KEY: False}}

    monkeypatch.setattr("hermes_cli.config.load_config_readonly", fake_load)
    calls["off"] = mod._config_enabled()

    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {CONFIG_SECTION: {CONFIG_KEY: True}},
    )
    calls["on"] = mod._config_enabled()

    # missing section / non-dict section / non-bool value all mean "undecided"
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly", lambda: {}
    )
    calls["no_section"] = mod._config_enabled()
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {CONFIG_SECTION: "not-a-dict"},
    )
    calls["bad_section"] = mod._config_enabled()

    assert calls == {"off": False, "on": True, "no_section": None, "bad_section": None}


# --- the block itself --------------------------------------------------------


def test_block_is_non_empty_when_enabled():
    assert humanizer_block(env={}) == _BLOCK
    assert len(_BLOCK) > 200


def test_block_is_empty_when_disabled():
    assert humanizer_block(env={ENV_VAR: "0"}) == ""


def test_block_never_raises(monkeypatch):
    """Style rules are optional; a failure inside them must not break a turn."""
    monkeypatch.setattr(
        "hermes_cli.humanizer.humanizer_enabled",
        lambda env=None: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert humanizer_block(env={}) == ""


def test_block_stays_short():
    """It rides in front of every request — keep it under ~250 words."""
    words = len(_BLOCK.split())
    assert words < 250, f"style block grew to {words} words"


def test_block_states_protection_before_style():
    """Protection outranks style: the never-edit rule must be present and explicit."""
    lowered = _BLOCK.lower()
    assert "never edit" in lowered
    assert "quotation" in lowered or "quote" in lowered
    assert "conclusion" in lowered


def test_block_names_the_top_tells():
    """The five fixed-on-sight tells are the point of the block."""
    lowered = _BLOCK.lower()
    for tell in ("not x but y", "chatbot residue", "triad", "staged run-up"):
        assert tell in lowered, f"missing tell: {tell}"


def test_block_asks_for_voice_not_just_cleanliness():
    """Stripping tells is half the job; the block must ask for a position too."""
    lowered = _BLOCK.lower()
    assert "voice" in lowered or "react to it" in lowered


def test_block_ends_on_a_fact_not_a_verdict():
    assert "last concrete fact" in _BLOCK.lower()


def test_wrapper_matches_spice_call_shape():
    assert humanizer_rules_for_prompt() == _BLOCK
    assert humanizer_rules_for_prompt.__doc__


def test_off_values_are_all_lowercase_comparables():
    """Gate comparison lowercases the input; the set must not hold uppercase."""
    assert all(v == v.lower() for v in _OFF_VALUES)