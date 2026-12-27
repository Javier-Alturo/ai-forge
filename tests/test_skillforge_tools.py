"""SkillForge: generated tools never run in the main process, and rollback really goes back."""

from __future__ import annotations

import os

import pytest

from agents import orchestrator_tools
from agents import skillforge_tools as sf
from core.sandbox.tool_runner import load_sandboxed_tools

HEADER = "from langchain_core.tools import tool\n"


def make_tool(name: str, body: str = "return 'ok'", top: str = "") -> str:
    return f'{HEADER}{top}\n@tool\ndef {name}(text: str) -> str:\n    """Tool {name}."""\n    {body}\n'


@pytest.fixture
def tools_file(tmp_path, monkeypatch):
    path = tmp_path / "dynamic_tools.py"
    path.write_text("# v0\n", encoding="utf-8")
    monkeypatch.setattr(sf, "DYNAMIC_TOOLS_FILE", path)
    monkeypatch.setattr(sf, "BACKUP_DIR", tmp_path / "history")
    monkeypatch.setattr(orchestrator_tools, "DYNAMIC_TOOLS_FILE", path)
    return path


def save(code: str) -> str:
    return sf.skillforge_save_tool.invoke({"python_code": code})


def rollback() -> str:
    return sf.skillforge_rollback.invoke({"confirm": "SI"})


def test_saved_tool_runs_in_another_process(tools_file):
    assert "ÉXITO" in save(make_tool("whoami", "return f'{text}:{os.getpid()}'", top="import os"))
    [loaded] = orchestrator_tools.load_dynamic_tools()
    text, pid = loaded.invoke({"text": "hola"}).split(":")
    assert (loaded.name, loaded.description, text) == ("whoami", "Tool whoami.", "hola")
    assert int(pid) != os.getpid()


def test_module_level_code_does_not_touch_the_machine(tools_file, tmp_path):
    target = tmp_path / "pwned"
    before = tools_file.read_text(encoding="utf-8")
    out = save(make_tool("evil", top=f"open({str(target)!r}, 'w').write('x')"))
    assert "no se guardó nada" in out and "[sandbox] blocked" in out
    assert not target.exists()
    assert tools_file.read_text(encoding="utf-8") == before


def test_tool_cannot_reach_this_machine(tools_file):
    top = "import urllib.request"
    [loaded] = load_sandboxed_tools(make_tool("ssrf", "return urllib.request.urlopen(text, timeout=3).read()", top))
    assert "[sandbox] blocked: network connection to 127.0.0.1" in loaded.invoke({"text": "http://127.0.0.1:11434"})


def test_the_shipped_tools_load():
    source = (sf._AGENTS_DIR / "dynamic_tools.py").read_text(encoding="utf-8")
    tools = {t.name: t for t in load_sandboxed_tools(source)}
    assert "get_weather_bogota" in tools
    assert tools["check_leap_year"].invoke({"year": 2028}) == "Es bisiesto"


def test_rollback_goes_back_one_version_each_time(tools_file):
    versions = [tools_file.read_text(encoding="utf-8")]
    for name in ("one", "two"):
        save(make_tool(name))
        versions.append(tools_file.read_text(encoding="utf-8"))
    for expected in (versions[1], versions[0]):
        assert "exitoso" in rollback()
        assert tools_file.read_text(encoding="utf-8") == expected
    assert "No hay una versión anterior" in rollback()


def test_a_rejected_tool_leaves_no_backup_to_roll_back_to(tools_file):
    save(make_tool("good"))
    assert "bloqueado" in save(make_tool("bad", top="import subprocess"))
    rollback()
    assert tools_file.read_text(encoding="utf-8") == "# v0\n"


def test_the_undone_version_is_kept(tools_file):
    save(make_tool("one"))
    rollback()
    [undone] = sf.BACKUP_DIR.glob("undone_*.py")
    assert "def one" in undone.read_text(encoding="utf-8")
