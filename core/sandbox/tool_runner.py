"""
Runs the tools SkillForge writes (agents/dynamic_tools.py) in the sandboxed child process.

That file is written by an LLM, so the main process never imports it. A child process loads it to
describe its tools (name, description, parameters) and again for every call. The orchestrator only
holds proxies that forward the arguments and get text back.

The child has the same limits and audit hook as any generated code, with one difference: it may
reach public internet addresses (a weather tool needs them), but not this machine or the local network.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from langchain_core.tools import BaseTool, StructuredTool

from core.sandbox.process_runner import ProcessRunner

_WORKSPACE = Path(__file__).resolve().parents[2] / "data" / "sandbox_workspace"
_MARK = "AIFORGE_RESULT:"
TOOL_TIMEOUT_S = 30

# `agents` is outside the sandbox, but the header of dynamic_tools.py imports its logger.
_DRIVER = r'''
import json, sys, types
log_stub = types.ModuleType("agents.a2a_log")
log_stub.a2a_log = lambda *args, **kwargs: None
sys.modules["agents"] = types.ModuleType("agents")
sys.modules["agents.a2a_log"] = log_stub
module = types.ModuleType("dynamic_tools")
sys.modules["dynamic_tools"] = module
exec(compile(__SOURCE__, "dynamic_tools.py", "exec"), module.__dict__)
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
tools = {t.name: t for t in vars(module).values() if isinstance(t, BaseTool)}
request = json.loads(__REQUEST__)
if request is None:
    result = [convert_to_openai_tool(t)["function"] for t in tools.values()]
else:
    result = str(tools[request["name"]].invoke(request["args"]))
print("\n" + __MARK__ + json.dumps(result))
'''


class ToolSandboxError(RuntimeError):
    """The generated code failed to load, failed to run, or was stopped by the sandbox."""


def _run(source: str, request: dict | None):
    driver = (
        _DRIVER.replace("__REQUEST__", repr(json.dumps(request)))
        .replace("__MARK__", repr(_MARK))
        .replace("__SOURCE__", repr(source))
    )
    result = ProcessRunner(_WORKSPACE, timeout=TOOL_TIMEOUT_S, allow_internet=True).run(driver)
    last_line = result["stdout"].rsplit("\n", 1)[-1]
    if not result["success"] or not last_line.startswith(_MARK):
        raise ToolSandboxError(result["stderr"][-500:] or "la herramienta terminó sin devolver un resultado")
    return json.loads(last_line[len(_MARK):])


@lru_cache(maxsize=8)
def describe_tools(source: str) -> tuple[dict, ...]:
    """Name, description and JSON-schema parameters of each @tool in `source`."""
    return tuple(_run(source, None))


def call_tool(source: str, name: str, args: dict) -> str:
    return _run(source, {"name": name, "args": args})


def _proxy(source: str, spec: dict) -> BaseTool:
    def run(**kwargs) -> str:
        try:
            return call_tool(source, spec["name"], kwargs)
        except ToolSandboxError as e:
            return f"Error en la herramienta {spec['name']}: {e}"

    schema = spec.get("parameters") or {"type": "object", "properties": {}}
    return StructuredTool(
        name=spec["name"], description=spec.get("description") or spec["name"], args_schema=schema, func=run
    )


def load_sandboxed_tools(source: str) -> list[BaseTool]:
    """Proxies for the tools in `source`. Raises ToolSandboxError if it does not load."""
    return [_proxy(source, spec) for spec in describe_tools(source)] if "@tool" in source else []
