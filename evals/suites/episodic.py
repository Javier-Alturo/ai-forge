"""Episodic eval: can the agent answer questions about what happened, and when?

A fictional log of past turns is loaded into a temporary ChromaDB and questioned as of a fixed
"now". Three ways of retrieving context are compared, and the same local model answers from each:
  - semantic:      today's memory. Turns stored as plain memories, nearest neighbours, no dates.
  - semantic_date: the same, with the date written into each memory. Shows whether dates alone help.
  - episodic:      agents/memory/episodes.py. Time expressions become a date range in code first.
Dataset: evals/datasets/episodic.jsonl -> {"episode": {...}} lines (the log) and {"question": ...} lines.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from typing import Callable

from langchain_core.messages import HumanMessage, SystemMessage

from agents.memory import episodes
from evals.suites import multi, rag

NOW = datetime(2026, 12, 2, 10, 0)
MODES = ("semantic", "semantic_date", "episodic")
TOP_K = 6
ANSWER_PROMPT = (
    "Eres un asistente. Hoy es {today}. Responde la pregunta del usuario usando SOLO el historial de abajo, "
    "que es lo que el usuario pidió en sesiones anteriores. Si el historial no lo dice, responde que no lo sabes.\n\n"
    "HISTORIAL:\n{context}"
)


def split(items: list[dict]) -> tuple[list[dict], list[dict]]:
    return [i["episode"] for i in items if "episode" in i], [i for i in items if "question" in i]


def build_store(log: list[dict], path: str):
    """One collection per mode, filled from the same log."""
    import chromadb
    from chromadb.config import Settings

    from agents.chroma_memory import _embedding_function

    client = chromadb.PersistentClient(path=path, settings=Settings(anonymized_telemetry=False))
    stores = {mode: client.get_or_create_collection(mode, embedding_function=_embedding_function()) for mode in MODES}
    for n, ep in enumerate(log):
        when = NOW - timedelta(days=ep["days_ago"]) + timedelta(hours=ep["hour"] - NOW.hour)
        plain = f"Usuario: {ep['request']}\nAsistente: {ep['result']}"
        stores["semantic"].add(ids=[f"m{n}"], documents=[plain])
        dated = f"[{episodes.WEEKDAYS[when.weekday()]} {when:%Y-%m-%d}] {plain}"
        stores["semantic_date"].add(ids=[f"m{n}"], documents=[dated])
        episodes.record_episode(ep["request"], ep["result"], ep["agents"], when=when, collection=stores["episodic"])
    return stores


def retrieve(mode: str, store, question: str) -> str:
    if mode == "episodic":
        found = episodes.recall(question, now=NOW, collection=store, n=TOP_K)
        return episodes.format_episodes(found, episodes.describe_period(question, NOW))
    res = store.query(query_texts=[question], n_results=min(TOP_K, store.count()))
    return "\n".join(res["documents"][0])


def answer(llm, question: str, context: str) -> str:
    today = f"{episodes.WEEKDAYS[NOW.weekday()]} {NOW:%Y-%m-%d}"
    messages = [SystemMessage(content=ANSWER_PROMPT.format(today=today, context=context)), HumanMessage(content=question)]
    return str(llm.invoke(messages).content)


def is_correct(item: dict, reply: str) -> bool:
    if item.get("answerable", True):
        return all(multi.has_fact(reply, fact) for fact in item["expected"])
    # The recall tool says so in plain words when a period is empty; the RAG regex does not cover that phrasing.
    return rag.is_abstention(reply) or "no hay episodios" in rag.normalize(reply)


def score(questions: list[dict], replies: dict[str, list[str]]) -> dict:
    result = {"n": len(questions), "by_mode": {}, "failures": {}}
    for mode, answers in replies.items():
        ok = [is_correct(q, a) for q, a in zip(questions, answers)]
        result["by_mode"][mode] = round(sum(ok) / len(ok), 3) if ok else 0.0
        result["failures"][mode] = [
            {"question": q["question"], "answer": a[:200]} for q, a, good in zip(questions, answers, ok) if not good
        ]
    return result


def run(llm, items: list[dict], progress: Callable[[int, int], None] | None = None, stores=None) -> dict:
    log, questions = split(items)
    replies: dict[str, list[str]] = {mode: [] for mode in MODES}
    with tempfile.TemporaryDirectory(prefix="aiforge_episodic_eval_", ignore_cleanup_errors=True) as tmp:
        stores = stores or build_store(log, tmp)
        total, done = len(questions) * len(MODES), 0
        for mode in MODES:
            for q in questions:
                replies[mode].append(answer(llm, q["question"], retrieve(mode, stores[mode], q["question"])))
                done += 1
                if progress:
                    progress(done, total)
    return score(questions, replies)


def summary(result: dict) -> str:
    lines = [f"Episodic recall ({result['n']} questions about a fictional three-week log):"]
    lines += [f"  {mode:<14} {rate:.0%}" for mode, rate in result["by_mode"].items()]
    for mode, failures in result["failures"].items():
        if failures:
            lines += ["", f"Failures ({mode}):"] + [f"  - {f['question'][:60]!r}" for f in failures]
    return "\n".join(lines)
