"""Herramientas exclusivas para el SkillForge Agent (auto-programación con backup y rollback).

Nada de lo que escribe el LLM se importa aquí: se prueba en el sandbox (core/sandbox/tool_runner.py)
antes de guardarlo, y solo se guarda si carga bien.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from langchain_core.tools import tool

from agents.a2a_log import a2a_log
from core.sandbox.ast_validator import ASTValidator
from core.sandbox.tool_runner import ToolSandboxError, describe_tools

# Paths
_AGENTS_DIR = Path(__file__).parent
DYNAMIC_TOOLS_FILE = _AGENTS_DIR / "dynamic_tools.py"
BACKUP_DIR = _AGENTS_DIR / "dynamic_tools_history"
MAX_BACKUPS = 20

_validator = ASTValidator()


def _backups() -> list[Path]:
    """Versiones anteriores, de la más vieja a la más nueva (sin las deshechas por un rollback)."""
    return sorted(BACKUP_DIR.glob("dynamic_tools_*.py"))


def _save_copy(prefix: str) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    copy = BACKUP_DIR / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}.py"
    copy.write_bytes(DYNAMIC_TOOLS_FILE.read_bytes())
    return copy


def _write_tools(source: str) -> None:
    """Escritura atómica: si el proceso muere a mitad, queda la versión anterior completa."""
    tmp = DYNAMIC_TOOLS_FILE.with_suffix(".tmp")
    tmp.write_text(source, encoding="utf-8")
    os.replace(tmp, DYNAMIC_TOOLS_FILE)


def _backup_current_tools() -> Path | None:
    """Guarda la versión actual de dynamic_tools.py. Se llama justo antes de reemplazarla."""
    if not DYNAMIC_TOOLS_FILE.exists():
        return None
    backup_path = _save_copy("dynamic_tools")
    for old in _backups()[:-MAX_BACKUPS]:
        old.unlink(missing_ok=True)
    a2a_log("skillforge", "backup", "created", str(backup_path))
    return backup_path


def _strip_markdown(code: str) -> str:
    code = code.strip()
    for fence in ("```python", "```"):
        if code.startswith(fence):
            code = code[len(fence):]
            break
    return code.strip().removesuffix("```").strip()


@tool
def skillforge_save_tool(python_code: str) -> str:
    """
    Guarda el código Python proporcionado en el archivo dynamic_tools.py de forma permanente.
    El código debe contener una o más funciones decoradas con @tool de langchain_core.tools.

    Proceso de seguridad:
    1. Limpia bloques de markdown
    2. Valida con ASTValidator (llamadas e imports prohibidos)
    3. Carga el archivo resultante en el sandbox; si falla, no se escribe nada
    4. Crea backup de la versión actual y escribe la nueva
    """
    a2a_log("skillforge", "system", "save_tool", "Iniciando escritura de nueva herramienta...")

    code = _strip_markdown(python_code)
    if "@tool" not in code:
        return "❌ Error: El código no contiene el decorador @tool. Decora la función principal con @tool de langchain_core.tools."

    validation = _validator.validate(code)
    if not validation.is_safe:
        violations_str = "\n  - ".join(validation.violations)
        a2a_log("skillforge", "ast_validator", "blocked", violations_str)
        return (
            f"❌ Código bloqueado por ASTValidator. Violaciones de seguridad:\n"
            f"  - {violations_str}\n\n"
            f"Por favor, reescribe la herramienta sin esas operaciones."
        )

    try:
        current = DYNAMIC_TOOLS_FILE.read_text(encoding="utf-8") if DYNAMIC_TOOLS_FILE.exists() else ""
        new_source = f"{current}\n\n{code}\n"
        describe_tools(new_source)
        backup_path = _backup_current_tools()
        _write_tools(new_source)
    except ToolSandboxError as e:
        a2a_log("skillforge", "sandbox", "load_failed", str(e))
        return (
            f"❌ La herramienta no carga en el sandbox, así que no se guardó nada.\nError: {e}\n"
            f"Por favor, corrige el código y vuelve a intentarlo."
        )
    except OSError as e:
        return f"❌ Error al escribir en disco: {e}"

    a2a_log("skillforge", "system", "save_success", "Herramienta probada en el sandbox y guardada.")
    return (
        f"✅ ¡ÉXITO! La herramienta se guardó en dynamic_tools.py.\n"
        f"Backup creado en: {backup_path.name if backup_path else 'N/A'}\n"
        f"Reinicia el Orquestador o el Dashboard para usarla. Se ejecutará siempre en el sandbox."
    )


@tool
def skillforge_list_history() -> str:
    """Lista el historial de versiones de dynamic_tools.py con sus timestamps."""
    if not BACKUP_DIR.exists():
        return "No hay historial de backups todavía."

    backups = _backups()[::-1]
    if not backups:
        return "El directorio de historial existe pero está vacío."

    lines = [f"📚 Historial de dynamic_tools.py ({len(backups)} versiones):"]
    for i, b in enumerate(backups[:10]):  # Mostrar las últimas 10
        size = b.stat().st_size
        lines.append(f"  {'→ Más reciente' if i == 0 else f'  [{i+1}]'}: {b.name} ({size} bytes)")

    return "\n".join(lines)


@tool
def skillforge_rollback(confirm: str = "no") -> str:
    """
    Revierte dynamic_tools.py al último backup guardado.
    Requiere confirm='SI' para ejecutar el rollback.
    """
    if confirm.upper() not in ("SI", "SÍ", "YES", "Y"):
        return "⚠️ Para ejecutar el rollback, confirma con confirm='SI'."

    current = DYNAMIC_TOOLS_FILE.read_bytes() if DYNAMIC_TOOLS_FILE.exists() else b""
    # El destino se elige ANTES de copiar la versión actual; si no, se restauraría esa misma copia.
    target = next((b for b in reversed(_backups()) if b.read_bytes() != current), None)
    if target is None:
        return "❌ No hay una versión anterior distinta de la actual para restaurar."
    if DYNAMIC_TOOLS_FILE.exists():
        _save_copy("undone")  # otro prefijo: el siguiente rollback sigue hacia atrás y no vuelve a esta
    os.replace(target, DYNAMIC_TOOLS_FILE)
    a2a_log("skillforge", "backup", "rollback_ok", f"Restaurado desde {target.name}")
    return (
        f"✅ Rollback exitoso: dynamic_tools.py volvió a la versión {target.name}.\n"
        f"Reinicia el Orquestador o el Dashboard para aplicar el cambio."
    )


def get_skillforge_tools():
    return [skillforge_save_tool, skillforge_list_history, skillforge_rollback]
