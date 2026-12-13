"""`record`: run the original on generated inputs, on inputs you give and on the arguments its
own tests pass, and save what each call did."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from . import __version__, check, pytypes, recording
from .unit import RUNTIME_DIR, Unit, python_for_originals


def signature_hash(unit: Unit) -> str:
    sigs = [{"python": f["python"], "params": [(p["name"], p["type"]) for p in f["params"]],
             "domain": f.get("domain", {})} for f in unit.functions]
    return hashlib.sha256(json.dumps(sigs, sort_keys=True).encode()).hexdigest()


def generated_calls(unit: Unit, rng: random.Random, count: int) -> list[tuple[str, list, str]]:
    out = []
    for f in unit.functions:
        params = f["params"]
        doms = [pytypes.Domain(f.get("domain", {}).get(p["name"])) for p in params]
        edge_lists = [pytypes.edges(p["type"], d) or [pytypes.generate(p["type"], rng, d)] for p, d in zip(params, doms)]
        base = [e[0] for e in edge_lists]
        out.append((f["python"], list(base), "edge"))
        for i, edges in enumerate(edge_lists):
            for e in edges[1:]:
                vals = list(base)
                vals[i] = e
                out.append((f["python"], vals, "edge"))
        for _ in range(count):
            out.append((f["python"], [pytypes.generate(p["type"], rng, d) for p, d in zip(params, doms)], "generated"))
    calls = []
    for fn, vals, src in out:
        try:
            calls.append((fn, pytypes.encode_args(vals), src))
        except Exception:
            continue
    return calls


def inputs_from_file(path: Path) -> list[tuple[str, list, str]]:
    calls = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        obj = json.loads(line)
        if "fn" not in obj or "args" not in obj:
            raise ValueError(f"{path}:{n}: each line needs \"fn\" and \"args\" (tagged values)")
        calls.append((obj["fn"], obj["args"], "inputs"))
    return calls


def inputs_from_tests(unit: Unit, command: list[str], driver) -> tuple[list[tuple[str, list, str]], dict]:
    fn_specs = []
    for f in unit.functions:
        sig = driver.request({"op": "signature", "fn": f["python"]})
        if "line" not in sig:
            raise RuntimeError(f"cannot find the source line of {f['python']}")
        fn_specs += ["--fn", f"{f['python']}:{sig['line']}"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "captured.jsonl"
        argv = [python_for_originals(), "-I", str(RUNTIME_DIR / "capture.py"), "--root", str(unit.import_root),
                "--file", str(unit.source), *fn_specs, "--out", str(out), "--", *command]
        r = subprocess.run(argv, cwd=unit.project, capture_output=True, text=True)
        if not out.exists():
            raise RuntimeError(f"the test command captured nothing:\n{(r.stdout + r.stderr)[-2000:]}")
        calls, summary = [], {}
        for line in out.read_text(encoding="utf-8").splitlines():
            obj = json.loads(line)
            if "summary" in obj:
                summary = obj["summary"]
            else:
                calls.append((obj["fn"], obj["args"], "tests"))
    return calls, summary


def cmd_record(unit: Unit, *, count: int = 300, seed: int | None = None, inputs: Path | None = None,
               from_tests: list[str] | None = None, allow_dropped: bool = False) -> int:
    seed = random.randrange(1 << 31) if seed is None else seed
    rng = random.Random(seed)
    if from_tests and not unit.language.from_tests:
        print(f"record: --from-tests watches Python test suites only. For {unit.language.label}, "
              "pass the inputs your tests use with --inputs")
        return 1
    driver = unit.driver()
    try:
        hello = driver.request({"op": "hello"})
        calls = generated_calls(unit, rng, count)
        if inputs:
            calls += inputs_from_file(inputs)
        if from_tests:
            test_calls, summary = inputs_from_tests(unit, from_tests, driver)
            calls += test_calls
            kept = summary.get("kept", {})
            print(f"record: the tests made {sum(summary.get('distinct', {}).values())} distinct calls, "
                  f"kept {sum(kept.values())} ({', '.join(f'{k}: {v}' for k, v in kept.items())})"
                  + (f"; {summary['skipped']} had arguments that cannot travel" if summary.get("skipped") else ""))
            if summary.get("status"):
                print(f"record: warning: the test command exited with status {summary['status']}")
        names = {f["python"] for f in unit.functions}
        seen: set[str] = set()
        cases, printed, mutated, unencodable, dropped = [], [], [], [], []
        per_fn = Counter()
        for fn, args, src in calls:
            if fn not in names:
                raise SystemExit(f"record: {fn} is not a function of this unit")
            key = recording.args_key(fn, args)
            if key in seen:
                continue
            seen.add(key)
            outcome = check.call_original(driver, fn, args)
            if outcome.get("stdout"):
                printed.append((fn, args))
            if outcome.get("mutated"):
                mutated.append((fn, args))
            if "unencodable" in outcome:
                unencodable.append((fn, args, outcome["unencodable"]))
                continue
            if "timeout" in outcome or "crash" in outcome or "protocol_error" in outcome:
                dropped.append((fn, args, outcome))
                continue
            per_fn[fn] += 1
            cases.append({"id": f"{fn}/{per_fn[fn]:04d}", "fn": fn, "args": args,
                          "outcome": check.clean(outcome), "from": src})
    finally:
        driver.close()

    problems = []
    if printed:
        fn, args = printed[0]
        problems.append(f"{len(printed)} calls printed output, for example {recording.call_text(fn, args)}: "
                        "lean-anything ports functions whose result is all they do")
    if mutated:
        fn, args = mutated[0]
        problems.append(f"{len(mutated)} calls changed their arguments, for example {recording.call_text(fn, args)}: "
                        "lean-anything ports functions whose result is all they do")
    if unencodable:
        fn, args, why = unencodable[0]
        problems.append(f"{len(unencodable)} results cannot travel to Lean, for example {recording.call_text(fn, args)} "
                        f"returned {why}")
    if dropped and not allow_dropped:
        fn, args, o = dropped[0]
        problems.append(f"{len(dropped)} calls gave no answer, for example {recording.call_text(fn, args)}: "
                        f"{recording.outcome_text(o)}. Narrow the input domain in unit.json, or pass --allow-dropped")
    if not cases:
        problems.append("nothing was recorded")
    if problems:
        for p in problems:
            print(f"record: FAIL: {p}")
        print("record: nothing written")
        return 1

    header = {
        "tool": __version__,
        "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "seed": seed,
        **({"python": hello["python"], "implementation": hello["implementation"]} if "python" in hello
           else {"runtime": hello["runtime"]}),
        "module": hello["module"],
        "source_files": hello["files"],
        "signature": signature_hash(unit),
        "dropped": len(dropped),
    }
    recording.write(unit.recording_path, header, cases)
    print(f"record: {len(cases)} cases in {unit.recording_path.relative_to(unit.project)} "
          f"(seed {seed}, {recording.runtime_label(hello)})")
    for f in unit.functions:
        mine = [c for c in cases if c["fn"] == f["python"]]
        raised = Counter(c["outcome"]["raise"]["type"] for c in mine if "raise" in c["outcome"])
        srcs = Counter(c["from"] for c in mine)
        extra = f"; raised: {', '.join(f'{t} {n}' for t, n in raised.most_common())}" if raised else ""
        print(f"  {f['python']}: {len(mine)} ({', '.join(f'{k} {v}' for k, v in srcs.items())}){extra}")
        if raised and not f.get("raises"):
            print(f"    note: the original raised, so the port must return Except {unit.language.exception_type} "
                  f"{pytypes.lean_type(f['returns'])}: change its type in port/Port.lean")
    if dropped:
        print(f"  {len(dropped)} calls gave no answer and were left out (--allow-dropped)")
    return 0
