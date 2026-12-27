"""Computer use is look-only by default; control tools need an explicit switch."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

cu = pytest.importorskip("agents.computer_use_tools")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("AIFORGE_ALLOW_COMPUTER_USE", raising=False)
    monkeypatch.delenv("AIFORGE_ALLOWED_APPS", raising=False)


def _answer(monkeypatch, answer):
    """The user's answer in the approval dialog; returns the actions that reached the machine."""
    done = []
    monkeypatch.setattr(cu.pyautogui, "confirm", lambda *a, **k: answer() if callable(answer) else answer)
    monkeypatch.setattr(cu.pyautogui, "click", lambda **k: done.append("click"))
    monkeypatch.setattr(cu.pyautogui, "write", lambda *a, **k: done.append("write"))
    monkeypatch.setattr(cu.os, "startfile", lambda *a: done.append("open"), raising=False)
    monkeypatch.setattr(cu.subprocess, "Popen", lambda *a, **k: done.append("open"))
    return done


def _act():
    return [
        cu.computer_click.invoke({"x": 1, "y": 2}),
        cu.computer_type_text.invoke({"text": "hola"}),
        cu.computer_open_app.invoke({"app_name": "notepad"}),
    ]


def _names(tools):
    return {t.name for t in tools}


def test_read_only_by_default():
    assert _names(cu.get_computer_use_tools()) == {"computer_screenshot", "computer_find_element"}


def test_control_tools_with_explicit_switch(monkeypatch):
    monkeypatch.setenv("AIFORGE_ALLOW_COMPUTER_USE", "1")
    assert {"computer_click", "computer_type_text", "computer_open_app"} <= _names(cu.get_computer_use_tools())


@pytest.mark.parametrize("app", [
    "cmd", "powershell", "C:/Windows/System32/cmd.exe", "notepad & del /q *", "calc; rm -rf ~", "../notepad",
])
def test_open_app_refuses_unlisted_or_commands(monkeypatch, app):
    launched = []
    monkeypatch.setattr(cu.os, "startfile", lambda *a: launched.append(a), raising=False)
    monkeypatch.setattr(cu.subprocess, "Popen", lambda *a, **k: launched.append(a))
    assert cu.computer_open_app.invoke({"app_name": app}).startswith("⛔")
    assert launched == []


def test_open_app_allows_listed(monkeypatch):
    launched = _answer(monkeypatch, cu.APPROVE)
    assert cu.computer_open_app.invoke({"app_name": "Notepad"}).startswith("Lanzado")
    assert len(launched) == 1


def test_approved_actions_run(monkeypatch):
    done = _answer(monkeypatch, cu.APPROVE)
    _act()
    assert done == ["click", "write", "open"]


def _no_desktop():
    raise RuntimeError("no display")


@pytest.mark.parametrize("answer", ["No permitir", None, _no_desktop])
def test_nothing_runs_without_approval(monkeypatch, answer):
    done = _answer(monkeypatch, answer)
    assert _act() == [cu.REFUSED] * 3
    assert done == []


def test_a_late_approval_does_not_count(monkeypatch):
    done = _answer(monkeypatch, cu.APPROVE)
    monkeypatch.setattr(cu, "APPROVAL_TTL_S", -1)
    assert _act() == [cu.REFUSED] * 3
    assert done == []
