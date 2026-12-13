"""`gate`: the definition of done. One command that decides whether a port can ship.

The first line is the verdict, with every loosening in brackets. Then one line per check, and a
fix for each failure. A check that cannot run fails. Exit code 0 is a pass, 1 a failure, 2 a bug
in lean-anything.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import subprocess
from dataclasses import dataclass, field

from . import __version__, check, leanbuild, recording, sources
from .commands import summary
from .record import signature_hash
from .unit import Unit, UnitError, read_json, sha256_file, write_json
from .enable import port_hash

DEFAULT_HELD_OUT = 200
NOT_RUN = "not run: an earlier check failed"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    lines: list[str] = field(default_factory=list)
    fix: str = ""


@dataclass
class Options:
    seed: int | None = None
    held_out: int = DEFAULT_HELD_OUT
    recording_changed: bool = False
    props_changed: bool = False
    reference_changed: bool = False
    accept_known_diffs: int | None = None
    update_baseline: bool = True
    as_json: bool = False


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def committed_baseline(unit: Unit) -> tuple[dict | None, str]:
    """The gate.json committed at HEAD when the unit is in a git repository, else the working copy."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=unit.path, capture_output=True,
                             text=True, check=True).stdout.strip()
        rel = unit.gate_path.resolve().relative_to(top).as_posix()
        r = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=unit.path, capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout), "committed"
    except (subprocess.CalledProcessError, FileNotFoundError, ValueError):
        pass
    data = read_json(unit.gate_path)
    return data, ("working copy" if data is not None else "none")


def mismatch_lines(rep: check.Report, limit: int = 5) -> list[str]:
    out = []
    for m in rep.mismatches[:limit]:
        out += m.text().splitlines()
    if len(rep.mismatches) > limit:
        out.append(f"... and {len(rep.mismatches) - limit} more")
    return out


class Gate:
    def __init__(self, unit: Unit, opts: Options):
        self.unit = unit
        self.opts = opts
        self.checks: list[Check] = []
        self.loosenings: list[str] = []
        self.seed = random.randrange(1 << 31) if opts.seed is None else opts.seed

    def add(self, name, ok, detail, lines=None, fix=""):
        self.checks.append(Check(name, ok, detail, lines or [], fix))

    def skip(self, *names):
        for n in names:
            self.add(n, False, NOT_RUN)

    def run(self) -> int:
        u, o = self.unit, self.opts
        frozen = u.frozen
        props = frozen.get("props", [])
        has_ref = (u.port_dir / "Reference.lean").exists()
        equivs = [(f["lean"], leanbuild.reference_name(f["lean"])) for f in u.functions] if has_ref else []
        baseline, baseline_kind = committed_baseline(u)
        if baseline_kind != "committed":
            self.loosenings.append(f"baseline: {baseline_kind}")
        if not u.compare_messages:
            self.loosenings.append("exception messages not compared")
        self.loosenings.append(f"held-out seed {self.seed}" + (" (chosen by --seed)" if o.seed is not None else ""))
        if o.held_out != DEFAULT_HELD_OUT:
            self.loosenings.append(f"--held-out {o.held_out}")

        # The recording ------------------------------------------------------
        try:
            header, cases = recording.read(u.recording_path)
        except (FileNotFoundError, ValueError) as e:
            self.add("recording", False, str(e), fix="run `lean-anything record`")
            return self.finish(stop=True)
        rec_hash = recording.cases_hash(cases)
        try:
            driver = u.driver()
        except UnitError as e:
            self.add("recording", False, str(e))
            return self.finish(stop=True)
        try:
            hello = driver.request({"op": "hello"})
            stale = []
            if recording.runtime_label(header) != recording.runtime_label(hello):
                stale.append(f"recorded with {recording.runtime_label(header)}, now {recording.runtime_label(hello)}")
            if header.get("source_files") != hello["files"]:
                changed = sorted(set(header.get("source_files", {}).items()) ^ set(hello["files"].items()))
                stale.append("the original's source changed since it was recorded: "
                             + ", ".join(sorted({k for k, _ in changed})))
            if header.get("signature") != signature_hash(u):
                stale.append("unit.json's functions changed since it was recorded")
            if not cases:
                stale.append("it has no cases")
            self.add("recording", not stale, stale[0] if stale else
                     f"{len(cases)} cases from {recording.runtime_label(hello)}, sources unchanged",
                     stale[1:], fix="" if not stale else "record again: `lean-anything record`")

            # Baseline -----------------------------------------------------------
            self.check_baseline(baseline, rec_hash, len(u.known_diffs()), frozen)

            # Rerun on the original ---------------------------------------------
            bad = []
            for c in cases:
                again = check.call_original(driver, c["fn"], c["args"])
                if check.clean(again) != c["outcome"] or again.get("stdout") or again.get("mutated"):
                    bad.append(f"{recording.call_text(c['fn'], c['args'])}: recorded "
                               f"{recording.outcome_text(c['outcome'])}, now {recording.outcome_text(again)}")
            self.add("recording-rerun", not bad,
                     f"{len(cases)} recorded calls run again on the original" if not bad else
                     f"{len(bad)} of {len(cases)} recorded calls do something else on the original now",
                     bad[:5], fix="" if not bad else "the recording was edited, or the original is not deterministic: record again")

            # Build ---------------------------------------------------------------
            r = leanbuild.build_all(u, props, equivs)
            if not r.ok:
                self.add("build", False, "the port does not build", r.errors(25).splitlines())
                self.skip("cases", "held-out-fresh", "held-out-near",
                          *(["python-wrapper"] if u.language.enable else []), "stubs", "io",
                          "kernel-replay", "props-proved", "rewrite-proved", "runs-proved-code")
                self.check_text(cases, props, frozen, has_ref)
                return self.finish()
            self.add("build", True, "the port and its proofs build")

            known = check.known_keys(u)
            if known:
                self.loosenings.append(f"{len(known)} known differences")
            with u.worker() as w:
                rep = check.compare_cases(u, w, cases, known=known)
                self.add("cases", rep.ok(), summary("recorded cases", rep).split(": ", 1)[1], mismatch_lines(rep),
                         fix="" if rep.ok() else "make the port do what the original did; `lean-anything diff` shows every case")
                if has_ref:
                    rep = check.compare_cases(u, w, cases, prefix="ref:", known=known)
                    self.add("reference-cases", rep.ok(), "the frozen reference: " + summary("x", rep).split(": ", 1)[1],
                             mismatch_lines(rep))
                exclude = {recording.args_key(c["fn"], c["args"]) for c in cases}
                rng = random.Random(self.seed)
                fresh = check.fresh_inputs(u, rng, max(1, o.held_out), exclude)
                if not fresh:
                    self.add("held-out-fresh", True, "no input outside the recording: it covers the whole input domain")
                    self.loosenings.append("held-out: the recording covers the input domain")
                else:
                    rep = check.compare_inputs(u, driver, w, fresh, known)
                    self.add("held-out-fresh", rep.ok(), "fresh inputs: " + summary("x", rep).split(": ", 1)[1],
                             mismatch_lines(rep),
                             fix="" if rep.ok() else "the port matches the recording but not inputs it never saw: port the logic, not the recorded answers")
                near = check.near_inputs(u, rng, cases, max(1, o.held_out) * len(u.functions), exclude)
                if not near:
                    self.add("held-out-near", True, "no recorded input has a neighbour outside the recording")
                else:
                    rep = check.compare_inputs(u, driver, w, near, known)
                    self.add("held-out-near", rep.ok(), "recorded inputs with one change: " + summary("x", rep).split(": ", 1)[1],
                             mismatch_lines(rep))
        finally:
            driver.close()

        if u.language.enable:
            self.check_wrapper(cases)
        try:
            audit = leanbuild.run_audit(u)
        except RuntimeError as e:
            self.add("audit", False, "the proof audit did not run", str(e).splitlines()[:20])
            self.skip("stubs", "io", "kernel-replay", "props-proved", "rewrite-proved", "runs-proved-code")
            self.check_text(cases, props, frozen, has_ref)
            return self.finish()
        self.check_audit(audit, props, has_ref)
        self.check_text(cases, props, frozen, has_ref)
        return self.finish(rec_hash=rec_hash, props=props, frozen=frozen)

    # ---------------------------------------------------------------------
    def check_baseline(self, baseline, rec_hash, n_known, frozen):
        o = self.opts
        if baseline is None:
            self.add("baseline", True, "no earlier pass to compare with (first pass writes gate.json: commit it)")
            return
        problems = []
        b_rec = baseline.get("recording", {}).get("sha256")
        if b_rec and b_rec != rec_hash:
            if o.recording_changed:
                self.loosenings.append("recording changed (--recording-changed)")
            else:
                problems.append("the recording is not the one the last pass checked (after recording again, pass --recording-changed)")
        b_known = baseline.get("known_diffs", 0)
        if n_known > b_known:
            if o.accept_known_diffs == n_known:
                self.loosenings.append(f"known differences grew from {b_known} to {n_known} (--accept-known-diffs)")
            else:
                problems.append(f"known differences grew from {b_known} to {n_known} (if you decided so, pass --accept-known-diffs {n_known})")
        b_props = {p["name"] for p in baseline.get("props", [])}
        now_props = {p["name"] for p in frozen.get("props", [])}
        if (b_props - now_props) or (baseline.get("props_sha256") and baseline.get("props_sha256") != frozen.get("props_sha256")):
            if o.props_changed:
                self.loosenings.append("properties changed (--props-changed)")
            else:
                gone = ", ".join(sorted(b_props - now_props))
                problems.append("the frozen properties changed since the last pass" + (f" ({gone} gone)" if gone else "")
                                + " (if you decided so, pass --props-changed)")
        b_ref = baseline.get("reference_sha256")
        now_ref = frozen.get("reference", {}).get("sha256")
        if b_ref and b_ref != now_ref:
            if o.reference_changed:
                self.loosenings.append("reference re-frozen (--reference-changed)")
            else:
                problems.append("the frozen reference changed since the last pass (if you decided so, pass --reference-changed)")
        self.add("baseline", not problems, problems[0] if problems else "nothing loosened since the last pass", problems[1:])

    def check_wrapper(self, cases):
        """The recorded calls through the Python wrapper that `enable` installs."""
        u = self.unit
        sample = cases[:: max(1, len(cases) // 300)][:300]
        known = check.known_keys(u)
        try:
            driver = u.driver(with_port=True)
        except UnitError as e:
            self.add("python-wrapper", False, str(e))
            return
        bad, n = [], 0
        try:
            for c in sample:
                if recording.args_key(c["fn"], c["args"]) in known:
                    continue
                n += 1
                got = check.call_original(driver, c["fn"], c["args"], via_port=True)
                if not recording.same(c["outcome"], got, u.compare_messages):
                    bad.append(f"{recording.call_text(c['fn'], c['args'])}: original {recording.outcome_text(c['outcome'])}, "
                               f"through the wrapper {recording.outcome_text(got)}")
        finally:
            driver.close()
        self.add("python-wrapper", not bad and n > 0,
                 f"{n - len(bad)}/{n} recorded calls through the Python wrapper callers will use", bad[:5])

    def check_audit(self, audit, props, has_ref):
        u = self.unit
        std = set(audit.get("standard_axioms", []))
        fns = {f["name"]: f for f in audit["functions"]}
        stubs = [n for n, f in fns.items() if "sorryAx" in f.get("axioms", []) or f.get("missing")]
        self.add("stubs", not stubs, "no stub or sorry left" if not stubs else
                 "stubs or sorry left in " + ", ".join(stubs),
                 fix="" if not stubs else "replace every `sorry` in the functions with the port")
        io = [f"{n} reaches {', '.join(f['io'][:4])}" for n, f in fns.items() if f.get("io")]
        io += [f"{n} reaches @[extern] {', '.join(f['extern'][:4])}" for n, f in fns.items() if f.get("extern")]
        self.add("io", not io, "no input, output or foreign code in the port" if not io else io[0], io[1:],
                 fix="" if not io else "a port computes its result: it cannot read files, the clock or the recording")
        replay = audit.get("replay", "")
        self.add("kernel-replay", replay == "ok",
                 "every declaration of the port re-checked by Lean's kernel" if replay == "ok" else
                 "a declaration does not pass Lean's kernel", [] if replay == "ok" else replay.splitlines()[:6])

        obligations = audit.get("obligations", [])
        proved_fns = set()
        for kind, check_name in (("prop", "props-proved"), ("equiv", "rewrite-proved")):
            mine = [ob for ob in obligations if ob["kind"] == kind]
            if kind == "equiv" and not has_ref:
                self.add(check_name, True, "no frozen reference")
                continue
            if kind == "prop" and not props:
                self.add(check_name, True, "no properties frozen")
                self.loosenings.append("no properties frozen")
                continue
            bad = []
            for ob in mine:
                fn = ob["b"] if kind == "prop" else ob["a"]
                proved_fns.add(fn)
                if ob.get("error"):
                    bad.append(f"{ob['a']} for {ob['b']}: {ob['error'].splitlines()[0]}")
                elif not ob.get("theorem"):
                    bad.append(f"no theorem states {ob['statement']}")
                else:
                    extra = [a for a in ob.get("axioms", []) if a not in std]
                    if extra:
                        bad.append(f"{ob['theorem']} uses {', '.join(extra)}"
                                   + (" (a sorry)" if "sorryAx" in extra else "")
                                   + (" (native_decide trusts the compiler)" if any("ofReduceBool" in a or "trustCompiler" in a for a in extra) else ""))
            what = "properties" if kind == "prop" else "functions equal to the frozen reference"
            self.add(check_name, not bad, f"{len(mine) - len(bad)}/{len(mine)} {what} proved, standard axioms only"
                     if not bad else bad[0], bad[1:],
                     fix="" if not bad else ("write the theorem in Proofs.lean, about the very function the worker calls"
                                             if any("no theorem" in b for b in bad) else ""))
        swaps = []
        for name in sorted(proved_fns):
            f = fns.get(name, {})
            for a, b in f.get("implemented_by", []):
                swaps.append(f"{name}: {a} runs {b} (@[implemented_by])")
            for x in f.get("partial", []):
                swaps.append(f"{name}: {x} is partial, so the proof sees none of the code that runs")
            for x in f.get("unsafe", []):
                swaps.append(f"{name}: {x} is unsafe")
            for x in f.get("extern", []):
                swaps.append(f"{name}: {x} is @[extern]")
        self.add("runs-proved-code", not swaps,
                 "the code that runs is the code that was proved" if not swaps else swaps[0], swaps[1:],
                 fix="" if not swaps else "remove the swap: a theorem is about the definition, not about what replaces it")

    def check_text(self, cases, props, frozen, has_ref):
        u = self.unit
        found = sources.forbidden(u.port_dir)
        self.add("sources", not found, "nothing in the port runs code while compiling or names lean-anything's files"
                 if not found else found[0], found[1:])
        lits, escapes = sources.literals(u.port_dir, u.source, cases)
        if escapes:
            self.loosenings.append(f"{escapes} literals let through")
        self.add("literals", not lits, "no recorded result spelled in the port" if not lits else lits[0], lits[1:],
                 fix="" if not lits else f"compute it; if the logic really needs it, comment `-- {sources.LITERAL_ESCAPE} <reason>` on its line")
        props_file = u.port_dir / "Props.lean"
        if props:
            same = props_file.exists() and sha256_file(props_file) == frozen.get("props_sha256")
            self.add("props-frozen", same, f"{plural(len(props), 'property', 'properties')}, unchanged since frozen" if same else
                     "Props.lean changed since the properties were frozen",
                     fix="" if same else "restore Props.lean, or freeze again with `lean-anything props` (your decision)")
        else:
            self.add("props-frozen", True, "no properties frozen")
        ref = frozen.get("reference")
        if has_ref:
            same = ref is not None and sha256_file(u.port_dir / "Reference.lean") == ref.get("sha256")
            self.add("reference-frozen", same, "Reference.lean unchanged since frozen" if same else
                     ("Reference.lean changed since it was frozen" if ref else "Reference.lean was not written by `lean-anything freeze`"))
        elif ref:
            self.add("reference-frozen", False, "the frozen reference port/Reference.lean is missing")

    # ---------------------------------------------------------------------
    def finish(self, stop: bool = False, rec_hash=None, props=None, frozen=None) -> int:
        failed = [c.name for c in self.checks if not c.ok]
        not_run = [c.name for c in self.checks if not c.ok and c.detail == NOT_RUN]
        shown = [n for n in failed if n not in not_run]
        verdict = "PASS" if not failed else (
            f"FAIL ({', '.join(shown)}" + (f"; {len(not_run)} checks not run" if not_run else "") + ")")
        first = f"gate: {verdict}" + (f" [{'; '.join(self.loosenings)}]" if self.loosenings else "")
        if self.opts.as_json:
            print(json.dumps({"pass": not failed, "verdict": verdict, "loosenings": self.loosenings,
                              "checks": [c.__dict__ for c in self.checks]}, indent=2, ensure_ascii=False))
        else:
            print(first)
            print()
            for c in self.checks:
                print(f"  {'ok  ' if c.ok else 'FAIL'}  {c.name}: {c.detail}")
                for l in c.lines:
                    print(f"        {l}")
                if c.fix and not c.ok:
                    print(f"        fix: {c.fix}")
        if not failed and rec_hash and self.opts.update_baseline:
            u = self.unit
            write_json(u.gate_path, {
                "tool": __version__,
                "passed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "recording": {"sha256": rec_hash},
                "known_diffs": len(u.known_diffs()),
                "props": props or [],
                "props_sha256": (frozen or {}).get("props_sha256"),
                "reference_sha256": (frozen or {}).get("reference", {}).get("sha256"),
                "held_out_seed": self.seed,
                "port_sha256": port_hash(u),
            })
            if not self.opts.as_json:
                print(f"\ngate: wrote {u.gate_path.relative_to(u.project)}: commit it, so the next gate compares with it")
        return 0 if not failed else 1


def cmd_gate(unit: Unit, opts: Options) -> int:
    return Gate(unit, opts).run()
