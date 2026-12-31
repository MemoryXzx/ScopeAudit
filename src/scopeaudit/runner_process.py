"""Bounded pytest child execution. Repository code sees stdin only after setup."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _job(child: subprocess.Popen[bytes]) -> Any:
    # The runner waits for JSON before importing any project files. A named
    # shell or traversal of other processes is never needed for cleanup.
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as wt

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = (wt.LPVOID, wt.LPCWSTR)
    api.CreateJobObjectW.restype = wt.HANDLE
    api.AssignProcessToJobObject.argtypes = (wt.HANDLE, wt.HANDLE)
    api.AssignProcessToJobObject.restype = wt.BOOL
    api.TerminateJobObject.argtypes = (wt.HANDLE, wt.UINT)
    api.TerminateJobObject.restype = wt.BOOL
    api.CloseHandle.argtypes = (wt.HANDLE,)
    api.CloseHandle.restype = wt.BOOL
    job = api.CreateJobObjectW(None, None)
    if job:
        if api.AssignProcessToJobObject(job, wt.HANDLE(vars(child)["_handle"])):
            return (api, job)
        api.CloseHandle(job)
    # A restrictive parent job may prohibit nesting. Still bound the runner.
    return None


def run(argv: list[str], root: Path, env: dict[str, str], data: bytes, seconds: float) -> int:
    deadline = time.perf_counter() + seconds
    with subprocess.Popen(
        argv,
        cwd=root,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name == "posix",
    ) as proc:
        job = None
        try:
            job = _job(proc)
            proc.communicate(data, timeout=max(0, deadline - time.perf_counter()))
            return int(proc.returncode)
        except BaseException:
            if sys.platform != "win32" and os.name == "posix":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            elif job:
                api, handle = job
                api.TerminateJobObject(handle, 1)
            proc.kill()
            proc.wait()
            raise
        finally:
            if job:
                api, handle = job
                api.CloseHandle(handle)
