"""The recording: what the original did on every recorded call, one case per line, after a header
that pins what it was recorded from."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from .runtime import wire


def runtime_label(d: dict) -> str:
    """What ran the original, from a recording header or a driver's hello: "Python 3.12.1",
    "Node 22.18.0", "Ruby 3.3.5". Recordings made before other languages have only "python"."""
    return d.get("runtime") or f"Python {d.get('python')}"


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write(path: Path, header: dict, cases: list[dict]) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(dumps({"header": header}) + "\n")
        for c in cases:
            f.write(dumps(c) + "\n")
    os.replace(tmp, path)


def read(path: Path) -> tuple[dict, list[dict]]:
    if not path.exists():
        raise FileNotFoundError(f"no recording at {path}: run `lean-anything record` first")
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError(f"{path} is empty")
    first = json.loads(lines[0])
    if "header" not in first:
        raise ValueError(f"{path} has no header line")
    cases = [json.loads(l) for l in lines[1:] if l.strip()]
    return first["header"], cases


def cases_hash(cases: list[dict]) -> str:
    h = hashlib.sha256()
    for c in cases:
        h.update(dumps({"fn": c["fn"], "args": c["args"], "outcome": c["outcome"]}).encode())
        h.update(b"\n")
    return h.hexdigest()


def args_key(fn: str, args: list) -> str:
    return dumps([fn, args])


def outcome_text(o: dict) -> str:
    if "ok" in o:
        return f"returned {wire.show(o['ok'])}"
    if "raise" in o:
        m = o["raise"].get("message", "")
        return f"raised {o['raise']['type']}" + (f"({m!r})" if m else "")
    if "rejected" in o:
        return f"rejected the input: {o['rejected']}"
    for k in ("crash", "timeout", "port_error", "protocol_error", "unencodable"):
        if k in o:
            return f"{k.replace('_', ' ')}: {o[k]}"
    return json.dumps(o)


def same(expected: dict, actual: dict, messages: bool = False) -> bool:
    """Whether two outcomes match: equal values (floats bit for bit, one NaN), or the same
    exception class (and message, when messages are compared)."""
    if "ok" in expected:
        return "ok" in actual and expected["ok"] == actual["ok"]
    if "raise" in expected:
        if "raise" not in actual:
            return False
        if expected["raise"]["type"] != actual["raise"]["type"]:
            return False
        return not messages or expected["raise"].get("message", "") == actual["raise"].get("message", "")
    return False


def call_text(fn: str, args: list) -> str:
    return f"{fn}({', '.join(wire.show(a, 60) for a in args)})"
