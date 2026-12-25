"""Child processes that never outlive the process that started them.

The analysis CLI starts workers, and a worker may start one more process (an
ARPACK case in a fresh interpreter). When the run is cancelled, or the CLI is
killed outright, none of them may stay behind computing for nobody:

* POSIX: each child leads its own process group, which is killed whole;
* Windows: each child joins a *job object* the system closes, killing what is in
  it, when the last handle to it goes, however this process ends.

No Qt.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from typing import Any

_CREATE_NO_WINDOW = 0x08000000


def group_options() -> dict[str, Any]:
    """``subprocess.Popen`` keywords for a child that :class:`ChildGroup` will hold."""
    if sys.platform == "win32":
        return {"creationflags": _CREATE_NO_WINDOW}
    return {"start_new_session": True}


class ChildGroup:
    """The children of one run; :meth:`kill_all` ends them and their own children."""

    def __init__(self) -> None:
        self._children: list[subprocess.Popen[Any]] = []
        self._job: int | None = None
        if sys.platform == "win32":
            self._job = _create_job()

    def add(self, child: subprocess.Popen[Any]) -> None:
        self._children.append(child)
        if sys.platform == "win32" and self._job:
            _assign_to_job(self._job, child)

    def kill_all(self) -> None:
        """Kill every child still alive, with what it started, and wait for them."""
        for child in self._children:
            if child.poll() is None:
                _kill_tree(child)
        for child in self._children:
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=10)


def _kill_tree(child: subprocess.Popen[Any]) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(child.pid, signal.SIGKILL)
            return
    child.kill()


def die_with_group() -> None:
    """In a worker whose parent is gone: end now, with whatever it had started."""
    if sys.platform != "win32" and os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)
    os._exit(1)


if sys.platform == "win32":  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes

    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9

    class _BasicLimits(ctypes.Structure):
        _fields_ = (
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        )

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = (
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        )

    def _kernel32() -> Any:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel32.SetInformationJobObject.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        )
        kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        return kernel32

    def _create_job() -> int | None:
        """A job object that kills its processes when its handle closes, or None."""
        kernel32 = _kernel32()
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(
            job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        return int(job)

    def _assign_to_job(job: int, child: subprocess.Popen[Any]) -> None:
        # Refused only where the system forbids nested jobs; the worker still ends
        # when its command pipe closes.
        _kernel32().AssignProcessToJobObject(job, int(child._handle))  # type: ignore[attr-defined]
