"""File agent: directory listing."""

from __future__ import annotations

import pytest

from agents.file_tools import file_list_directory


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("AIFORGE_FILE_ROOTS", str(tmp_path))
    return tmp_path


def test_a_cut_listing_says_so(folder):
    for name in ("a", "b", "c"):
        (folder / name).touch()
    out = file_list_directory.invoke({"path": str(folder), "max_entries": 2})
    assert out == "a\nb\n... (mostrando 2 de 3 entradas)"


def test_a_full_listing_has_no_note(folder):
    (folder / "a").touch()
    assert file_list_directory.invoke({"path": str(folder)}) == "a"
    (folder / "a").unlink()
    assert file_list_directory.invoke({"path": str(folder)}) == "(vacío)"
