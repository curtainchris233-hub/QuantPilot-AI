"""Native Windows Win32 Job Object 0-orphan process guard (ADR-03).

Uses pure Python stdlib ``ctypes`` (zero external dependencies) to bind spawned
compute worker processes to a Win32 Job Object configured with
``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` (``0x2000``).

When the parent process terminates — including hard crash or ``TerminateProcess`` —
the Windows kernel automatically closes the job handle and immediately terminates
every assigned child process with zero orphans.

On non-Windows platforms (``sys.platform != "win32"``), ``WindowsJobObjectGuard``
is a safe, zero-overhead no-op unless an explicit ``kernel32`` mock is injected
for cross-platform unit testing.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import sys
import threading
from typing import Any, Optional, Set

logger = logging.getLogger(__name__)

# Win32 Job Object & Process Access constants
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_JOB_ASSIGN_ACCESS = PROCESS_SET_QUOTA | PROCESS_TERMINATE


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    """Win32 JOBOBJECT_BASIC_LIMIT_INFORMATION structure (winnt.h)."""

    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class IO_COUNTERS(ctypes.Structure):
    """Win32 IO_COUNTERS structure (winnt.h)."""

    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    """Win32 JOBOBJECT_EXTENDED_LIMIT_INFORMATION structure (winnt.h)."""

    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _load_real_kernel32() -> Any:
    """Load kernel32.dll with explicit 64-bit-safe prototypes on Windows."""
    if sys.platform != "win32":
        return None
    win_dll_cls = getattr(ctypes, "WinDLL", None)
    if win_dll_cls is None:
        return None
    k32 = win_dll_cls("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    k32.SetInformationJobObject.restype = ctypes.c_int
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.AssignProcessToJobObject.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    return k32


class WindowsJobObjectGuard:
    """Manages a Win32 Job Object with ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``.

    - On POSIX without an injected ``kernel32``: ``available`` is ``False`` and
      ``assign_pid(pid)`` safely returns ``False`` without touching Win32 APIs.
    - On Windows (or when ``kernel32`` is injected in unit tests): lazily creates
      the job handle, configures ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)``,
      and binds child process PIDs via ``AssignProcessToJobObject``.
    """

    def __init__(
        self,
        *,
        kernel32: Optional[Any] = None,
        name: Optional[str] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._name = name
        self._closed = False
        self._job_handle: Any = None
        self._assigned_pids: Set[int] = set()
        if kernel32 is not None:
            self._kernel32 = kernel32
            self._active = True
        elif sys.platform == "win32":
            self._kernel32 = _load_real_kernel32()
            self._active = self._kernel32 is not None
        else:
            self._kernel32 = None
            self._active = False

    @property
    def available(self) -> bool:
        """Return True when Win32 Job Object APIs are available and guard is open."""
        return bool(self._active and self._kernel32 is not None and not self._closed)

    @property
    def job_handle(self) -> Any:
        """Return the active Win32 Job Object handle, or None if uninitialized/closed."""
        return self._job_handle

    @property
    def assigned_pids(self) -> Set[int]:
        """Return a snapshot copy of child PIDs successfully bound to this job."""
        with self._lock:
            return set(self._assigned_pids)

    def _ensure_job_handle(self) -> Any:
        if not self.available:
            return None
        if self._job_handle:
            return self._job_handle

        k32 = self._kernel32
        h_job = k32.CreateJobObjectW(None, self._name)
        if not h_job:
            logger.warning("CreateJobObjectW failed (handle=%r)", h_job)
            return None

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(
            h_job,
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            logger.warning("SetInformationJobObject(KILL_ON_JOB_CLOSE) failed")
            try:
                k32.CloseHandle(h_job)
            except Exception:
                pass
            return None

        self._job_handle = h_job
        return h_job

    def assign_pid(self, pid: int) -> bool:
        """Assign child process ``pid`` to this Job Object so it dies with the parent."""
        if not self.available:
            return False
        target_pid = int(pid)
        if target_pid <= 0:
            return False

        with self._lock:
            if not self.available:
                return False
            h_job = self._ensure_job_handle()
            if not h_job:
                return False

            k32 = self._kernel32
            h_proc = k32.OpenProcess(PROCESS_JOB_ASSIGN_ACCESS, False, target_pid)
            if not h_proc:
                logger.warning("OpenProcess failed for pid=%s", target_pid)
                return False
            try:
                assigned = bool(k32.AssignProcessToJobObject(h_job, h_proc))
                if assigned:
                    self._assigned_pids.add(target_pid)
                else:
                    logger.warning("AssignProcessToJobObject failed for pid=%s", target_pid)
                return assigned
            finally:
                try:
                    k32.CloseHandle(h_proc)
                except Exception:
                    pass

    def close(self) -> None:
        """Close the Win32 Job Object handle (terminating all assigned children on Windows)."""
        with self._lock:
            self._closed = True
            h_job = self._job_handle
            self._job_handle = None
            if h_job and self._kernel32 is not None:
                try:
                    self._kernel32.CloseHandle(h_job)
                except Exception:
                    pass

    def __enter__(self) -> "WindowsJobObjectGuard":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


_PROCESS_JOB_GUARD_LOCK = threading.Lock()
_PROCESS_JOB_GUARD: Optional[WindowsJobObjectGuard] = None


def get_process_job_guard() -> WindowsJobObjectGuard:
    """Return the process-wide ``WindowsJobObjectGuard`` singleton."""
    global _PROCESS_JOB_GUARD
    if _PROCESS_JOB_GUARD is not None:
        return _PROCESS_JOB_GUARD
    with _PROCESS_JOB_GUARD_LOCK:
        if _PROCESS_JOB_GUARD is None:
            guard = WindowsJobObjectGuard()
            _PROCESS_JOB_GUARD = guard
            atexit.register(guard.close)
        return _PROCESS_JOB_GUARD


def assign_child_pid_to_job(pid: int) -> bool:
    """Assign ``pid`` to the process-wide Win32 Job Object guard (no-op on POSIX)."""
    try:
        return get_process_job_guard().assign_pid(pid)
    except Exception as exc:
        logger.debug("WindowsJobObjectGuard.assign_pid(%s) skipped: %s", pid, exc)
        return False


__all__ = [
    "IO_COUNTERS",
    "JOBOBJECT_BASIC_LIMIT_INFORMATION",
    "JOBOBJECT_EXTENDED_LIMIT_INFORMATION",
    "JOB_OBJECT_EXTENDED_LIMIT_INFORMATION",
    "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE",
    "PROCESS_JOB_ASSIGN_ACCESS",
    "PROCESS_SET_QUOTA",
    "PROCESS_TERMINATE",
    "WindowsJobObjectGuard",
    "assign_child_pid_to_job",
    "get_process_job_guard",
]
