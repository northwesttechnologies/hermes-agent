"""Tests for tools/tool_maker.py - the Tool Maker for runtime tool creation."""

import json
import pytest
from tools.tool_maker import ToolMaker, ToolMakerError


class TestToolMakerValidation:
    def test_validate_syntax_ok(self):
        maker = ToolMaker()
        errors = maker.validate_syntax("def foo(x): return x")
        assert errors == []

    def test_validate_syntax_error(self):
        maker = ToolMaker()
        errors = maker.validate_syntax("def foo(x: return x")
        assert len(errors) == 1
        assert "Syntax error" in errors[0]

    def test_validate_schema_ok(self):
        maker = ToolMaker()
        schema = {
            "type": "object",
            "properties": {
                "x": {"type": "string", "description": "A value"}
            },
            "required": ["x"]
        }
        errors = maker.validate_schema(schema)
        assert errors == []

    def test_validate_schema_missing_type(self):
        maker = ToolMaker()
        errors = maker.validate_schema({"properties": {}})
        assert any("type" in e for e in errors)

    def test_validate_schema_missing_properties(self):
        maker = ToolMaker()
        errors = maker.validate_schema({"type": "object"})
        assert any("properties" in e for e in errors)


class TestToolMakerTestLoad:
    def test_test_load_simple(self):
        maker = ToolMaker()
        code = "def add(a, b): return a + b"
        result = maker.test_load("add", code, {"a": 1, "b": 2})
        assert result["status"] == "ok"
        assert result["result"] == 3

    def test_test_load_with_error(self):
        maker = ToolMaker()
        code = "def add(a, b): return a + c"
        result = maker.test_load("add", code, {"a": 1, "b": 2})
        assert result["status"] == "error"
        assert "c" in result["error"]

    def test_test_load_no_args(self):
        maker = ToolMaker()
        code = "def hello(): return 'world'"
        result = maker.test_load("hello", code)
        assert result["status"] == "ok"
        assert result["result"] == "world"


class TestToolMakerMake:
    def test_make_tool(self):
        from tools.registry import registry as default_registry
        maker = ToolMaker(registry=default_registry)

        # Clean up if exists
        try:
            default_registry.deregister("test_tool_maker")
        except Exception:
            pass

        schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Name to greet"}
            },
            "required": ["name"]
        }
        code = "def test_tool_maker(name: str) -> dict:\n    return {'greeting': 'Hello, ' + name}"

        result = maker.make(
            name="test_tool_maker",
            description="Test tool",
            schema=schema,
            code=code,
            toolset="wren-tools",
            test_args={"name": "World"}
        )

        assert result["status"] == "loaded"
        assert result["name"] == "test_tool_maker"
        assert result["toolset"] == "wren-tools"
        assert result["test_result"] == {"greeting": "Hello, World"}

        # Verify it's registered
        entry = default_registry.get_entry("test_tool_maker")
        assert entry is not None
        assert entry.toolset == "wren-tools"

        # Clean up
        default_registry.deregister("test_tool_maker")

    def test_make_tool_syntax_error(self):
        maker = ToolMaker()
        result = maker.make(
            name="bad_tool",
            description="Bad tool",
            schema={"type": "object", "properties": {}},
            code="def bad_tool(x: return x"
        )
        assert result["status"] == "error"
        assert "Syntax error" in result["error"]

    def test_make_tool_test_error(self):
        maker = ToolMaker()
        result = maker.make(
            name="fail_tool",
            description="Failing tool",
            schema={"type": "object", "properties": {"x": {"type": "string"}}},
            code="def fail_tool(x): return x + 1",
            test_args={"x": "hello"}
        )
        assert result["status"] == "error"
        assert "Test failed" in result["error"]


class TestToolMakerRemove:
    def test_remove_tool(self):
        from tools.registry import registry as default_registry
        maker = ToolMaker(registry=default_registry)

        # Register a tool
        default_registry.register(
            name="tool_to_remove",
            toolset="wren-tools",
            schema={"name": "tool_to_remove", "description": "Test", "parameters": {}},
            handler=lambda: None,
            override=True,
        )

        result = maker.remove("tool_to_remove")
        assert result["status"] == "removed"

        # Verify it's gone
        entry = default_registry.get_entry("tool_to_remove")
        assert entry is None
