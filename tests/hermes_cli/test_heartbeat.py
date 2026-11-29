"""Tests for /heartbeat (hermes_cli/heartbeat.py)."""

import threading
import time

import pytest

from hermes_cli.heartbeat import (
    HeartbeatManager,
    HeartbeatState,
    MIN_INTERVAL_SECONDS,
    format_interval,
    load_heartbeat,
    migrate_heartbeat_to_session,
    parse_interval,
    save_heartbeat,
)


# ──────────────────────────────────────────────────────────────────────
# interval parsing
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,expected",
    [
        ("10m", 600),
        ("every 10m", 600),
        ("2h", 7200),
        ("every 2 hours", 7200),
        ("1d", 86400),
        ("90 minutes", 5400),
        ("600s", 600),
    ],
)
def test_parse_interval_valid(text, expected):
    assert parse_interval(text) == expected


@pytest.mark.parametrize("text", ["", "banana", "check CI", "every", "m10"])
def test_parse_interval_not_an_interval(text):
    assert parse_interval(text) is None


def test_parse_interval_too_small_is_rejected():
    assert parse_interval("5s") == -1
    assert parse_interval("30s") == -1
    # Exactly the floor is allowed.
    assert parse_interval(f"{MIN_INTERVAL_SECONDS}s") == MIN_INTERVAL_SECONDS


def test_format_interval():
    assert format_interval(600) == "10m"
    assert format_interval(7200) == "2h"
    assert format_interval(86400) == "1d"
    assert format_interval(90) == "90s"


# ──────────────────────────────────────────────────────────────────────
# state + due logic
# ──────────────────────────────────────────────────────────────────────


def test_state_roundtrip():
    s = HeartbeatState(prompt="check CI", interval_seconds=600, created_at=time.time())
    loaded = HeartbeatState.from_json(s.to_json())
    assert loaded.prompt == "check CI"
    assert loaded.interval_seconds == 600
    assert loaded.status == "active"


def test_is_due_anchors_on_created_then_last_fired():
    now = time.time()
    s = HeartbeatState(prompt="p", interval_seconds=600, created_at=now)
    assert s.is_due(now + 1) is False
    assert s.is_due(now + 601) is True
    s.last_fired_at = now + 601
    assert s.is_due(now + 700) is False
    assert s.is_due(now + 1300) is True


def test_paused_never_due():
    now = time.time()
    s = HeartbeatState(prompt="p", interval_seconds=60, created_at=now - 3600, status="paused")
    assert s.is_due(now) is False


def test_render_prompt_contains_instruction_and_interval():
    s = HeartbeatState(prompt="check the deploy", interval_seconds=600)
    rendered = s.render_prompt()
    assert "check the deploy" in rendered
    assert "10m" in rendered


# ──────────────────────────────────────────────────────────────────────
# manager
# ──────────────────────────────────────────────────────────────────────


def test_manager_set_pause_resume_clear():
    mgr = HeartbeatManager(session_id="hb-lifecycle-sid")
    state = mgr.set("watch CI", 600)
    assert state.status == "active"
    assert mgr.is_active()

    mgr.pause()
    assert not mgr.is_active()
    assert mgr.has_heartbeat()

    mgr.resume()
    assert mgr.is_active()

    assert mgr.clear() is True
    assert not mgr.has_heartbeat()
    # Cleared rows don't resurrect on reload.
    assert load_heartbeat("hb-lifecycle-sid") is None


def test_manager_rejects_bad_input():
    mgr = HeartbeatManager(session_id="hb-bad-sid")
    with pytest.raises(ValueError):
        mgr.set("", 600)
    with pytest.raises(ValueError):
        mgr.set("ok", 5)


def test_manager_persists_across_instances():
    mgr = HeartbeatManager(session_id="hb-persist-sid")
    mgr.set("persisted prompt", 600)
    again = HeartbeatManager(session_id="hb-persist-sid")
    assert again.has_heartbeat()
    assert again.state.prompt == "persisted prompt"


def test_due_prompt_fires_once_and_reanchors():
    mgr = HeartbeatManager(session_id="hb-due-sid")
    mgr.set("tick", 600)
    # Not due immediately after set.
    assert mgr.due_prompt() is None
    # Force due by rewinding the anchor.
    mgr.state.created_at = time.time() - 700
    prompt = mgr.due_prompt()
    assert prompt is not None and "tick" in prompt
    assert mgr.state.fire_count == 1
    # Immediately after firing it re-anchors — not due again.
    assert mgr.due_prompt() is None


@pytest.mark.parametrize("stop,stored", [("clear", None), ("pause", "paused")])
def test_a_stale_manager_does_not_fire_a_heartbeat_stopped_since(stop, stored):
    mgr = HeartbeatManager(session_id=f"hb-stale-{stop}")
    mgr.set("tick", 600).created_at = time.time() - 700  # due in this manager's snapshot
    getattr(HeartbeatManager(session_id=f"hb-stale-{stop}"), stop)()  # another driver stops it
    assert mgr.due_prompt() is None
    state = load_heartbeat(f"hb-stale-{stop}")
    assert (state.status if state else None) == stored


@pytest.mark.parametrize("stop,stored", [("clear", None), ("pause", "paused")])
def test_a_heartbeat_stopped_during_a_claim_stays_stopped(stop, stored, monkeypatch):
    from hermes_cli import heartbeat
    sid = f"hb-race-{stop}"
    mgr = HeartbeatManager(session_id=sid)
    mgr.set("tick", 600).created_at = time.time() - 700
    other = HeartbeatManager(session_id=sid)
    reread, release = threading.Event(), threading.Event()

    def load(session_id):  # the claim's compare-and-set reread, held open before its write
        state = load_heartbeat(session_id)
        reread.set()
        release.wait(5)
        return state
    monkeypatch.setattr(heartbeat, "load_heartbeat", load)
    claim = threading.Thread(target=mgr.due_prompt)
    claim.start()
    assert reread.wait(5)
    stopper = threading.Thread(target=getattr(other, stop))
    stopper.start()
    stopper.join(0.2)  # unserialized, the stop lands here, inside the claim
    release.set()
    claim.join(5)
    stopper.join(5)
    state = load_heartbeat(sid)
    assert (state.status if state else None) == stored


def test_missed_ticks_coalesce():
    mgr = HeartbeatManager(session_id="hb-coalesce-sid")
    mgr.set("tick", 600)
    # Simulate 5 missed intervals: exactly ONE fire results.
    mgr.state.created_at = time.time() - 600 * 5 - 10
    assert mgr.due_prompt() is not None
    assert mgr.due_prompt() is None
    assert mgr.state.fire_count == 1


def test_resume_reanchors_instead_of_instant_fire():
    mgr = HeartbeatManager(session_id="hb-resume-sid")
    mgr.set("tick", 600)
    mgr.state.created_at = time.time() - 3600
    mgr.pause()
    mgr.resume()
    assert mgr.due_prompt() is None


# ──────────────────────────────────────────────────────────────────────
# compression migration
# ──────────────────────────────────────────────────────────────────────


def test_migrate_heartbeat_to_session():
    save_heartbeat(
        "hb-parent-sid",
        HeartbeatState(prompt="carry me", interval_seconds=600, created_at=time.time()),
    )
    assert migrate_heartbeat_to_session("hb-parent-sid", "hb-child-sid") is True
    child = load_heartbeat("hb-child-sid")
    assert child is not None and child.prompt == "carry me"
    assert load_heartbeat("hb-parent-sid") is None


def test_migrate_noop_without_source():
    assert migrate_heartbeat_to_session("hb-none-a", "hb-none-b") is False
    assert migrate_heartbeat_to_session("same", "same") is False


# ──────────────────────────────────────────────────────────────────────
# heartbeat upgrades (Sapphire port #4)
# ──────────────────────────────────────────────────────────────────────


def test_heartbeat_state_roundtrip_with_upgrades():
    s = HeartbeatState(
        prompt="check in", interval_seconds=3600, created_at=time.time(),
        chance=50, active_hours=[(9, 17)], max_runs=5, one_shot=False,
    )
    loaded = HeartbeatState.from_json(s.to_json())
    assert loaded.chance == 50
    assert loaded.active_hours == [(9, 17)]
    assert loaded.max_runs == 5
    assert loaded.one_shot is False


def test_heartbeat_max_runs_stops_firing():
    mgr = HeartbeatManager(session_id="hb-maxruns-sid")
    mgr.set("tick", 600, max_runs=2)
    # Fire 1
    mgr.state.created_at = time.time() - 700
    assert mgr.due_prompt() is not None
    assert mgr.state.fire_count == 1
    # Fire 2 (last): rewind the anchor and persist it so the CAS check passes
    mgr.state.last_fired_at = time.time() - 700
    assert mgr.state is not None
    save_heartbeat("hb-maxruns-sid", mgr.state)
    assert mgr.due_prompt() is not None
    assert mgr.state.fire_count == 2
    # Should be auto-cleared after max_runs
    assert load_heartbeat("hb-maxruns-sid") is None


def test_heartbeat_one_shot_auto_clears():
    mgr = HeartbeatManager(session_id="hb-oneshot-sid")
    mgr.set("one time", 600, one_shot=True)
    mgr.state.created_at = time.time() - 700
    prompt = mgr.due_prompt()
    assert prompt is not None
    assert "one time" in prompt
    # Should be auto-cleared after one fire
    assert load_heartbeat("hb-oneshot-sid") is None


def test_heartbeat_chance_deterministic_at_100():
    mgr = HeartbeatManager(session_id="hb-chance100-sid")
    mgr.set("always", 600, chance=100)
    mgr.state.created_at = time.time() - 700
    # With 100% chance, should fire
    assert mgr.due_prompt() is not None


def test_heartbeat_chance_never_at_0():
    mgr = HeartbeatManager(session_id="hb-chance0-sid")
    mgr.set("never", 600, chance=0)
    mgr.state.created_at = time.time() - 700
    # With 0% chance, should never fire
    assert mgr.due_prompt() is None


def test_heartbeat_active_hours_in_window():
    import datetime
    mgr = HeartbeatManager(session_id="hb-hours-sid")
    now = datetime.datetime.now()
    current_hour = now.hour
    # Set window that includes current hour
    mgr.set("in window", 600, active_hours=[(current_hour, (current_hour + 1) % 24)])
    mgr.state.created_at = time.time() - 700
    # Should be due (in window)
    assert mgr.due_prompt() is not None


def test_heartbeat_set_validates_chance():
    mgr = HeartbeatManager(session_id="hb-validate-sid")
    with pytest.raises(ValueError):
        mgr.set("bad", 600, chance=101)
    with pytest.raises(ValueError):
        mgr.set("bad", 600, chance=-1)
    with pytest.raises(ValueError):
        mgr.set("bad", 600, max_runs=-1)
