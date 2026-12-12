"""Runs the original Python code for lean-anything. Standard library only.

    python -I driver.py --root ROOT --module MODULE [--unit UNIT_DIR]

One JSON request per line on standard input, one answer per line on standard output:

    {"op": "hello"}                    -> {"python": "3.12.1", "files": {path: sha256}}
    {"op": "signature", "fn": "f"}     -> {"params": [...], "returns": type}
    {"op": "call", "fn": "f", "args": [...]}
        -> {"ok": v} | {"raise": {"type": t, "message": m}} | {"unencodable": why}
           plus "stdout" when the call printed and "mutated": true when it changed an argument
    {"op": "call", "via": "port", ...} the same call through the port's Python wrapper

The driver runs under the Python of the user's project, not lean-anything's, so the original's
imports resolve as they do in production. It loads the files next to it by path.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import importlib.util
import inspect
import io
import json
import os
import platform
import re
import sys
import types
import typing
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_runtime():
    """This folder as the package `_lean_anything_runtime`, without putting it on sys.path."""
    name = "_lean_anything_runtime"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, HERE / "__init__.py", submodule_search_locations=[str(HERE)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


runtime = load_runtime()
wire = runtime.wire

NoneType = type(None)
SCALARS = {int: "int", str: "str", bool: "bool", float: "float", bytes: "bytes"}


def type_expr(ann) -> dict:
    """A type annotation as lean-anything's type expression."""
    if ann is inspect.Parameter.empty:
        return {"t": "missing"}
    if ann is None or ann is NoneType:
        return {"t": "none"}
    if ann in SCALARS:
        return {"t": SCALARS[ann]}
    origin, args = typing.get_origin(ann), typing.get_args(ann)
    if origin is list and len(args) == 1:
        return {"t": "list", "of": type_expr(args[0])}
    if origin is dict and len(args) == 2:
        return {"t": "dict", "key": type_expr(args[0]), "value": type_expr(args[1])}
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return {"t": "unsupported", "why": "a tuple of any length (tuple[T, ...]); use list[T]"}
        if args == ((),):
            args = ()
        return {"t": "tuple", "of": [type_expr(a) for a in args]}
    union_types = (typing.Union,) + ((types.UnionType,) if hasattr(types, "UnionType") else ())
    if origin in union_types:
        rest = [a for a in args if a is not NoneType]
        if len(rest) == 1 and len(args) == 2:
            return {"t": "optional", "of": type_expr(rest[0])}
        return {"t": "unsupported", "why": f"a union of several types ({ann!r})"}
    if ann in (list, dict, tuple):
        return {"t": "unsupported", "why": f"a bare {ann.__name__} without item types"}
    return {"t": "unsupported", "why": repr(ann)}


def signature(fn) -> dict:
    fn = runtime.original_of(fn)
    sig = inspect.signature(fn)
    try:
        hints = typing.get_type_hints(fn)
    except Exception as e:
        hints = {}
        hint_error = str(e)
    else:
        hint_error = None
    params = []
    for p in sig.parameters.values():
        entry = {"name": p.name, "kind": p.kind.name, "type": type_expr(hints.get(p.name, p.annotation))}
        if p.default is not inspect.Parameter.empty:
            try:
                entry["default"] = wire.encode(p.default)
            except wire.Unencodable as e:
                entry["default_unencodable"] = str(e)
        params.append(entry)
    out = {"params": params, "returns": type_expr(hints.get("return", sig.return_annotation))}
    if hint_error:
        out["hint_error"] = hint_error
    try:
        out["file"] = str(Path(inspect.getsourcefile(fn)).resolve())
        out["line"] = inspect.getsourcelines(fn)[1]
    except (TypeError, OSError):
        pass
    return out


ENABLE_BLOCK = re.compile(rb"\n*# >>> lean-anything: .*?# <<< lean-anything: [^\n]*\n?", re.S)


def fingerprints(root: Path) -> dict:
    """sha256 of every module file under the root that importing the original loaded."""
    out = {}
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if not f or not f.endswith(".py"):
            continue
        p = Path(f).resolve()
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        if any(part in ("site-packages", ".venv", "venv", "lean-anything") for part in rel.parts):
            continue
        # The block `lean-anything enable` adds is not part of the original.
        text = ENABLE_BLOCK.sub(b"", p.read_bytes()).rstrip(b"\n")
        out[rel.as_posix()] = hashlib.sha256(text).hexdigest()
    return dict(sorted(out.items()))


class Driver:
    def __init__(self, root: Path, module: str, unit: Path | None):
        self.root = root
        self.unit = unit
        self.port = None
        sys.path.insert(0, str(root))
        with contextlib.redirect_stdout(io.StringIO()):
            self.module = importlib.import_module(module)

    def function(self, name: str):
        fn = getattr(self.module, name, None)
        if fn is None or not callable(fn):
            raise LookupError(f"{self.module.__name__} has no function {name}")
        return fn

    def call(self, req: dict) -> dict:
        fn = self.function(req["fn"])
        if req.get("via") == "port":
            if self.port is None:
                self.port = runtime.Port(self.unit, self.module.__name__)
            fn = self.port.wrap(runtime.original_of(fn), req["fn"])
        else:
            fn = runtime.original_of(fn)
        args = [wire.decode(a) for a in req["args"]]
        before = req["args"]
        out_buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(out_buf):
                result = fn(*args)
            answer = {"ok": wire.encode(result)}
        except wire.Unencodable as e:
            answer = {"unencodable": str(e)}
        except runtime.PortError as e:
            answer = {"port_error": str(e)}
        except Exception as e:
            answer = {"raise": {"type": wire.exception_type(e), "message": str(e)}}
        try:
            if [wire.encode(a) for a in args] != before:
                answer["mutated"] = True
        except wire.Unencodable:
            answer["mutated"] = True
        if out_buf.getvalue():
            answer["stdout"] = out_buf.getvalue()
        return answer

    def handle(self, req: dict) -> dict:
        op = req.get("op")
        if op == "hello":
            return {
                "python": platform.python_version(),
                "implementation": platform.python_implementation(),
                "executable": sys.executable,
                "module": self.module.__name__,
                "files": fingerprints(self.root),
            }
        if op == "signature":
            return signature(self.function(req["fn"]))
        if op == "call":
            return self.call(req)
        return {"protocol_error": f"unknown op {op!r}"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--unit")
    a = ap.parse_args(argv)
    # Answers go to the real standard output; anything else written to it goes to stderr.
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    try:
        driver = Driver(Path(a.root).resolve(), a.module, Path(a.unit).resolve() if a.unit else None)
    except BaseException as e:
        proto.write(json.dumps({"import_error": f"{type(e).__name__}: {e}"}) + "\n")
        return 3
    proto.write(json.dumps({"ready": True}) + "\n")
    while True:
        line = sys.stdin.readline()
        if not line:
            return 0
        if not line.strip():
            continue
        try:
            answer = driver.handle(json.loads(line))
        except Exception as e:
            answer = {"protocol_error": f"{type(e).__name__}: {e}"}
        proto.write(json.dumps(answer, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    sys.exit(main())
