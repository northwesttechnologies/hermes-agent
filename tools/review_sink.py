#!/usr/bin/env python3
"""review_sink — route UNATTENDED background-review memory writes to Loom.

Config key: ``memory.review_sink`` — value ``loom`` enables routing (this module
never sets the key; the user flips it in config.yaml and restarts).

Config-gated by ``memory.review_sink``: when (and only when) that key is set to the
string ``loom`` (case-insensitive), memory writes proposed by UNATTENDED background
reviews (the periodic consolidation forks) are stored into Loom — the local
associative-memory HTTP API — instead of being staged into the pending-approval
queue (``<HERMES_HOME>/pending/memory/<id>.json``).

UNSET (or any value other than ``loom``) => COMPLETELY INERT: every call site falls
straight through to the existing ``approval.write_approval.stage_write`` path, so
behavior is byte-for-byte the old behavior. The key is read at call time from
``config.yaml`` (the same ``load_config``/``cfg_get`` pattern the write-approval
gate uses).

Loom contract — mirrored from the live ``plugins/loom_memory`` provider:
  * base URL ``http://127.0.0.1:8765`` (loopback only; ``LOOM_URL``/``WREN_LOOM_URL``
    env override, exactly like the plugin's ``_env``), ``POST /v1/memories``;
  * ``Authorization: Bearer <token>`` with the token read AT CALL TIME from
    ``LOOM_TOKEN_FILE`` -> ``LOOM_API_TOKEN_FILE`` -> ``$HERMES_HOME/loom/api_token``
    -> ``$XDG_DATA_HOME|~/.local/share /loom/api_token`` (the plugin's resolution
    order); never hardcoded, never logged;
  * body field names exactly the plugin's ``_store_body``: ``content`` +
    ``session_id`` always, plus ``type`` / ``tags`` (truthy-filtered) / ``source``
    only when set;
  * a ``requests.Session`` with keep-alive; ``ConnectTimeout`` / ``ConnectionError``
    / ``ReadTimeout`` handled like the plugin's ``_request``.

Failure handling — FAIL SAFE: a review's proposed write is never lost:
  * any Loom failure (connection, timeout, HTTP error) SPOOLs the write as one JSON
    line under ``<HERMES_HOME>/pending/review_sink_spool.jsonl`` (0600, flock) and
    ``flush_spool()`` best-effort replays the spool at the start of the next route
    attempt (stops at the first transient failure, drops deterministic non-retryable
    rejects, caps at _SPOOL_MAX entries like the plugin's spool);
  * every public function catches ALL exceptions and returns ``None`` (or a count)
    instead of raising, so a caller always falls back to the old ``stage_write``
    path and a background-review turn never crashes.

Only the two background-review call sites in ``tools/memory_tool.py``
(``_gate_or_stage`` and ``_background_delete_gate``) consult this module, and only
while ``tools.skill_provenance.is_unattended_review()`` is true. Foreground memory
writes and skill writes are untouched.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from hermes_cli.config import load_config, cfg_get
from hermes_constants import get_hermes_home

try:  # module-level guarded import, exactly like the loom_memory plugin
    import requests
except ImportError:  # pragma: no cover - requests ships with the runtime
    requests = None

try:  # fcntl is Unix-only; the spool degrades to best-effort (no lock) without it
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

logger = logging.getLogger(__name__)

# (connect, read) seconds for ONE store attempt. Single attempt by design: the spool
# IS the retry mechanism (flush_spool replays), so a hanging Loom only ever delays a
# background review by one attempt instead of blocking it with retry backoff.
_STORE_TIMEOUT = (3.0, 8.0)

_LOOM_BASE_URL_DEFAULT = "http://127.0.0.1:8765"  # loopback only; never rebind
_SPOOL_MAX = 1000  # entries; oldest dropped beyond this (logged), like the plugin
_SPOOL_FILENAME = "review_sink_spool.jsonl"

_session = None
_session_lock = threading.Lock()
_replay_lock = threading.Lock()


class _SinkError(Exception):
    """Internal: why a Loom store attempt failed. ``status`` is the HTTP status for
    server replies (None for connection-level failures)."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def review_sink_enabled() -> bool:
    """True ONLY when config ``memory.review_sink`` equals the string ``loom``
    (case-insensitive, surrounding whitespace tolerated). Unset, non-string, or any
    other value => False => the feature is completely inert and callers keep the old
    staging path. Fails closed (False) on any config error — same posture as
    ``approval.write_approval.write_approval_enabled``. Read at call time; this
    module never writes the key."""
    try:
        value = cfg_get(load_config(), "memory", "review_sink", default=None)
    except Exception:
        logger.debug("review_sink: config unreadable; sink stays disabled", exc_info=True)
        return False
    return isinstance(value, str) and value.strip().lower() in ("stamnos", "loom")


def _hermes_home() -> Path:
    """Profile-aware Hermes home — the same resolver the pending-approval queue uses
    for ``pending/``, so the spool lands beside the queue it backs up."""
    return Path(get_hermes_home())


def _loom_url() -> str:
    """Loom base URL: ``LOOM_URL``, else the old ``WREN_LOOM_URL`` name, else the
    loopback default — the plugin's ``_env`` resolution. Loopback only; never rebind."""
    val = os.environ.get("STAMNOS_URL")
    if val is None:
        val = os.environ.get("LOOM_URL")
    if val is None:
        val = os.environ.get("WREN_STAMNOS_URL")
    if val is None:
        val = os.environ.get("WREN_LOOM_URL")
    if val is None:
        val = _LOOM_BASE_URL_DEFAULT
    return val.rstrip("/")


def _token_path() -> str:
    """``LOOM_TOKEN_FILE``, else ``LOOM_API_TOKEN_FILE``, else a token in this profile
    (``$HERMES_HOME/loom/api_token``), else Loom's default
    (``$XDG_DATA_HOME|~/.local/share /loom/api_token``) — the plugin's
    ``_default_token_path`` order, re-evaluated at call time."""
    for env in ("STAMNOS_TOKEN_FILE", "STAMNOS_API_TOKEN_FILE",
                "LOOM_TOKEN_FILE", "LOOM_API_TOKEN_FILE"):
        v = os.environ.get(env, "").strip()
        if v:
            return os.path.expanduser(v)
    home = str(_hermes_home())
    for sub in ("stamnos", "loom"):  # stamnos is the current name; loom the pre-rename one
        prof = os.path.join(home, sub, "api_token")
        if os.path.isfile(prof):
            return prof
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    for sub in ("stamnos", "loom"):
        cand = os.path.join(base, sub, "api_token")
        if os.path.isfile(cand):
            return cand
    return os.path.join(base, "stamnos", "api_token")


def _read_token() -> str:
    """The Loom API token, read AT CALL TIME (never cached at import, never hardcoded,
    never logged). Raises ``_SinkError`` when no usable token exists — that counts as a
    Loom failure, so the write gets spooled instead of dropped."""
    path = _token_path()
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            token = fh.read().strip()
    except OSError as e:
        raise _SinkError(f"Loom API token unavailable ({path}): {e}") from e
    if not token:
        raise _SinkError(f"Loom API token file is empty: {path}")
    return token


def _get_session():
    """Lazy keep-alive session, mirroring the plugin's client setup."""
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                if requests is None:
                    raise _SinkError("requests library not installed")
                sess = requests.Session()
                sess.headers.update({"Accept": "application/json"})
                adapter = requests.adapters.HTTPAdapter(
                    pool_connections=2, pool_maxsize=4, max_retries=False)
                sess.mount("http://", adapter)
                _session = sess
    return _session


def _store_body(content: str, type: Optional[str], tags: Optional[list], source: Optional[str],
                session_id: str) -> dict:
    """Field names EXACTLY the loom_memory plugin's ``_store_body``: ``content`` +
    ``session_id`` always; ``type`` / ``tags`` (truthy-filtered) / ``source`` only
    when set."""
    body: dict = {"content": content, "session_id": session_id}
    if type:
        body["type"] = type
    if tags and len(tags) > 0:
        body["tags"] = [t for t in tags if t]
    if source:
        body["source"] = source
    return body


def _loom_store(body: dict) -> None:
    """One ``POST /v1/memories``. Single attempt (the spool is the retry mechanism).
    Raises ``_SinkError`` on ANY failure — connection, timeout, HTTP error, non-JSON
    reply — with the HTTP status attached for server replies. Mirrors the plugin's
    ``_request`` exception handling (ConnectTimeout / ConnectionError / ReadTimeout)."""
    if requests is None:
        raise _SinkError("requests library not installed")
    token = _read_token()
    url = _loom_url() + "/v1/memories"
    try:
        resp = _get_session().post(url, json=body,
                                   headers={"Authorization": f"Bearer {token}"},
                                   timeout=_STORE_TIMEOUT)
    except requests.exceptions.ConnectTimeout as e:
        raise _SinkError(f"connection to {url} timed out: {e}") from e
    except (requests.exceptions.ConnectionError, requests.exceptions.ReadTimeout) as e:
        raise _SinkError(f"{url} unreachable: {e}") from e
    except requests.exceptions.Timeout as e:
        raise _SinkError(f"{url} timed out: {e}") from e
    except Exception as e:  # socket.timeout and anything else unexpected
        raise _SinkError(f"{url} store failed: {e!r}") from e
    try:
        resp_body = resp.json() if len(resp.content) > 0 else {}
    except ValueError:
        resp_body = None
    if resp.ok and resp_body is not None:
        return
    try:
        detail = resp.text[:200]
    except Exception:
        logger.debug("review_sink: Loom error-response detail unavailable", exc_info=True)
        detail = ""
    raise _SinkError(f"Loom store failed (HTTP {resp.status_code}): {detail}",
                     status=resp.status_code)


def _spool_path() -> Path:
    return _hermes_home() / "pending" / _SPOOL_FILENAME


def _spool_open_locked(mode: str):
    """Open the spool 0600 with an exclusive flock (the plugin's ``_Spool`` pattern).
    mode ``a`` appends, ``r`` reads-and-rewrites."""
    path = _spool_path()
    os.makedirs(str(path.parent), exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | (os.O_APPEND if "a" in mode else 0)
    fd = os.open(str(path), flags, 0o600)
    os.fchmod(fd, 0o600)  # guarantee 0600 regardless of umask / pre-existing file
    # utf-8, not utf-8-sig: a BOM would corrupt the appended JSON-lines spool.
    fh = os.fdopen(fd, "r+" if "a" not in mode else "a+", encoding="utf-8")
    if fcntl is not None:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX)
        except OSError:
            pass  # best-effort: proceed without the lock rather than lose the write
    return fh


def _spool_add(body: dict, error: str, origin: str = "") -> bool:
    """Append one spooled write (the plugin's ``_Spool.add`` entry shape). Returns
    True on success; False (logged) on any disk failure — the caller then returns
    None so the write falls back to the old ``stage_write`` path instead of being
    lost."""
    entry = {"op": "store", "payload": body, "at": time.time(), "error": error[:300],
             "id": uuid.uuid4().hex}
    if origin:
        entry["origin"] = origin
    try:
        with _spool_open_locked("a") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except OSError as e:
        logger.error("review_sink: could not spool failed store (%s); the caller will "
                     "fall back to pending-approval staging", e)
        return False


def flush_spool() -> int:
    """Best-effort replay of spooled writes into Loom; called at the start of every
    route attempt. NEVER raises (fail-safe contract). Returns the number of lines
    replayed. Only one replay runs at a time per process (non-blocking lock); the
    flock serialises against other processes. Stops at the first failure Loom could
    still honor later (connection-level, 5xx — the rest of the spool is kept); a
    deterministic reject (4xx, or a malformed 2xx) is dropped (logged) so one poisoned
    body cannot block the queue forever. Entries beyond ``_SPOOL_MAX`` drop
    oldest-first (logged), like the plugin's spool."""
    if not _replay_lock.acquire(blocking=False):
        return 0
    replayed = 0
    try:
        path = _spool_path()
        if not path.is_file():
            return 0
        try:
            fh = _spool_open_locked("r")
        except OSError:
            return 0
        with fh:
            fh.seek(0)
            lines = [l for l in fh.read().splitlines() if l.strip()]
            if not lines:
                return 0
            if len(lines) > _SPOOL_MAX:
                logger.error("review_sink: spool over %d entries; dropping %d oldest",
                             _SPOOL_MAX, len(lines) - _SPOOL_MAX)
                lines = lines[-_SPOOL_MAX:]
            keep: list = []
            for i, line in enumerate(lines):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue  # corrupt line: drop
                if (not isinstance(e, dict) or e.get("op") != "store"
                        or not isinstance(e.get("payload"), dict)):
                    continue
                try:
                    _loom_store(e["payload"])
                    replayed += 1
                except _SinkError as err:
                    # Keep for later only what Loom might still accept: connection
                    # failures (status None) and 5xx. Everything else is dropped
                    # (the plugin's `spoolable` semantics, minus error codes).
                    if err.status is None or err.status >= 500:
                        keep = lines[i:]
                        break
                    logger.warning("review_sink: dropping spooled write rejected by "
                                   "Loom (HTTP %s): %s", err.status, err)
                except Exception as err:  # pragma: no cover - _loom_store wraps all
                    logger.warning("review_sink: spool replay error, keeping remainder: %r", err, exc_info=True)
                    keep = lines[i:]
                    break
            fh.seek(0)
            fh.truncate()
            fh.write("".join(l + "\n" for l in keep))
        if replayed:
            logger.warning("review_sink: replayed %d spooled write(s); %d still pending",
                           replayed, len(keep))
        return replayed
    except Exception as e:  # pragma: no cover - flush_spool must never raise
        logger.warning("review_sink: flush_spool failed (ignored): %r", e, exc_info=True)
        return replayed
    finally:
        _replay_lock.release()


def route_background_memory_write(payload: dict, summary: str, origin: str) -> Optional[dict]:
    """Route ONE unattended background-review memory write to Loom.

    Returns a result dict when the sink handled the write:
      * Loom stored it -> ``{"success": True, "routed_to_loom": True, "message": ...}``
      * Loom failed and the write was spooled for replay ->
        ``{"success": True, "routed_to_loom": False, "spooled": True, "message": ...}``
    Returns None — meaning "handle this the old way" — when the sink is disabled, or
    when anything inside the sink failed (including a spool failure), so the caller
    MUST fall through to ``approval.write_approval.stage_write`` and the write is
    never lost. NEVER raises.

    ``origin`` is recorded in the spool entry for traceability; the Loom body uses
    only the plugin's ``_store_body`` field names.
    """
    try:
        if not review_sink_enabled():
            return None
        # Best-effort drain of any backlog before this attempt; never raises.
        flush_spool()
        content = (f"[background review proposal, memory] {summary}\n"
                   f"{json.dumps(payload, ensure_ascii=False)}")
        body = _store_body(content, "observation",
                           ["background_review", "memory", "review_sink"], None, "")
        try:
            _loom_store(body)
        except _SinkError as err:
            logger.warning("review_sink: Loom store failed (%s); spooling for replay", err)
            if _spool_add(body, str(err), origin):
                return {"success": True, "routed_to_loom": False, "spooled": True,
                        "message": ("Stamnos is unreachable; the background-review memory "
                                    "write was spooled and will be replayed to Stamnos "
                                    "automatically.")}
            return None  # spool failed too -> caller stages (old path); write preserved
        return {"success": True, "routed_to_loom": True,
                "message": ("Background-review memory write routed to Stamnos "
                            "(memory.review_sink is on).")}
    except Exception:
        logger.warning("review_sink: unexpected error; falling back to the old "
                       "stage_write path", exc_info=True)
        return None
