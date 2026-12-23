"""Tests for hermes_cli.spice — random prompt snippets."""

import json
import tempfile
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from hermes_cli.spice import (
    _load_pool,
    load_spice_pool,
    get_spice,
    get_spice_block,
    spice_for_prompt,
    reload_pool,
    get_pool,
    ENV_VAR,
    CONFIG_KEY,
    CONFIG_SECTION,
    _OFF_VALUES,
    _config_enabled,
    spice_enabled,
)


@pytest.fixture(autouse=True)
def isolate_hermes_home(tmp_path, monkeypatch):
    """Point HERMES_HOME at a temp dir so tests don't touch the real one.

    monkeypatch.setattr (not bare assignment) for the module globals: a bare
    assignment leaks ``_USER_POOL_PATH`` and the cached ``_spice_pool`` into
    every later test file that runs in the same process. The leaked pool made
    spice injection order-dependent for the humanizer wiring tests — a fresh
    process never had a cached pool, so they only failed when this file ran
    first.
    """
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    import hermes_cli.spice as spice_mod
    monkeypatch.setattr(
        spice_mod, "_USER_POOL_PATH",
        tmp_path / ".hermes" / "spice" / "spice_pool.json",
    )
    monkeypatch.setattr(spice_mod, "_spice_pool", None)


@pytest.fixture
def sample_pool():
    return {
        "tone": ["Be warm.", "Be direct."],
        "length": ["Use two sentences.", "Use four sentences."],
    }


def test_load_pool_valid(tmp_path):
    pool_file = tmp_path / "pool.json"
    pool = {"tone": ["Be warm."], "length": ["Short."]}
    pool_file.write_text(json.dumps(pool))
    result = _load_pool(pool_file)
    assert result == pool


def test_load_pool_missing_file(tmp_path):
    result = _load_pool(tmp_path / "nonexistent.json")
    assert result is None


def test_load_pool_invalid_json(tmp_path):
    pool_file = tmp_path / "pool.json"
    pool_file.write_text("not json")
    result = _load_pool(pool_file)
    assert result is None


def test_load_pool_filters_comments(tmp_path):
    pool_file = tmp_path / "pool.json"
    pool = {"_comment": "test", "tone": ["Be warm."]}
    pool_file.write_text(json.dumps(pool))
    result = _load_pool(pool_file)
    assert result == {"tone": ["Be warm."]}


def test_get_spice_returns_snippet(sample_pool):
    snippet = get_spice(sample_pool)
    assert snippet is not None
    assert snippet in ["Be warm.", "Be direct.", "Use two sentences.", "Use four sentences."]


def test_get_spice_empty_pool():
    result = get_spice({})
    assert result is None


def test_get_spice_block_formatted(sample_pool):
    block = get_spice_block(sample_pool)
    assert block.startswith("Spice for this turn: ")
    # Block should end with one of the snippet endings
    assert block.endswith(("warm.", "direct.", "sentences."))


def test_get_spice_block_empty_pool():
    assert get_spice_block({}) == ""


def test_spice_for_prompt_uses_module_pool():
    # Should return a non-empty string if the default pool loads
    block = spice_for_prompt()
    # Either it loaded a pool and got a snippet, or no pool is available
    assert isinstance(block, str)


def test_reload_pool():
    pool = reload_pool()
    assert isinstance(pool, dict)


def test_get_pool_returns_dict():
    pool = get_pool()
    assert isinstance(pool, dict)


def test_spice_varies_across_calls():
    """Multiple calls should (usually) return different snippets."""
    pool = {
        "tone": [f"Spice {i}" for i in range(50)]
    }
    results = set(get_spice(pool) for _ in range(20))
    # With 50 options and 20 draws, we should see multiple distinct values
    assert len(results) > 1


# --- gate: env var / spice.enabled --------------------------------------------
# Mirrors tests/agent/test_humanizer.py: the gate defaults on, garbage never
# switches it off, and a broken config read means "undecided", never "off".


@pytest.mark.parametrize("value", ["0", "false", "FALSE", "off", "no", "none", "", "  0  "])
def test_gate_off_values_disable(value):
    assert spice_enabled(env={ENV_VAR: value}) is False


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "maybe", "garbage"])
def test_gate_on_or_unparseable_values_leave_it_on(value):
    """A malformed value must not silently switch spice off."""
    assert spice_enabled(env={ENV_VAR: value}) is True


def test_gate_absent_env_var_defaults_on():
    assert spice_enabled(env={}) is True


def test_gate_env_var_wins_over_config(monkeypatch):
    """Env is the single-session override; it must beat config.yaml either way."""
    monkeypatch.setattr("hermes_cli.spice._config_enabled", lambda: False)
    assert spice_enabled(env={ENV_VAR: "1"}) is True

    monkeypatch.setattr("hermes_cli.spice._config_enabled", lambda: True)
    assert spice_enabled(env={ENV_VAR: "0"}) is False


def test_gate_config_true_enables(monkeypatch):
    monkeypatch.setattr("hermes_cli.spice._config_enabled", lambda: True)
    assert spice_enabled(env={}) is True


def test_gate_config_false_disables(monkeypatch):
    monkeypatch.setattr("hermes_cli.spice._config_enabled", lambda: False)
    assert spice_enabled(env={}) is False


def test_gate_config_absent_defaults_on(monkeypatch):
    monkeypatch.setattr("hermes_cli.spice._config_enabled", lambda: None)
    assert spice_enabled(env={}) is True


def test_gate_config_read_failure_does_not_disable(monkeypatch):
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
    assert spice_enabled(env={}) is True


def test_gate_config_section_shape(monkeypatch):
    """``spice: {enabled: ...}`` is the documented key path."""
    import hermes_cli.spice as mod

    calls = {}

    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {CONFIG_SECTION: {CONFIG_KEY: False}},
    )
    calls["off"] = mod._config_enabled()

    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {CONFIG_SECTION: {CONFIG_KEY: True}},
    )
    calls["on"] = mod._config_enabled()

    # missing section / non-dict section all mean "undecided"
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {})
    calls["no_section"] = mod._config_enabled()
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {CONFIG_SECTION: "not-a-dict"},
    )
    calls["bad_section"] = mod._config_enabled()

    assert calls == {"off": False, "on": True, "no_section": None, "bad_section": None}


def test_off_values_are_all_lowercase_comparables():
    """Gate comparison lowercases the input; the set must not hold uppercase."""
    assert all(v == v.lower() for v in _OFF_VALUES)


# --- the block itself: gate behavior ------------------------------------------


def test_block_is_empty_when_disabled(monkeypatch):
    monkeypatch.setenv(ENV_VAR, "0")
    assert get_spice_block({"tone": ["Be warm."]}) == ""


def test_block_never_raises(monkeypatch):
    """Spice is optional; a failure inside it must not break a turn."""
    monkeypatch.setattr(
        "hermes_cli.spice.spice_enabled",
        lambda env=None: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert get_spice_block({"tone": ["Be warm."]}) == ""
