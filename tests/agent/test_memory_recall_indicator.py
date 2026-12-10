"""MemoryManager.describe_recall — the deterministic recall indicator.

When auto-recall injects memory, Hermes surfaces a model-independent
"🧠 <provider> — recalled N memories" status line so the user SEES memory
working regardless of whether the model chooses to mention it. These tests
lock the formatting (singular/plural/generic) and the aggregation across
providers, all deterministically (no LLM, no network).
"""
from typing import Optional

from agent.memory_manager import MemoryManager
from agent.memory_provider import MemoryProvider, RecallStatus


class _FakeProvider(MemoryProvider):
    """Provider with a settable recall_status for indicator tests."""

    def __init__(self, name: str, status: Optional[RecallStatus], *, raises: bool = False):
        self._name = name
        self._status = status
        self._raises = raises

    @property
    def name(self) -> str:
        return self._name

    def is_available(self) -> bool:
        return True

    def initialize(self, session_id: str = "", **kwargs) -> None:
        pass

    def get_tool_schemas(self):
        return []

    def handle_tool_call(self, tool_name, args, **kwargs) -> str:
        return ""

    def recall_status(self) -> Optional[RecallStatus]:
        if self._raises:
            raise RuntimeError("boom")
        return self._status


class _UpdateFakeProvider(_FakeProvider):
    """Provider with a settable update_status for update-indicator tests."""

    def __init__(self, name: str, status: Optional[RecallStatus], *, raises: bool = False):
        super().__init__(name, None, raises=raises)
        self._update_status = status

    def update_status(self) -> Optional[RecallStatus]:
        if self._raises:
            raise RuntimeError("boom")
        return self._update_status


def test_no_status_returns_empty_string():
    mgr = MemoryManager()
    mgr.add_provider(_FakeProvider("hindsight", None))
    assert mgr.describe_recall() == ""


def test_aggregates_multiple_providers():
    # builtin is always accepted first; a second external is rejected, so use
    # builtin + one external to exercise the join path.
    mgr = MemoryManager()
    mgr.add_provider(_FakeProvider("builtin", RecallStatus("Notes", 2)))
    mgr.add_provider(_FakeProvider("hindsight", RecallStatus("Hindsight", 5)))
    result = mgr.describe_recall()
    assert "Notes" in result and "2" in result
    assert "Hindsight" in result and "5" in result


def test_failing_provider_is_skipped_not_fatal():
    mgr = MemoryManager()
    mgr.add_provider(_FakeProvider("builtin", None, raises=True))
    mgr.add_provider(_FakeProvider("hindsight", RecallStatus("Hindsight", 1)))
    # The raising provider is swallowed; the healthy one still surfaces.
    assert "Hindsight" in mgr.describe_recall()


def test_describe_updates_empty_by_default():
    # Base-class update_status() returns None -> no indicator line.
    mgr = MemoryManager()
    mgr.add_provider(_FakeProvider("builtin", None))
    assert mgr.describe_updates() == ""


def test_describe_updates_formats_singular_plural():
    mgr = MemoryManager()
    mgr.add_provider(_UpdateFakeProvider("builtin", RecallStatus("Loom", 1, glyph="✏️")))
    assert mgr.describe_updates() == "✏️ Loom — updated 1 memory"
    mgr2 = MemoryManager()
    mgr2.add_provider(_UpdateFakeProvider("builtin", RecallStatus("Loom", 3, glyph="✏️")))
    assert mgr2.describe_updates() == "✏️ Loom — updated 3 memories"


def test_describe_updates_failing_provider_skipped():
    mgr = MemoryManager()
    mgr.add_provider(_UpdateFakeProvider("builtin", None, raises=True))
    mgr.add_provider(_UpdateFakeProvider("hindsight", RecallStatus("Hindsight", 2, glyph="✏️")))
    # The raising provider is swallowed; the healthy one still surfaces.
    assert "Hindsight" in mgr.describe_updates() and "2" in mgr.describe_updates()
