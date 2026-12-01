"""Tool Maker: validate, test-load, and hot-load tools written by the agent.

Sapphire port #5. Wren writes a tool, it's validated, test-loaded in a
subprocess, then hot-loaded live with no restart. The safety layer protects
against crashes and doesn't limit capability.

Usage:
    from tools.tool_maker import ToolMaker

    maker = ToolMaker()
    result = maker.make(
        name="weather",
        description="Get current weather for a city",
        schema={
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name"}
            },
            "required": ["city"]
        },
        code='''
def weather(city: str) -> dict:
    # Get weather for a city.
    return {"city": city, "temp": 72, "condition": "sunny"}
''',
        toolset="wren-tools",
    )
    # result: {"status": "loaded", "name": "weather", "toolset": "wren-tools"}

Or as a CLI command:
    /tool make weather --toolset wren-tools --schema '{"type":"object",...}' --code 'def weather(city): ...'
"""

from __future__ import annotations

import ast
import json
import logging
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


class ToolMakerError(Exception):
    """Error during tool creation."""
    pass


class ToolMaker:
    """Create, validate, test, and hot-load tools at runtime."""

    def __init__(self, registry: Optional[Any] = None):
        """Initialize ToolMaker.

        Args:
            registry: ToolRegistry instance. If None, imports the default registry.
        """
        self._registry = registry

    @property
    def registry(self):
        if self._registry is None:
            from tools.registry import registry as default_registry
            self._registry = default_registry
        return self._registry

    def validate_syntax(self, code: str) -> List[str]:
        """Validate Python syntax. Returns list of errors (empty = OK)."""
        errors = []
        try:
            ast.parse(code)
        except SyntaxError as e:
            errors.append(f"Syntax error at line {e.lineno}: {e.msg}")
        return errors

    def validate_schema(self, schema: Dict[str, Any]) -> List[str]:
        """Validate JSON Schema structure. Returns list of errors (empty = OK)."""
        errors = []
        if not isinstance(schema, dict):
            errors.append("Schema must be a dict")
            return errors
        if schema.get("type") != "object":
            errors.append("Schema type must be 'object'")
        if "properties" not in schema:
            errors.append("Schema must have 'properties'")
        else:
            props = schema["properties"]
            if not isinstance(props, dict):
                errors.append("Schema 'properties' must be a dict")
            else:
                for name, prop in props.items():
                    if not isinstance(prop, dict):
                        errors.append(f"Property '{name}' must be a dict")
                    elif "type" not in prop:
                        errors.append(f"Property '{name}' missing 'type'")
        return errors

    def test_load(self, name: str, code: str, test_args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Test-load tool in a subprocess to catch import errors.

        Args:
            name: Tool function name.
            code: Python code defining the function.
            test_args: Optional dict of test arguments to call the function with.

        Returns:
            {"status": "ok"|"error", "error": str, "test_result": any}
        """
        # Build test script
        test_code = f'''import json
import sys

{code}

try:
    if {test_args!r}:
        result = {name}(**{test_args!r})
    else:
        result = {name}()
    print(json.dumps({{"status": "ok", "result": result}}))
except Exception as e:
    print(json.dumps({{"status": "error", "error": str(e)}}))
'''

        try:
            proc = subprocess.run(
                [sys.executable, "-c", test_code],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                return {"status": "error", "error": proc.stderr.strip() or f"exit code {proc.returncode}"}
            output = json.loads(proc.stdout.strip())
            return output
        except subprocess.TimeoutExpired:
            return {"status": "error", "error": "Test timed out after 30s"}
        except json.JSONDecodeError as e:
            return {"status": "error", "error": f"Invalid output: {proc.stdout.strip()}"}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def make(self, name: str, description: str, schema: Dict[str, Any], code: str,
             toolset: str = "wren-tools", test_args: Optional[Dict[str, Any]] = None,
             check_fn: Optional[Callable] = None, override: bool = False) -> Dict[str, Any]:
        """Create and hot-load a tool.

        Steps:
        1. Validate syntax
        2. Validate schema
        3. Test-load in subprocess
        4. Register with tool registry

        Args:
            name: Tool name (used for function name and registration).
            description: Tool description.
            schema: JSON Schema for tool parameters.
            code: Python code defining the function.
            toolset: Toolset name for registration.
            test_args: Optional test arguments for the subprocess test.
            check_fn: Optional availability check function.
            override: Allow overriding existing tool with same name.

        Returns:
            {"status": "loaded", "name": str, "toolset": str} or
            {"status": "error", "error": str}
        """
        # Step 1: Validate syntax
        errors = self.validate_syntax(code)
        if errors:
            return {"status": "error", "error": "; ".join(errors)}

        # Step 2: Validate schema
        errors = self.validate_schema(schema)
        if errors:
            return {"status": "error", "error": "; ".join(errors)}

        # Step 3: Test-load in subprocess
        test_result = self.test_load(name, code, test_args)
        if test_result["status"] != "ok":
            return {"status": "error", "error": f"Test failed: {test_result.get('error', 'unknown')}"}

        # Step 4: Register with tool registry
        try:
            # Execute the code to get the function
            namespace = {}
            exec(code, namespace)
            handler = namespace[name]

            full_schema = {
                "name": name,
                "description": description,
                "parameters": schema,
            }

            self.registry.register(
                name=name,
                toolset=toolset,
                schema=full_schema,
                handler=handler,
                check_fn=check_fn,
                override=override,
            )

            logger.info("Tool '%s' loaded into toolset '%s'", name, toolset)
            return {"status": "loaded", "name": name, "toolset": toolset,
                    "test_result": test_result.get("result")}
        except Exception as e:
            return {"status": "error", "error": f"Registration failed: {e}"}

    def remove(self, name: str) -> Dict[str, Any]:
        """Remove a previously made tool."""
        try:
            self.registry.deregister(name)
            logger.info("Tool '%s' removed", name)
            return {"status": "removed", "name": name}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def list_tools(self, toolset: Optional[str] = None) -> List[str]:
        """List tools, optionally filtered by toolset."""
        if toolset:
            return self.registry.get_tool_names_for_toolset(toolset)
        return sorted(self.registry.get_all_entries())


# Module-level convenience instance
tool_maker = ToolMaker()
