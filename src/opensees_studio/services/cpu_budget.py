"""How many analysis processes this computer can run at the same time.

OpenSees keeps its model in global state, so cases are solved in parallel by
separate processes, never by threads. This module answers how many: the
**physical** cores (two solvers on the two threads of one core compete for the
same arithmetic units), one of them left for the window and the system, and no
more than fit in the memory that is free now.

Standard library only, no Qt: every probe falls back to a safe answer.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

#: Workers the automatic choice never passes: beyond it memory bandwidth is the limit.
MAX_AUTOMATIC = 16

#: Share of the free memory that the workers together may be expected to use.
MEMORY_SHARE = 0.75


def logical_cores() -> int:
    """Hardware threads this process may use (its affinity where the system tells)."""
    affinity = getattr(os, "sched_getaffinity", None)
    if affinity is not None:
        return max(1, len(affinity(0)))
    return max(1, os.cpu_count() or 1)


def physical_cores() -> int:
    """Physical cores, at most :func:`logical_cores`; the logical count when unknown."""
    logical = logical_cores()
    try:
        if sys.platform.startswith("linux"):
            found = _linux_cores()
        elif sys.platform == "win32":
            found = _windows_cores()
        elif sys.platform == "darwin":
            found = _sysctl("hw.physicalcpu")
        else:
            found = None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        found = None
    return min(found, logical) if found else logical


def _linux_cores() -> int | None:
    """Distinct groups of sibling threads among the CPUs this process may use."""
    groups = set()
    for cpu in os.sched_getaffinity(0):
        path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        groups.add(path.read_text(encoding="ascii").strip())
    return len(groups) or None


def _windows_cores() -> int | None:
    """Processor-core records of ``GetLogicalProcessorInformationEx``."""
    relation_core = 0
    query = ctypes.windll.kernel32.GetLogicalProcessorInformationEx  # type: ignore[attr-defined]
    size = ctypes.c_ulong(0)
    query(relation_core, None, ctypes.byref(size))
    if not size.value:
        return None
    buffer = ctypes.create_string_buffer(size.value)
    if not query(relation_core, buffer, ctypes.byref(size)):
        return None
    # Each record starts with two DWORDs: its relationship and its own size.
    count = offset = 0
    while offset + 8 <= size.value:
        step = int.from_bytes(buffer.raw[offset + 4 : offset + 8], "little")
        if step <= 0:
            return None
        count += 1
        offset += step
    return count or None


def _sysctl(name: str) -> int | None:
    done = subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=5)
    return int(done.stdout.strip()) if done.returncode == 0 else None


def available_memory() -> int | None:
    """Bytes free for new processes, None when the system does not say."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
            return None
        if sys.platform == "win32":
            return _windows_memory()
        if sys.platform == "darwin":
            # No cheap count of what can be reclaimed: take half of what is installed.
            total = _sysctl("hw.memsize")
            return total // 2 if total else None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None
    return None


class _MemoryStatus(ctypes.Structure):
    """``MEMORYSTATUSEX``."""

    _fields_ = (
        ("length", ctypes.c_uint32),
        ("load", ctypes.c_uint32),
        ("total_physical", ctypes.c_uint64),
        ("available_physical", ctypes.c_uint64),
        ("total_page_file", ctypes.c_uint64),
        ("available_page_file", ctypes.c_uint64),
        ("total_virtual", ctypes.c_uint64),
        ("available_virtual", ctypes.c_uint64),
        ("available_extended", ctypes.c_uint64),
    )


def _windows_memory() -> int | None:
    status = _MemoryStatus()
    status.length = ctypes.sizeof(_MemoryStatus)
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.available_physical)


def automatic_workers() -> int:
    """Processes for "automatic": the physical cores less one, two on a dual core."""
    cores = physical_cores()
    if cores <= 2:
        return cores
    return min(cores - 1, MAX_AUTOMATIC)


def requested_workers(setting: int) -> int:
    """What the user's setting asks for: 0 is automatic, never more than the threads."""
    return automatic_workers() if setting <= 0 else min(setting, logical_cores())


def fit_memory(workers: int, bytes_each: int) -> int:
    """``workers`` reduced to those whose estimated memory is free now, at least one."""
    free = available_memory()
    if free is None or bytes_each <= 0:
        return workers
    return max(1, min(workers, int(free * MEMORY_SHARE) // bytes_each))
