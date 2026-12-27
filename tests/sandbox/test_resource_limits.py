"""Layer 4: the limits are applied to the child process, on Linux and on Windows."""

from __future__ import annotations

import sys

import pytest

from core.sandbox.process_runner import ProcessRunner
from core.sandbox.resource_governor import ResourceLimits
from core.sandbox.sandbox_manager import SandboxManager

ALLOCATE_400_MB = "x = bytearray(400 * 1024 * 1024)\nprint(len(x))"


def run(tmp_path, code, **limits):
    return ProcessRunner(tmp_path, timeout=20, limits=ResourceLimits(**limits)).run(code)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS may refuse the memory limit")
def test_memory_limit(tmp_path):
    result = run(tmp_path, ALLOCATE_400_MB, max_memory_mb=200)
    assert not result["success"] and "MemoryError" in result["stderr"]


def test_memory_within_the_limit(tmp_path):
    result = run(tmp_path, ALLOCATE_400_MB, max_memory_mb=800)
    assert result["success"], result["stderr"]


def test_cpu_limit_stops_a_loop_before_the_timeout(tmp_path):
    result = run(tmp_path, "while True: pass", max_cpu_seconds=1)
    assert not result["success"] and "TIMEOUT" not in result["stderr"]


@pytest.mark.skipif(sys.platform == "win32", reason="Job Objects do not limit file size")
def test_file_size_limit(tmp_path):
    result = run(tmp_path, "open('big', 'wb').write(b'x' * 3_000_000)", max_file_size_mb=1)
    assert not result["success"]


def test_sandbox_manager_passes_its_config(tmp_path):
    manager = SandboxManager({"sandbox_workspace": str(tmp_path), "max_memory_mb": 77, "max_cpu_seconds": 5})
    assert (manager.runner.limits.max_memory_mb, manager.runner.limits.max_cpu_seconds) == (77, 5)


def test_sockets_can_be_imported(tmp_path):
    # Windows cannot load Winsock without SYSTEMROOT, and langchain imports it
    result = run(tmp_path, "import socket")
    assert result["success"], result["stderr"]
