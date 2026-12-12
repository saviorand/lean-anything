"""Captures the arguments the original's own tests pass to the ported functions.

    python -I capture.py --root ROOT --file SOURCE --fn NAME:LINE ... --out FILE -- -m pytest -q
    python -I capture.py ... -- path/to/script.py args

It runs the test command in this process with a profiler that sees every call of the ported
functions, wherever they were imported from, and writes each distinct argument list (one JSON
object per line). Outcomes are not taken from the tests: `record` runs the original on these
arguments itself. A long run is sampled evenly (reservoir sampling), not cut off. Standard
library only.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import random
import runpy
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_wire():
    spec = importlib.util.spec_from_file_location("_lean_anything_capture_wire", HERE / "wire.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wire = load_wire()


class Capture:
    def __init__(self, source: Path, fns: dict[str, int], limit: int, seed: int):
        self.source = str(source)
        self.fns = fns
        self.limit = limit
        self.rng = random.Random(seed)
        self.seen: dict[str, set] = {name: set() for name in fns}
        self.kept: dict[str, list] = {name: [] for name in fns}
        self.distinct: dict[str, int] = {name: 0 for name in fns}
        self.skipped = 0

    def matches(self, code) -> bool:
        name = code.co_name
        if name not in self.fns or code.co_firstlineno != self.fns[name]:
            return False
        try:
            return str(Path(code.co_filename).resolve()) == self.source
        except OSError:
            return False

    def profile(self, frame, event, arg):
        if event != "call" or not self.matches(frame.f_code):
            return
        code = frame.f_code
        n = code.co_argcount + code.co_kwonlyargcount
        names = code.co_varnames[:n]
        try:
            values = [copy.deepcopy(frame.f_locals[v]) for v in names]
            args = [wire.encode(v) for v in values]
        except Exception:
            self.skipped += 1
            return
        key = json.dumps(args, sort_keys=True)
        name = code.co_name
        if key in self.seen[name]:
            return
        self.seen[name].add(key)
        self.distinct[name] += 1
        kept = self.kept[name]
        if len(kept) < self.limit:
            kept.append(args)
        else:
            j = self.rng.randrange(self.distinct[name])
            if j < self.limit:
                kept[j] = args


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--" not in argv:
        print("capture: give the test command after --", file=sys.stderr)
        return 2
    i = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--fn", action="append", required=True, help="NAME:FIRSTLINE")
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv[:i])
    command = argv[i + 1 :]
    fns = {}
    for spec in a.fn:
        name, line = spec.rsplit(":", 1)
        fns[name] = int(line)
    cap = Capture(Path(a.file).resolve(), fns, a.limit, a.seed)
    sys.path.insert(0, str(Path(a.root).resolve()))
    sys.setprofile(cap.profile)
    threading.setprofile(cap.profile)
    status = 0
    try:
        if command[:1] == ["-m"]:
            sys.argv = [command[1]] + command[2:]
            runpy.run_module(command[1], run_name="__main__", alter_sys=True)
        else:
            sys.argv = command
            runpy.run_path(command[0], run_name="__main__")
    except SystemExit as e:
        status = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        sys.setprofile(None)
        threading.setprofile(None)
    with open(a.out, "w", encoding="utf-8") as f:
        for name, cases in cap.kept.items():
            for args in cases:
                f.write(json.dumps({"fn": name, "args": args}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"summary": {"distinct": cap.distinct, "kept": {k: len(v) for k, v in cap.kept.items()},
                                        "skipped": cap.skipped, "status": status}}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
