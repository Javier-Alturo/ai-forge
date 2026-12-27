"""Orchestrator tool table: names are unique and match the prompt."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_tool_table_names_are_unique_and_stable():
    from agents.orchestrator_tools import SUBAGENTS, tool_name

    names = [tool_name(agent) for agent, _, _ in SUBAGENTS]
    assert len(names) == len(set(names))
    assert "orchestrator_consult_mcp_agent" in names
    assert "orchestrator_consult_web_search_agent" in names


def test_subagent_tools_describe_themselves():
    """The prompt does not list the tools, so each schema must say what its tool is for."""
    from agents.orchestrator import ORCH_PROMPT
    from agents.orchestrator_tools import SUBAGENTS, tool_name

    assert all(description.strip() for _, _, description in SUBAGENTS)
    # Each one says when to use the tool, in the user's words.
    assert [a for a, _, description in SUBAGENTS if "Úsalo" not in description] == []
    assert [tool_name(a) for a, _, _ in SUBAGENTS if tool_name(a) in ORCH_PROMPT] == []


def _aborting_graph(monkeypatch):
    from ollama import ResponseError

    from agents import orchestrator

    class Graph:
        def invoke(self, *_, **__):
            raise ResponseError("prediction aborted, token repeat limit reached")

        async def astream(self, *_, **__):
            raise ResponseError("prediction aborted, token repeat limit reached")
            yield  # makes this an async generator

    monkeypatch.setattr(orchestrator, "get_orchestrator_graph", Graph)
    monkeypatch.setattr(orchestrator, "_start_background", lambda *_: None)
    return orchestrator


def test_run_turn_survives_ollama_abort(monkeypatch):
    orchestrator = _aborting_graph(monkeypatch)
    assert orchestrator.run_turn("hola").content == orchestrator.MODEL_ERROR_MESSAGE


def test_stream_survives_ollama_abort(monkeypatch):
    import asyncio

    orchestrator = _aborting_graph(monkeypatch)

    async def collect():
        return [chunk async for chunk in orchestrator.arun_turn_stream("hola")]

    assert orchestrator.MODEL_ERROR_MESSAGE in "".join(asyncio.run(collect()))


def test_reminder_daemon_can_be_disabled(monkeypatch):
    import sys as _sys
    import types

    from agents import orchestrator_tools

    started = []
    fake = types.SimpleNamespace(start_reminder_daemon=lambda: started.append(True))
    monkeypatch.setitem(_sys.modules, "agents.reminder_agent", fake)
    monkeypatch.setenv("AIFORGE_DISABLE_REMINDERS", "1")
    orchestrator_tools._start_reminder_daemon()
    assert started == []
    monkeypatch.delenv("AIFORGE_DISABLE_REMINDERS")
    orchestrator_tools._start_reminder_daemon()
    assert started == [True]


def test_stream_yields_only_the_orchestrators_own_text(monkeypatch):
    import asyncio

    from langchain_core.messages import AIMessageChunk, ToolMessage

    from agents import orchestrator

    class Graph:
        async def astream(self, *_, **__):
            yield AIMessageChunk(content="código interno"), {"subagent": "code"}
            yield ToolMessage(content="resultado crudo", tool_call_id="c1"), {}
            yield AIMessageChunk(content="Respuesta "), {}
            yield AIMessageChunk(content="final."), {}

    monkeypatch.setattr(orchestrator, "get_orchestrator_graph", Graph)
    monkeypatch.setattr(orchestrator, "_start_background", lambda *_: None)

    async def collect():
        return [chunk async for chunk in orchestrator.arun_turn_stream("hola")]

    assert "".join(asyncio.run(collect())) == "Respuesta final."



def test_a_failing_tool_does_not_lose_the_answer(monkeypatch):
    """The real graph: the tool raises, the model is told, and the turn still ends with an answer."""
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool

    from agents import orchestrator

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    class Router:
        def get_model(self, **kwargs):
            call = AIMessage(content="", tool_calls=[{"name": "broken", "args": {}, "id": "1"}])
            return Model(responses=[call, AIMessage(content="No pude leer tus notas.")]), None

    @tool
    def broken() -> str:
        """Fails."""
        raise OSError("falta el modelo")

    monkeypatch.setattr(orchestrator, "_ORCHESTRATOR", None)
    monkeypatch.setattr(orchestrator, "build_orchestrator_tools", lambda: [broken])
    monkeypatch.setattr(orchestrator, "get_model_router", Router)
    final = orchestrator.get_orchestrator_graph().invoke(
        {"messages": [("user", "busca en mis notas")]}, config={"configurable": {"thread_id": "broken-tool"}}
    )
    assert "falta el modelo" in final["messages"][-2].content
    assert final["messages"][-1].content == "No pude leer tus notas."


def test_a_failed_agent_marks_its_result_as_an_error(monkeypatch):
    import pytest
    from langchain_core.tools import ToolException

    from agents import orchestrator_tools
    from agents.subagent_runner import FailedRun

    consult = orchestrator_tools._make_consult_tool("email", "unused:unused", "desc")
    monkeypatch.setattr(orchestrator_tools, "invoke_subagent", lambda *a, **k: FailedRun("Error: tardó demasiado"))
    with pytest.raises(ToolException, match="tardó demasiado"):
        consult.invoke({"task": "x"})
