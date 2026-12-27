"""An orchestrator tool runs a real sub-agent (the AgentBase interface) with a scripted model."""

from __future__ import annotations

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from agents import file_agent
from agents.orchestrator import build_orchestrator_tools


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_orchestrator_subagents(monkeypatch, tmp_path):
    (tmp_path / "nota.txt").write_text("hola", encoding="utf-8")
    call = {"name": "file_read_file", "args": {"path": str(tmp_path / "nota.txt")}, "id": "1"}
    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[call]), AIMessage(content="La nota dice hola.")])
    monkeypatch.setenv("AIFORGE_FILE_ROOTS", str(tmp_path))
    monkeypatch.setattr(file_agent, "get_llm", lambda **kwargs: model)
    agent = file_agent.FileAgent()
    monkeypatch.setattr(file_agent, "get_file_agent", lambda: agent)

    tools = {tool.name: tool for tool in build_orchestrator_tools()}
    assert tools["orchestrator_consult_file_agent"].invoke({"task": "lee nota.txt"}) == "La nota dice hola."
