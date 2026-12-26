"""
CAPA 4: Resource Governor — límites de memoria, CPU, procesos y tamaño de archivo.

Los límites se aplican DENTRO del proceso hijo, antes del guard (CAPA 5) y del código generado:
ProcessRunner antepone el texto de build_limits() al script. Así no hay ventana entre crear el
proceso y limitarlo, y no se usa preexec_fn (inseguro cuando el padre tiene hilos).

  Linux / macOS: resource.setrlimit (memoria, CPU, tamaño de archivo).
  Windows:       un Job Object del kernel (memoria, CPU, 1 proceso). No limita tamaño de archivo.

Si un límite no se puede aplicar, el script termina con error antes de ejecutar el código generado.
Excepción: macOS puede rechazar el límite de memoria; ahí se avisa por stderr y se continúa.
La creación de procesos en POSIX la bloquea la CAPA 5 (RLIMIT_NPROC cuenta por usuario, no por proceso).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceLimits:
    max_cpu_seconds: int = 30
    max_memory_mb: int = 512
    max_file_size_mb: int = 50


LIMITS_TEMPLATE = r'''
def _l_posix(cpu_s, mem_b, file_b):
    import resource, sys
    memory = resource.RLIMIT_DATA if sys.platform.startswith("linux") else resource.RLIMIT_AS
    try:
        resource.setrlimit(memory, (mem_b, mem_b))
    except (ValueError, OSError) as e:
        if sys.platform != "darwin":
            raise
        print("[sandbox] memory limit not available: " + str(e), file=sys.stderr)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_b, file_b))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

def _l_windows(cpu_s, mem_b):
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.GetCurrentProcess.restype = w.HANDLE
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    info = Extended()
    info.Basic.PerProcessUserTimeLimit = cpu_s * 10_000_000  # unidades de 100 ns
    info.Basic.ActiveProcessLimit = 1
    info.Basic.LimitFlags = 0x2 | 0x8 | 0x100  # PROCESS_TIME | ACTIVE_PROCESS | PROCESS_MEMORY
    info.ProcessMemoryLimit = mem_b
    job = k.CreateJobObjectW(None, None)
    if (not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            or not k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        raise ctypes.WinError(ctypes.get_last_error())

def _l_apply(cpu_s, mem_b, file_b):
    import sys
    if sys.platform == "win32":
        _l_windows(cpu_s, mem_b)
    else:
        _l_posix(cpu_s, mem_b, file_b)

_l_apply(__CPU__, __MEM__, __FILE__)
del _l_apply, _l_posix, _l_windows
'''


def build_limits(limits: ResourceLimits) -> str:
    """Código que el proceso hijo ejecuta primero para limitarse a sí mismo."""
    mb = 1024 * 1024
    return (
        LIMITS_TEMPLATE.replace("__CPU__", str(int(limits.max_cpu_seconds)))
        .replace("__MEM__", str(int(limits.max_memory_mb) * mb))
        .replace("__FILE__", str(int(limits.max_file_size_mb) * mb))
    )
