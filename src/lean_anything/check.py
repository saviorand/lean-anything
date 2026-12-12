"""Running calls on the original and on the port, and comparing them. Shared by `record`,
`diff`, `props` and `gate`."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import pytypes, recording
from .procs import JsonProcess, ProcessFailed
from .unit import Unit


def ask(proc: JsonProcess, req: dict) -> dict:
    try:
        return proc.request(req)
    except ProcessFailed as e:
        return {e.kind: e.detail}


def call_original(driver: JsonProcess, fn: str, args: list, via_port: bool = False) -> dict:
    req = {"op": "call", "fn": fn, "args": args}
    if via_port:
        req["via"] = "port"
    return ask(driver, req)


def call_port(worker: JsonProcess, fn: str, args: list) -> dict:
    return ask(worker, {"op": "call", "fn": fn, "args": args})


def comparable(outcome: dict) -> bool:
    """An answer of the original that a port can be compared with: a value or an exception,
    without printing or changing its arguments."""
    return ("ok" in outcome or "raise" in outcome) and not outcome.get("stdout") and not outcome.get("mutated")


def clean(outcome: dict) -> dict:
    return {k: v for k, v in outcome.items() if k in ("ok", "raise")}


@dataclass
class Mismatch:
    fn: str
    args: list
    expected: dict
    actual: dict
    case_id: str | None = None

    def text(self) -> str:
        head = recording.call_text(self.fn, self.args)
        return (f"{head}\n        original {recording.outcome_text(self.expected)}"
                f"\n        port     {recording.outcome_text(self.actual)}")


@dataclass
class Report:
    total: int = 0
    matched: int = 0
    known: int = 0
    rejected: int = 0
    skipped: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)

    @property
    def compared(self) -> int:
        return self.total - self.known - self.skipped

    def ok(self) -> bool:
        return not self.mismatches and self.rejected == 0 and self.compared > 0


def known_keys(unit: Unit) -> set[str]:
    return {recording.args_key(k["fn"], k["args"]) for k in unit.known_diffs()}


def compare_cases(unit: Unit, worker: JsonProcess, cases: list[dict], *, prefix: str = "",
                  known: set[str] | None = None) -> Report:
    """Replay recorded cases on the port (or on the frozen reference, with prefix "ref:")."""
    known = known_keys(unit) if known is None else known
    rep = Report()
    for c in cases:
        rep.total += 1
        if recording.args_key(c["fn"], c["args"]) in known:
            rep.known += 1
            continue
        actual = call_port(worker, prefix + c["fn"], c["args"])
        if "rejected" in actual:
            rep.rejected += 1
            rep.mismatches.append(Mismatch(c["fn"], c["args"], c["outcome"], actual, c.get("id")))
        elif recording.same(c["outcome"], actual, unit.compare_messages):
            rep.matched += 1
        else:
            rep.mismatches.append(Mismatch(c["fn"], c["args"], c["outcome"], actual, c.get("id")))
    return rep


def compare_inputs(unit: Unit, driver: JsonProcess, worker: JsonProcess, calls: list[tuple[str, list]],
                   known: set[str] | None = None) -> Report:
    """Run inputs on both sides: the original's answer is the expected one."""
    known = known_keys(unit) if known is None else known
    rep = Report()
    for fn, args in calls:
        rep.total += 1
        if recording.args_key(fn, args) in known:
            rep.known += 1
            continue
        expected = call_original(driver, fn, args)
        if not comparable(expected):
            rep.skipped += 1
            continue
        actual = call_port(worker, fn, args)
        if "rejected" in actual:
            rep.rejected += 1
            rep.mismatches.append(Mismatch(fn, args, clean(expected), actual))
        elif recording.same(clean(expected), actual, unit.compare_messages):
            rep.matched += 1
        else:
            rep.mismatches.append(Mismatch(fn, args, clean(expected), actual))
    return rep


def fresh_inputs(unit: Unit, rng: random.Random, per_function: int, exclude: set[str]) -> list[tuple[str, list]]:
    """Inputs drawn from the functions' types and domains, none of them recorded."""
    out = []
    for f in unit.functions:
        tries = 0
        made = 0
        while made < per_function and tries < per_function * 20:
            tries += 1
            values = [pytypes.generate(p["type"], rng, pytypes.Domain(f.get("domain", {}).get(p["name"])))
                      for p in f["params"]]
            try:
                args = pytypes.encode_args(values)
            except Exception:
                continue
            key = recording.args_key(f["python"], args)
            if key in exclude:
                continue
            exclude.add(key)
            out.append((f["python"], args))
            made += 1
    return out


def near_inputs(unit: Unit, rng: random.Random, cases: list[dict], limit: int, exclude: set[str]) -> list[tuple[str, list]]:
    """Recorded inputs with one argument changed a little."""
    from .runtime import wire

    pool = [c for c in cases if c["fn"] in {f["python"] for f in unit.functions}]
    rng.shuffle(pool)
    out = []
    for c in pool:
        if len(out) >= limit:
            break
        f = unit.function(c["fn"])
        if not f["params"]:
            continue
        i = rng.randrange(len(f["params"]))
        p = f["params"][i]
        values = [wire.decode(a) for a in c["args"]]
        values[i] = pytypes.near(p["type"], values[i], rng, pytypes.Domain(f.get("domain", {}).get(p["name"])))
        try:
            args = pytypes.encode_args(values)
        except Exception:
            continue
        key = recording.args_key(c["fn"], args)
        if key in exclude:
            continue
        exclude.add(key)
        out.append((c["fn"], args))
    return out


def print_mismatches(rep: Report, limit: int = 8, indent: str = "    ") -> None:
    for m in rep.mismatches[:limit]:
        print(f"{indent}{m.text()}")
    if len(rep.mismatches) > limit:
        print(f"{indent}... and {len(rep.mismatches) - limit} more")
