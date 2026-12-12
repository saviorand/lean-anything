"""Calls a Lean port from Python, in place of the original function.

`lean-anything enable` copies this package next to the port and adds a block to the original
module that wraps each ported function:

    escape = port.wrap(escape, "escape")

The wrapper binds the arguments as the original's signature does (keywords and defaults
included), sends them to the port's worker process, and returns its value or raises its
exception. Standard library only.
"""

from __future__ import annotations

import atexit
import builtins
import importlib
import inspect
import json
import subprocess
import threading
from pathlib import Path

from . import wire

ORIGINAL_ATTR = "__lean_anything_original__"


class PortError(RuntimeError):
    """The port's worker failed: it crashed, or answered something other than a result."""


class Port:
    """One port's worker process, started on the first call."""

    def __init__(self, unit_dir, module_name: str | None = None):
        self.unit_dir = Path(unit_dir)
        self.worker = self.unit_dir / "port" / ".lake" / "build" / "bin" / "worker"
        self.module_name = module_name
        self._proc = None
        self._lock = threading.Lock()
        atexit.register(self.close)

    def _start(self):
        if not self.worker.exists():
            raise PortError(f"no worker at {self.worker}: run `lean-anything diff` to build it")
        self._proc = subprocess.Popen(
            [str(self.worker)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self.unit_dir / "port",
        )

    def request(self, req: dict) -> dict:
        line = (json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8")
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            try:
                self._proc.stdin.write(line)
                self._proc.stdin.flush()
                out = self._proc.stdout.readline()
            except (BrokenPipeError, OSError) as e:
                self._proc = None
                raise PortError(f"the port's worker stopped: {e}") from None
            if not out:
                code = self._proc.wait()
                self._proc = None
                raise PortError(f"the port's worker crashed (exit code {code})")
        return json.loads(out)

    def call(self, name: str, values: list):
        answer = self.request({"op": "call", "fn": name, "args": [wire.encode(v) for v in values]})
        if "ok" in answer:
            return wire.decode(answer["ok"])
        if "raise" in answer:
            raise self.exception(answer["raise"]["type"], answer["raise"]["message"])
        raise PortError(f"the port did not answer a result: {answer}")

    def exception(self, type_name: str, message: str) -> BaseException:
        cls = resolve_exception(type_name)
        if cls is None:
            return PortError(f"{type_name}: {message}")
        try:
            return cls(message)
        except Exception:
            return PortError(f"{type_name}: {message}")

    def wrap(self, original, name: str):
        """A function with the original's signature that calls the port."""
        sig = inspect.signature(original)
        port = self

        def ported(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            return port.call(name, list(bound.arguments.values()))

        ported.__name__ = original.__name__
        ported.__qualname__ = original.__qualname__
        ported.__doc__ = original.__doc__
        ported.__module__ = original.__module__
        ported.__signature__ = sig
        setattr(ported, ORIGINAL_ATTR, original)
        return ported

    def close(self):
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except Exception:
                proc.kill()


def resolve_exception(type_name: str):
    """The exception class a port names: `ValueError`, or `module.QualName`."""
    if "." not in type_name:
        cls = getattr(builtins, type_name, None)
        return cls if isinstance(cls, type) and issubclass(cls, BaseException) else None
    parts = type_name.split(".")
    for i in range(len(parts) - 1, 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
        except Exception:
            continue
        try:
            for attr in parts[i:]:
                obj = getattr(obj, attr)
        except AttributeError:
            return None
        return obj if isinstance(obj, type) and issubclass(obj, BaseException) else None
    return None


def original_of(fn):
    """The original function behind a wrapper, or the function itself."""
    return getattr(fn, ORIGINAL_ATTR, fn)


__all__ = ["Port", "PortError", "original_of", "resolve_exception", "wire"]
