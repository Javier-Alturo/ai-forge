"""Ejecución aislada de fragmentos Python via SandboxManager (4 capas de seguridad)."""

from __future__ import annotations

import json
from pathlib import Path

from core.sandbox.sandbox_manager import SandboxManager

_ROOT = Path(__file__).resolve().parent.parent


def _sandbox_config() -> dict:
    """Sección "sandbox" de agents_config.json; vacía (valores por defecto) si no se puede leer."""
    try:
        cfg = json.loads((_ROOT / "agents_config.json").read_text(encoding="utf-8")).get("sandbox", {})
    except (OSError, ValueError):
        return {}
    if "sandbox_workspace" in cfg:
        cfg["sandbox_workspace"] = str(_ROOT / cfg["sandbox_workspace"])
    return cfg


TORCH_MEMORY_MB = 4096  # solo importar PyTorch ya pasa de los 512 MB normales


def run_python_code(code: str, timeout_sec: int = 30, allow_torch: bool = False) -> str:
    """
    Punto de entrada principal para ejecutar código generado por el LLM.
    Pasa por las 4 capas de seguridad del SandboxManager:
      1. AST Validator (sintaxis + llamadas prohibidas)
      2. Import Allowlist
      3. Process Runner (subproceso aislado, entorno limpio)
      4. Resource Governor (memoria, CPU y tamaño de archivo; ver resource_governor.py)

    allow_torch: scripts de entrenamiento; permite importar PyTorch y le da más memoria.

    Returns:
        String con el resultado legible (stdout, stderr, estado).
    """
    code = (code or "").strip()
    if not code:
        return "No se proporcionó código."

    # Uno por llamada: compartirlo mezclaba los timeouts de agentes que corren a la vez.
    cfg = {**_sandbox_config(), "execution_timeout": timeout_sec, "max_cpu_seconds": timeout_sec}
    if allow_torch:
        cfg.update(allow_torch=True, max_memory_mb=TORCH_MEMORY_MB)
    sandbox = SandboxManager(cfg)
    result = sandbox.execute(code, requester_agent="code_agent")

    if result["blocked"]:
        violations = "\n  - ".join(result["violations"])
        return (
            f"[SEGURIDAD] Código bloqueado por SandboxManager.\n"
            f"Violaciones detectadas:\n  - {violations}"
        )

    parts = [f"exit_code={result['returncode']}"]
    if result.get("stdout"):
        parts.append("stdout:\n" + result["stdout"])
    if result.get("stderr"):
        parts.append("stderr:\n" + result["stderr"])

    return "\n\n".join(parts)

