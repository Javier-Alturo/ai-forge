"""Episodic memory: every turn is logged with its date, and recalled by Spanish time expressions."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import orchestrator  # noqa: E402
from agents.memory import episodes  # noqa: E402
from agents.memory.episodes import format_episodes, recall, record_episode, time_range, topic  # noqa: E402

NOW = datetime(2026, 12, 2, 10, 0)  # a Wednesday


def day(text: str) -> tuple[str, str] | None:
    span = time_range(text, NOW)
    return (span[0].strftime("%Y-%m-%d"), span[1].strftime("%Y-%m-%d")) if span else None


@pytest.mark.parametrize(("text", "expected"), [
    ("¿Qué te pedí ayer?", ("2026-12-01", "2026-12-02")),
    ("anoche", ("2026-12-01", "2026-12-02")),
    ("anteayer", ("2026-11-30", "2026-12-01")),
    ("hoy", ("2026-12-02", "2026-12-03")),
    ("hace 3 días", ("2026-11-29", "2026-11-30")),
    ("hace dos semanas", ("2026-11-16", "2026-11-23")),
    ("la semana pasada", ("2026-11-23", "2026-11-30")),
    ("esta semana", ("2026-11-30", "2026-12-03")),
    ("el mes pasado", ("2026-11-01", "2026-12-01")),
    ("el 4 de noviembre", ("2026-11-04", "2026-11-05")),
    ("el 20 de diciembre", ("2025-12-20", "2025-12-21")),  # a future date means last year
    ("2026-11-20", ("2026-11-20", "2026-11-21")),
    ("¿qué busqué el martes?", ("2026-12-01", "2026-12-02")),
    ("¿y el Miércoles?", ("2026-11-25", "2026-11-26")),  # asked on a Wednesday: a week ago
    ("¿cuándo revisé git por última vez?", None),
    ("el 31 de febrero", None),
])
def test_time_range(text, expected):
    assert day(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("¿Qué te pedí ayer?", ""), ("¿cuándo revisé git por última vez?", "git"),
    ("¿qué hice el lunes con el agente de código?", "agente codigo"), ("hace dos semanas", ""),
])
def test_topic_drops_time_words(text, expected):
    assert topic(text) == expected


class FakeCollection:
    """Enough of a Chroma collection for recall: `where` on ts, and 'query' ranks by shared words."""

    def __init__(self):
        self.rows = {}

    def add(self, ids, documents, metadatas):
        for i, d, m in zip(ids, documents, metadatas):
            self.rows[i] = (d, m)

    def count(self):
        return len(self.rows)

    def _match(self, where):
        if not where:
            return list(self.rows.values())
        lo, hi = where["$and"][0]["ts"]["$gte"], where["$and"][1]["ts"]["$lt"]
        return [r for r in self.rows.values() if lo <= r[1]["ts"] < hi]

    def get(self, where=None):
        rows = self._match(where)
        return {"documents": [d for d, _ in rows], "metadatas": [m for _, m in rows]}

    def query(self, query_texts, n_results, where=None):
        words = set(query_texts[0].split())
        rows = sorted(self._match(where), key=lambda r: -len(words & set(episodes._plain(r[0]).split())))[:n_results]
        return {"documents": [[d for d, _ in rows]], "metadatas": [[m for _, m in rows]]}


@pytest.fixture
def log():
    coll = FakeCollection()
    record_episode("Calcula el factorial de 20", "Es 2432902008176640000.", ["code"], when=NOW - timedelta(days=1, hours=2), collection=coll)
    record_episode("¿En qué rama de git estoy?", "Rama feature-login.", ["mcp_agent"], when=NOW - timedelta(days=6), collection=coll)
    record_episode("Busca qué es LangGraph", "Un framework de agentes.", ["web_search"], when=NOW - timedelta(days=9), collection=coll)
    record_episode("Revisa el estado de git", "Working tree limpio.", ["mcp_agent"], when=NOW - timedelta(days=2), collection=coll)
    return coll


def test_recall_by_day(log):
    found = recall("¿Qué te pedí ayer?", now=NOW, collection=log)
    assert [e["agents"] for e in found] == ["code"]
    assert "factorial" in format_episodes(found) and "[martes 2026-12-01" in format_episodes(found)


def test_recall_by_week_returns_only_that_week(log):
    found = recall("¿qué hicimos la semana pasada?", now=NOW, collection=log)
    assert {e["date"] for e in found} == {"2026-11-23", "2026-11-26"}


def test_last_time_is_the_most_recent(log):
    found = recall("¿cuándo revisé git por última vez?", now=NOW, collection=log)
    assert found[0]["date"] == "2026-11-30"


def test_empty_period_says_so(log):
    assert format_episodes(recall("¿qué hice el 4 de noviembre?", now=NOW, collection=log)) == "No hay episodios registrados en ese periodo."


def test_recording_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("AIFORGE_EPISODES", "0")
    coll = FakeCollection()
    assert record_episode("hola", "hola", collection=coll) is None and coll.count() == 0


def test_long_text_is_trimmed_and_agents_deduplicated():
    coll = FakeCollection()
    record_episode("x" * 1000, "y" * 1000, ["code", "code", "web_search"], when=NOW, collection=coll)
    (doc, meta), = coll.rows.values()
    assert len(doc) < 1000 and meta["agents"] == "code,web_search" and meta["weekday"] == "miercoles"


def test_turn_agents_reads_only_the_last_turn():
    msgs = [
        HumanMessage(content="antes"), AIMessage(content="", tool_calls=[{"name": "orchestrator_consult_email_agent", "args": {}, "id": "a"}]),
        ToolMessage(content="x", tool_call_id="a"), AIMessage(content="ok"),
        HumanMessage(content="ahora"), AIMessage(content="", tool_calls=[
            {"name": "orchestrator_consult_code_agent", "args": {}, "id": "b"},
            {"name": "orchestrator_blocked_action", "args": {"tool": "x", "task": ""}, "id": "c"}]),
    ]
    assert orchestrator._turn_agents(msgs) == (["code"], "blocked")


def test_run_turn_records_one_episode_per_task(monkeypatch):
    started = []

    class Graph:
        def invoke(self, state, config=None):
            text = state["messages"][0].content
            return {"messages": [HumanMessage(content=text), AIMessage(content=f"ok {text}")]}

    monkeypatch.setattr(orchestrator, "get_orchestrator_graph", Graph)
    monkeypatch.setattr(orchestrator, "_independent_tasks", lambda text: ["uno", "dos"])
    monkeypatch.setattr(orchestrator, "_start_background", lambda fn, *args: started.append((fn.__name__, args)))
    orchestrator.run_turn("uno y dos")
    episodes_logged = [args for name, args in started if name == "_record_episode"]
    assert episodes_logged == [("uno", "ok uno", [], "ok"), ("dos", "ok dos", [], "ok")]
