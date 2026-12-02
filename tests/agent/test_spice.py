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
)


@pytest.fixture(autouse=True)
def isolate_hermes_home(tmp_path, monkeypatch):
    """Point HERMES_HOME at a temp dir so tests don't touch the real one."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    # Also patch the module-level _USER_POOL_PATH
    import hermes_cli.spice as spice_mod
    spice_mod._USER_POOL_PATH = tmp_path / ".hermes" / "spice" / "spice_pool.json"
    spice_mod._spice_pool = None  # Reset module-level pool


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
