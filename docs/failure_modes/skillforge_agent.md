# SkillForge Agent — Versionado y Rollback de `dynamic_tools.py`

> Este documento describe el mecanismo de backup automático que protege al sistema
> cuando una herramienta autogenerada corrompe el grafo de LangGraph.

---

## El Problema

`dynamic_tools.py` es el archivo más peligroso del sistema. Se reescribe automáticamente
cada vez que el SkillForge Agent crea una nueva tool. Si la herramienta nueva:
- Tiene un bug que pasa el ASTValidator pero falla en tiempo de importación
- Rompe la firma esperada por LangGraph
- Genera un conflicto de nombres con otras tools

El sistema queda **inoperante** hasta intervención manual del desarrollador.

---

## Solución: probar en el sandbox antes de escribir, y backup de cada versión

El proceso principal nunca importa `dynamic_tools.py`. `core/sandbox/tool_runner.py` lo carga en un
proceso hijo con límites y audit hook, tanto para describir las tools como para ejecutarlas.

```
SkillForge genera código Python
        │
        ▼
1. AST Validator ───── ❌ → se rechaza, no se escribe nada
        │ ✅
        ▼
2. Cargar el archivo completo en el sandbox ── ❌ → se rechaza, no se escribe nada
        │ ✅
        ▼
3. BACKUP de la versión actual (dynamic_tools_history/dynamic_tools_<fecha>.py)
        │
        ▼
4. Escritura atómica de la versión nueva
```

`skillforge_rollback` restaura la última versión distinta de la actual. Cada llamada retrocede una
versión más. La versión deshecha se conserva como `undone_<fecha>.py`.

Tras guardar o hacer rollback hay que reiniciar el Orquestador o el Dashboard.

---

## Tabla de Versiones

| Campo | Valor |
|-------|-------|
| Archivo activo | `agents/dynamic_tools.py` |
| Directorio de backups | `agents/dynamic_tools_history/` |
| Formato de nombre | `dynamic_tools_YYYYMMDD_HHMMSS_microsegundos.py` |
| Máximo de backups | 20 (los más antiguos se purgan automáticamente) |
| Ignorado por Git | ✅ Sí (ver `.gitignore`) |

---

## Comandos de Operación Manual

```bash
# Ver historial de versiones
ls agents/dynamic_tools_history/ -lt

# Rollback manual a una versión específica
cp agents/dynamic_tools_history/dynamic_tools_20260429_183012.py agents/dynamic_tools.py

# Rollback al último backup
cp $(ls agents/dynamic_tools_history/dynamic_tools_*.py -t | head -1) agents/dynamic_tools.py

# Ver qué tools hay actualmente
python -c "from agents.orchestrator_tools import load_dynamic_tools; print([t.name for t in load_dynamic_tools()])"
```

---

## Comportamiento ante cada fallo

| Fallo | Respuesta del SkillForge | El sistema queda operativo? |
|-------|--------------------------|-----------------------------|
| SyntaxError en código generado | Rechazado por ASTValidator. **Nunca** escribe en disco | ✅ Sí |
| Error al cargar en el sandbox | Rechazado. **Nunca** escribe en disco | ✅ Sí |
| Dos tools con el mismo nombre | Se usa la última del archivo | ✅ Sí |
| Backup dir inexistente | Se crea automáticamente (`mkdir -p`) | ✅ Sí |
| Sin backups disponibles | Error descriptivo, **no** rollback | ⚠️ Depende del estado actual |
| dynamic_tools.py corrupto manualmente | Rollback manual desde historial | ✅ Con intervención |

---

## `.gitignore` — Qué se versiona y qué no

```gitignore
# Backups de SkillForge — no versionar (pueden ser cientos)
agents/dynamic_tools_history/

# El archivo activo SÍ se versiona (es parte del estado del sistema)
# agents/dynamic_tools.py  ← NO ignorar
```
