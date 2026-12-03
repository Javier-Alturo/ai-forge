"""Episodic memory: what happened in each turn, and when.

Semantic memory (MemoryGate) keeps loose facts and preferences without a usable date, so the agent
cannot answer "what did I ask you yesterday?" or "when did I last check git?". Here every finished
turn is logged as one episode (request, agents called, outcome, local time) in its own ChromaDB
collection. Writing needs no model call. Recall turns Spanish time expressions ("ayer", "el martes",
"la semana pasada", "hace 3 días", "el 4 de noviembre") into a date range in code, then ranks the
episodes inside it.

Episodes stay on this machine with the rest of the memory. AIFORGE_EPISODES=0 stops recording.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

from langchain_core.tools import tool

log = logging.getLogger("ai_forge.episodes")

COLLECTION_NAME = "episodes"
MAX_TEXT = 400
_collection: Any = None

WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
_NUMBERS = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7}
_TIME_WORDS = re.compile(
    r"\b(hoy|ayer|anteayer|anoche|esta|este|semana|mes|pasad[oa]|ultim[oa]s?|vez|hace|dias?|semanas?|"
    r"meses|el|la|los|las|de|del|que|en|cuando|fue|" + "|".join(WEEKDAYS + MONTHS + list(_NUMBERS)) + r"|\d+)\b"
)


def episodes_enabled() -> bool:
    return os.environ.get("AIFORGE_EPISODES", "1").strip().lower() not in ("0", "false", "no", "off")


def _plain(text: str) -> str:
    """Lowercase without accents, so 'miércoles' and 'miercoles' match."""
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def _number(word: str) -> int | None:
    return int(word) if word.isdigit() else _NUMBERS.get(word)


def _days(start: date, length: int = 1) -> tuple[datetime, datetime]:
    return datetime.combine(start, time.min), datetime.combine(start + timedelta(days=length), time.min)


def _month(first: date) -> tuple[datetime, datetime]:
    return datetime.combine(first, time.min), datetime.combine((first + timedelta(days=32)).replace(day=1), time.min)


def _months_back(today: date, n: int) -> date:
    first = date(today.year, today.month, 1)
    for _ in range(n):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _relative_day(t: str, today: date):
    for pattern, back in ((r"\banteayer\b", 2), (r"\b(ayer|anoche)\b", 1), (r"\bhoy\b", 0)):
        if re.search(pattern, t):
            return _days(today - timedelta(days=back))
    return None


def _ago(t: str, today: date):
    m = re.search(r"\bhace (\d+|un|una|uno|dos|tres|cuatro|cinco|seis|siete) (dias?|semanas?|mes(?:es)?)\b", t)
    n = _number(m.group(1)) if m else None
    if not n:
        return None
    if m.group(2).startswith("dia"):
        return _days(today - timedelta(days=n))
    if m.group(2).startswith("semana"):
        return _days(today - timedelta(days=7 * n + today.weekday()), 7)
    return _month(_months_back(today, n))


def _week_or_month(t: str, today: date):
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\bsemana pasada\b", t):
        return _days(monday - timedelta(days=7), 7)
    if re.search(r"\besta semana\b", t):
        return _days(monday, today.weekday() + 1)
    if re.search(r"\bmes pasado\b", t):
        return _month(_months_back(today, 1))
    if re.search(r"\beste mes\b", t):
        return datetime.combine(date(today.year, today.month, 1), time.min), datetime.combine(today + timedelta(days=1), time.min)
    return None


def _calendar_date(t: str, today: date):
    m = re.search(r"\b(\d{1,2}) de (" + "|".join(MONTHS) + r")\b", t)
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    try:
        if m:
            month, day = MONTHS.index(m.group(2)) + 1, int(m.group(1))
            return _days(date(today.year if (month, day) <= (today.month, today.day) else today.year - 1, month, day))
        if m_iso:
            return _days(date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))))
    except ValueError:
        return None
    return None


def _weekday(t: str, today: date):
    m = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", t)
    if not m:
        return None
    # "el martes" means the most recent past Tuesday; asked on a Tuesday, it means a week ago.
    return _days(today - timedelta(days=(today.weekday() - WEEKDAYS.index(m.group(1))) % 7 or 7))


def time_range(text: str, now: datetime) -> tuple[datetime, datetime] | None:
    """The local [start, end) range a Spanish time expression points to, or None if there is none."""
    t, today = _plain(text), now.date()
    for parse in (_relative_day, _ago, _week_or_month, _calendar_date, _weekday):
        span = parse(t, today)
        if span:
            return span
    return None


def topic(text: str) -> str:
    """What the question is about once the time words are removed ('' if nothing is left)."""
    words = _TIME_WORDS.sub(" ", _plain(text))
    words = re.sub(r"[^\w\s]", " ", words)
    stop = {"que", "hice", "pedi", "te", "me", "le", "mi", "mis", "yo", "algo", "sobre", "con", "por",
            "para", "a", "y", "o", "un", "una", "lo", "se", "dije", "pregunte", "hiciste", "pasado",
            "ultima", "ultimo", "busque", "consulte", "revise", "cosas", "hicimos", "hablamos", "dia", "use", "corri"}
    return " ".join(w for w in words.split() if w not in stop and len(w) > 2)


def _collection_or_default(collection: Any) -> Any:
    global _collection
    if collection is not None:
        return collection
    if _collection is None:
        from agents.chroma_client import get_chroma_client
        from agents.chroma_memory import _embedding_function

        _collection = get_chroma_client().get_or_create_collection(name=COLLECTION_NAME, embedding_function=_embedding_function())
    return _collection


def record_episode(request: str, answer: str, agents: Iterable[str] = (), status: str = "ok",
                   when: datetime | None = None, collection: Any = None) -> str | None:
    """Store one turn. Returns its id, or None when recording is off or the turn is empty."""
    if not episodes_enabled() or not request.strip():
        return None
    when = when or datetime.now()
    agents = sorted(set(agents))
    episode_id = f"ep_{when:%Y%m%d%H%M%S}_{uuid.uuid4().hex[:6]}"
    document = f"Pedido: {request.strip()[:MAX_TEXT]}\nResultado: {answer.strip()[:MAX_TEXT]}"
    if agents:
        document += f"\nAgentes: {', '.join(agents)}"
    _collection_or_default(collection).add(
        ids=[episode_id], documents=[document],
        metadatas=[{"ts": int(when.timestamp()), "date": when.strftime("%Y-%m-%d"), "weekday": WEEKDAYS[when.weekday()],
                    "agents": ",".join(agents), "status": status}],
    )
    return episode_id


def recall(question: str, now: datetime | None = None, collection: Any = None, n: int = 6) -> list[dict]:
    """Episodes that answer `question`: filtered by its time range, ranked by topic, newest first."""
    now = now or datetime.now()
    coll = _collection_or_default(collection)
    if coll.count() == 0:
        return []
    span = time_range(question, now)
    where = {"$and": [{"ts": {"$gte": int(span[0].timestamp())}}, {"ts": {"$lt": int(span[1].timestamp())}}]} if span else None
    about = topic(question)
    if about:
        res = coll.query(query_texts=[about], n_results=min(n, coll.count()), where=where)
        rows = list(zip(res["documents"][0], res["metadatas"][0]))
        # Nearest neighbours always return something; keep the ones that actually mention the topic.
        mentions = [r for r in rows if any(word in _plain(r[0]) for word in about.split())]
        rows = mentions or rows
    else:
        res = coll.get(where=where) if where else coll.get()
        rows = sorted(zip(res["documents"], res["metadatas"]), key=lambda r: r[1]["ts"], reverse=True)[:n]
    if re.search(r"\bultim[oa]s?\b|\bmas reciente\b", _plain(question)):
        rows.sort(key=lambda r: r[1]["ts"], reverse=True)
    return [{"text": doc, **meta} for doc, meta in rows]


def describe_period(question: str, now: datetime) -> str:
    """The period a question covers, spelled out, so the model never has to work out dates itself."""
    span = time_range(question, now)
    if not span:
        return ""
    first, last = span[0], span[1] - timedelta(days=1)
    name = lambda d: f"{WEEKDAYS[d.weekday()]} {d:%Y-%m-%d}"  # noqa: E731
    days = name(first) if first.date() == last.date() else f"del {name(first)} al {name(last)}"
    return f"Periodo consultado: {days} (hoy es {name(now)})."


def format_episodes(episodes: list[dict], period: str = "") -> str:
    if not episodes:
        return " ".join(filter(None, [period, "No hay episodios registrados en ese periodo."]))
    lines = [period] if period else []
    for ep in episodes:
        when = datetime.fromtimestamp(ep["ts"]).strftime("%Y-%m-%d %H:%M")
        lines.append(f"[{ep['weekday']} {when}] {ep['text']}".replace("\n", " | "))
    return "\n".join(lines)


@tool
def recall_episodes(question: str) -> str:
    """Historial de lo que el usuario pidió y lo que hizo el sistema en sesiones ANTERIORES, con fecha.
    Úsalo cuando el usuario pregunte qué hizo, pidió o consultó antes: "¿qué te pedí ayer?",
    "¿qué hicimos la semana pasada?", "¿cuándo revisé git por última vez?", "¿qué busqué el martes?".
    Pásale la pregunta del usuario tal cual. No es para la conversación actual ni para datos o preferencias."""
    try:
        now = datetime.now()
        return format_episodes(recall(question, now=now), describe_period(question, now))
    except Exception as exc:  # the store may be unavailable: say so instead of failing the turn
        log.exception("Episode recall failed")
        return f"No pude leer el historial de episodios: {type(exc).__name__}."
