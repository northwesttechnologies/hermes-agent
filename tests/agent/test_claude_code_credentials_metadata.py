"""Refreshing a borrowed Claude Code login must keep Claude Code's own metadata.

Regression: ``_write_claude_code_credentials`` rebuilt ``claudeAiOauth`` from the token triple
(+ scopes) only, dropping ``subscriptionType`` / ``rateLimitTier``. After every Hermes-side
refresh, ``claude auth status`` then reported a Pro login as ``subscriptionType: null``
("Claude API account").
"""
import json

from agent import anthropic_credentials as ac


def _seed(tmp_path, monkeypatch, oauth):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / ".credentials.json"
    path.write_text(json.dumps({"claudeAiOauth": oauth, "other": {"keep": 1}}))
    return path


def test_refresh_write_keeps_subscription_metadata(tmp_path, monkeypatch):
    path = _seed(tmp_path, monkeypatch, {
        "accessToken": "old-a", "refreshToken": "old-r", "expiresAt": 1,
        "scopes": ["user:inference"], "subscriptionType": "pro", "rateLimitTier": "default_claude_pro",
    })
    ac._write_claude_code_credentials("new-a", "new-r", 2, spent_refresh_token="old-r")
    data = json.loads(path.read_text())
    oauth = data["claudeAiOauth"]
    assert (oauth["accessToken"], oauth["refreshToken"], oauth["expiresAt"]) == ("new-a", "new-r", 2)
    assert oauth["subscriptionType"] == "pro"
    assert oauth["rateLimitTier"] == "default_claude_pro"
    assert oauth["scopes"] == ["user:inference"]
    assert data["other"] == {"keep": 1}


def test_explicit_scopes_override_stored_scopes(tmp_path, monkeypatch):
    path = _seed(tmp_path, monkeypatch, {
        "accessToken": "a", "refreshToken": "r", "expiresAt": 1, "scopes": ["old"], "subscriptionType": "max",
    })
    ac._write_claude_code_credentials("a2", "r2", 3, scopes=["user:inference", "user:profile"],
                                      spent_refresh_token="r")
    oauth = json.loads(path.read_text())["claudeAiOauth"]
    assert oauth["scopes"] == ["user:inference", "user:profile"]
    assert oauth["subscriptionType"] == "max"


def test_first_write_without_existing_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    ac._write_claude_code_credentials("a", "r", 5, spent_refresh_token="")
    oauth = json.loads((tmp_path / ".credentials.json").read_text())["claudeAiOauth"]
    assert oauth == {"accessToken": "a", "refreshToken": "r", "expiresAt": 5}
