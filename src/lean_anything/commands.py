"""`diff`, `props` and `freeze`."""

from __future__ import annotations

import datetime as dt
import random
import re

from . import check, leanbuild, recording
from .unit import Unit, sha256_file


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def summary(label: str, rep: check.Report) -> str:
    parts = [f"{rep.matched}/{rep.compared} match"]
    if rep.known:
        parts.append(f"{rep.known} known differences")
    if rep.rejected:
        parts.append(f"{rep.rejected} inputs the Lean types cannot hold")
    if rep.skipped:
        parts.append(f"{rep.skipped} skipped")
    return f"{label}: " + ", ".join(parts)


def cmd_diff(unit: Unit, limit: int = 8) -> int:
    _, cases = recording.read(unit.recording_path)
    r = leanbuild.build_worker(unit)
    if not r.ok:
        print("diff: the port does not build:")
        print(r.errors())
        return 1
    status = 0
    with unit.worker() as w:
        rep = check.compare_cases(unit, w, cases)
        print(summary("diff", rep))
        check.print_mismatches(rep, limit)
        if not rep.ok():
            status = 1
        if (unit.port_dir / "Reference.lean").exists():
            rep = check.compare_cases(unit, w, cases, prefix="ref:")
            print(summary("diff (frozen reference)", rep))
            check.print_mismatches(rep, limit)
            if not rep.ok():
                status = 1
    return status


def parse_props(unit: Unit, specs: list[str]) -> list[dict]:
    props = []
    for spec in specs:
        fn, sep, name = spec.partition(":")
        if not sep or not name:
            raise SystemExit(f"props: write each property as FUNCTION:PROPERTY, not {spec!r}")
        unit.function(fn)
        if not name.startswith("Props."):
            name = "Props." + name
        props.append({"name": name, "function": fn})
    return props


def check_props_on_original(unit: Unit, props: list[dict], cases: list[dict], held_out: int, seed: int) -> list[str]:
    """Every property must hold on every recorded answer of the original, and on fresh inputs."""
    known = check.known_keys(unit)
    failures = []
    counts = {}
    rng = random.Random(seed)
    exclude = {recording.args_key(c["fn"], c["args"]) for c in cases}
    fresh = check.fresh_inputs(unit, rng, held_out, exclude)
    driver = unit.driver()
    try:
        fresh_answers = []
        for fn, args in fresh:
            o = check.call_original(driver, fn, args)
            if check.comparable(o) and recording.args_key(fn, args) not in known:
                fresh_answers.append({"fn": fn, "args": args, "outcome": check.clean(o)})
    finally:
        driver.close()
    with unit.worker() as w:
        for p in props:
            n = 0
            for c in [c for c in cases if recording.args_key(c["fn"], c["args"]) not in known] + fresh_answers:
                if c["fn"] != p["function"]:
                    continue
                n += 1
                a = check.ask(w, {"op": "prop", "prop": p["name"], "args": c["args"], "outcome": c["outcome"]})
                if a.get("holds") is True:
                    continue
                why = "does not hold" if a.get("holds") is False else recording.outcome_text(a)
                failures.append(f"{p['name']} {why} on {recording.call_text(c['fn'], c['args'])}, "
                                f"which {recording.outcome_text(c['outcome'])}")
            counts[p["name"]] = n
    for name, n in counts.items():
        if n == 0:
            failures.append(f"{name}: no answer of the original to check it on")
    return failures


def cmd_props(unit: Unit, specs: list[str], *, held_out: int = 200, seed: int | None = None) -> int:
    props = parse_props(unit, specs)
    seed = random.randrange(1 << 31) if seed is None else seed
    _, cases = recording.read(unit.recording_path)
    r = leanbuild.build_worker(unit, props)
    if not r.ok:
        print("props: Props.lean does not build, or a property does not take the function's arguments and result,")
        print("or is not decidable:")
        print(r.errors())
        return 1
    failures = check_props_on_original(unit, props, cases, held_out, seed)
    if failures:
        print(f"props: FAIL: not frozen. {len(failures)} answers of the original break a property:")
        for f in failures[:10]:
            print(f"  {f}")
        print("props: either the property is wrong, or the original has a bug. To keep a bug out of the port,")
        print("add the input to known-diffs.jsonl with a reason, and the port may then differ there.")
        return 1
    frozen = unit.frozen
    frozen["props"] = props
    frozen["props_sha256"] = sha256_file(unit.port_dir / "Props.lean")
    frozen["props_frozen_at"] = now()
    unit.save_frozen(frozen)
    print(f"props: froze {len(props)} {'property' if len(props) == 1 else 'properties'} ({', '.join(p['name'] for p in props)}), "
          f"after checking them on the original's recorded answers and on fresh inputs (seed {seed})")
    print("props: Props.lean is frozen now: the gate fails if it changes. Prove each property in Proofs.lean.")
    return 0


def to_reference(text: str) -> str:
    text = re.sub(r"\bnamespace\s+Port\b", "namespace Reference", text)
    text = re.sub(r"\bend\s+Port\b", "end Reference", text)
    return re.sub(r"(?<![\w.])Port\.", "Reference.", text)


def cmd_freeze(unit: Unit) -> int:
    d = unit.port_dir
    if (d / "Port").is_dir():
        print("freeze: the port must be one file, Port.lean, to be frozen as the reference")
        return 1
    if cmd_diff(unit) != 0:
        print("freeze: only a port that matches every recorded case can become the reference")
        return 1
    (d / "Reference.lean").write_text(
        "-- Written by `lean-anything freeze`: the port as it was when frozen. The gate fails if it changes.\n"
        + to_reference((d / "Port.lean").read_text()))
    r = leanbuild.build_worker(unit)
    if not r.ok:
        (d / "Reference.lean").unlink()
        print("freeze: the copy does not build (the port must live in `namespace Port`):")
        print(r.errors())
        return 1
    _, cases = recording.read(unit.recording_path)
    with unit.worker() as w:
        rep = check.compare_cases(unit, w, cases, prefix="ref:")
    if not rep.ok():
        (d / "Reference.lean").unlink()
        print("freeze: the copy does not match the recording:")
        check.print_mismatches(rep)
        return 1
    frozen = unit.frozen
    frozen["reference"] = {"sha256": sha256_file(d / "Reference.lean"), "frozen_at": now()}
    unit.save_frozen(frozen)
    names = ", ".join(f"Port.{f['lean'].split('.', 1)[1]} = Reference.{f['lean'].split('.', 1)[1]}" for f in unit.functions)
    print(f"freeze: froze the port as port/Reference.lean. From now on the gate needs theorems: {names}")
    return 0
