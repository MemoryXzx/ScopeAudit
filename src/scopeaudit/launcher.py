"""One clean interpreter per trusted automatic proof. No pytest state crosses runs."""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .facts import Fact
from .gitio import InputError

active: contextvars.ContextVar[Session | None] = contextvars.ContextVar(
    "scopeaudit_launch", default=None
)


class Session:
    """Linux only. The supervisor starts without a project path and never imports it."""

    def __init__(self, mode: str, parallel: bool = False) -> None:
        available = sys.platform == "linux" and hasattr(os, "fork") and not parallel
        if mode not in {"auto", "fresh", "fork"} or (mode == "fork" and not available):
            raise InputError("Fork replay requires Linux and sequential pairs")
        self.enabled = mode != "fresh" and available
        self.proc: subprocess.Popen[bytes] | None = None
        self.temp: TemporaryDirectory[str] | None = None
        self.forks = 0
        self.fallbacks = 0
        self.started = 0

    def close(self, force: bool = False) -> None:
        proc = self.proc
        self.proc = None
        if proc:
            if proc.stdin:
                with contextlib.suppress(OSError):
                    proc.stdin.close()
            if not force:
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    force = True
            if force and sys.platform == "linux":
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            if proc.stdout:
                proc.stdout.close()
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def _read(self, timeout: float) -> bytes:
        p = self.proc
        assert p and p.stdout
        if not select.select([p.stdout], [], [], timeout)[0]:
            self.close(True)
            raise subprocess.TimeoutExpired("scopeaudit worker", timeout)
        msg = p.stdout.readline(32)
        if not msg.endswith(b"\n"):
            raise OSError("Worker unavailable")
        return msg.strip()

    def run(self, root: Path, env: dict[str, str], config: Fact, timeout: float) -> int | None:
        if not self.enabled:
            return None
        finish = time.perf_counter() + timeout

        def remaining() -> float:
            value = finish - time.perf_counter()
            if value <= 0:
                self.close(True)
                raise subprocess.TimeoutExpired("scopeaudit worker", timeout)
            return value

        if self.proc is None:
            try:
                self.temp = TemporaryDirectory(prefix="sa-runner-")
                empty = self.temp.name
                boot = {
                    k: empty
                    if k
                    in {
                        "HOME",
                        "USERPROFILE",
                        "TMP",
                        "TMPDIR",
                        "TEMP",
                        "XDG_CACHE_HOME",
                        "APPDATA",
                        "LOCALAPPDATA",
                    }
                    else v
                    for k, v in env.items()
                }
                self.proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(Path(__file__).with_name("_probe.py").resolve()),
                        "--supervisor",
                        config["deps"],
                    ],
                    cwd=empty,
                    env=boot,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    bufsize=0,
                )
                self.started += 1
                if self._read(remaining()) != b"READY":
                    raise OSError("Worker initialization failed")
            except (OSError, ValueError):
                self.close(True)
                self.enabled = False
                self.fallbacks += 1
                return None
        # Never retry a job after dispatch. A broken channel is inconclusive.
        p = self.proc
        assert p and p.stdin
        try:
            data = memoryview(json.dumps([str(root), env, config]).encode() + b"\n")
            while data:
                if not select.select([], [p.stdin], [], remaining())[1]:
                    self.close(True)
                    raise subprocess.TimeoutExpired("scopeaudit worker", timeout)
                count = p.stdin.write(data[: getattr(select, "PIPE_BUF", 512)])
                if not count:
                    raise OSError("Short write")
                data = data[count:]
            self.forks += 1
            return int(self._read(remaining()))
        except (OSError, ValueError):
            self.close(True)
            self.enabled = False
            return 125

    def report(self) -> Fact:
        return {
            "mode": "fork" if self.forks else "fresh",
            "forks": self.forks,
            "supervisors": self.started,
            "startup_fallbacks": self.fallbacks,
        }
