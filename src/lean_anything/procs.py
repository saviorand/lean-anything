"""Long-running helper processes that speak one JSON object per line: the driver that runs the
original and the worker that runs the port. A process that crashes or hangs is killed and
started again on the next request; its answer is never taken as a result."""

from __future__ import annotations

import json
import os
import selectors
import subprocess
import tempfile
import time


class ProcessFailed(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind  # "crash" or "timeout"
        self.detail = detail


class JsonProcess:
    def __init__(self, argv: list[str], *, cwd=None, env=None, name: str = "process",
                 timeout: float = 10.0, ready: bool = False):
        self.argv = [str(a) for a in argv]
        self.cwd = cwd
        self.env = env
        self.name = name
        self.timeout = timeout
        self.expect_ready = ready
        self.proc = None
        self.buf = b""
        self.stderr = None
        self.restarts = 0
        self.greeting = None

    def start(self):
        self.stderr = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            self.argv, cwd=self.cwd, env=self.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
        )
        self.buf = b""
        if self.expect_ready:
            self.greeting = self._read(max(self.timeout, 60.0))

    def stderr_tail(self, n: int = 2000) -> str:
        if self.stderr is None:
            return ""
        try:
            self.stderr.seek(0)
            data = self.stderr.read()
        except (OSError, ValueError):
            return ""
        return data[-n:].decode("utf-8", "replace")

    def _read(self, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        sel = selectors.DefaultSelector()
        sel.register(fd, selectors.EVENT_READ)
        try:
            while b"\n" not in self.buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    self.kill()
                    raise ProcessFailed("timeout", f"{self.name} gave no answer in {timeout:g} s")
                if not sel.select(left):
                    continue
                chunk = os.read(fd, 1 << 16)
                if not chunk:
                    code = self.proc.wait()
                    tail = self.stderr_tail()
                    self.proc = None
                    raise ProcessFailed("crash", f"{self.name} exited with code {code}" + (f": {tail.strip()[-500:]}" if tail.strip() else ""))
                self.buf += chunk
        finally:
            sel.close()
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line.decode("utf-8"))

    def request(self, obj: dict, timeout: float | None = None) -> dict:
        if self.proc is None or self.proc.poll() is not None:
            if self.proc is not None:
                self.restarts += 1
            self.start()
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            code = self.proc.wait()
            self.proc = None
            raise ProcessFailed("crash", f"{self.name} exited with code {code}: {self.stderr_tail().strip()[-500:]}")
        return self._read(self.timeout if timeout is None else timeout)

    def kill(self):
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:
                pass
            self.proc = None

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.kill()
            self.proc = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
