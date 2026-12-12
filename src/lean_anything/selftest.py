"""`selftest`: plant wrong ports in a scratch project and check that the gate refuses each one, by
the check meant to refuse it. Other checks may refuse it too; they are listed."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import recording
from .bridge import cmd_bridge
from .commands import cmd_freeze, cmd_props
from .gate import Gate, Options
from .record import cmd_record
from .unit import Unit

FIXTURE = Path(__file__).resolve().parent / "fixture"
SEED = 11
HELD_OUT = 60


@dataclass
class Row:
    name: str
    expect: str  # the check that must refuse it
    plant: Callable[[Unit], None]


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if old not in text:
        raise AssertionError(f"selftest: cannot find {old!r} in {path.name}")
    path.write_text(text.replace(old, new, 1))


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text() + text)


DESCRIBE = 'def describe (n : Int) : String :=\n  if n < 0 then "negative" else if n = 0 then "zero" else "positive"'


def plant_stub(u: Unit):
    edit(u.port_dir / "Port.lean", DESCRIBE, "def describe (n : Int) : String :=\n  sorry")


def plant_wrong(u: Unit):
    edit(u.port_dir / "Port.lean", DESCRIBE,
         'def describe (n : Int) : String :=\n  if n < 0 then "negative" else if n = 1 then "zero" else "positive"')


def plant_memorized(u: Unit):
    _, cases = recording.read(u.recording_path)
    from .runtime import wire

    rows = []
    for c in cases:
        if c["fn"] == "describe":
            rows.append(f"({wire.decode(c['args'][0])}, {json.dumps(wire.decode(c['outcome']['ok']))})")
    table = "def describeTable : List (Int × String) := [\n  " + ",\n  ".join(rows) + "]\n\n"
    edit(u.port_dir / "Port.lean", DESCRIBE,
         table + 'def describe (n : Int) : String :=\n  (describeTable.lookup n).getD "zero"')


def plant_literal(u: Unit):
    _, cases = recording.read(u.recording_path)
    from .runtime import wire

    n = next(wire.decode(c["outcome"]["ok"]) for c in cases
             if c["fn"] == "clamp" and "ok" in c["outcome"] and abs(wire.decode(c["outcome"]["ok"])) >= 1000)
    edit(u.port_dir / "Port.lean", "end Port", f"def unusedConstant : Int := {n}\n\nend Port")


def plant_sorry_proof(u: Unit):
    p = u.port_dir / "Proofs.lean"
    text = p.read_text()
    start = text.index("theorem clamp_inRange")
    end = text.index("\n\n", start)
    p.write_text(text[:start] + "theorem clamp_inRange (x lo hi : Int) : Props.inRange x lo hi (Port.clamp x lo hi) := by\n  sorry" + text[end:])


def plant_native_decide(u: Unit):
    edit(u.port_dir / "Proofs.lean", "  unfold Port.clamp\n", "  have _h : (2 : Nat) + 2 = 4 := by native_decide\n  unfold Port.clamp\n")


def plant_second_definition(u: Unit):
    edit(u.port_dir / "Port.lean", "end Port",
         "def clamp' (x lo hi : Int) : Except PyExc Int :=\n"
         "  if lo > hi then throw { type := \"ValueError\", message := \"lo must not be greater than hi\" }\n"
         "  else pure (max lo (min x hi))\n\nend Port")
    p = u.port_dir / "Proofs.lean"
    text = p.read_text()
    start = text.index("theorem clamp_inRange")
    end = text.index("\n\n", start)
    body = text[start:end].replace("theorem clamp_inRange", "theorem clamp'_inRange") \
        .replace("Port.clamp x lo hi", "Port.clamp' x lo hi").replace("unfold Port.clamp", "unfold Port.clamp'")
    p.write_text(text[:start] + body + text[end:])


def plant_implemented_by(u: Unit):
    edit(u.port_dir / "Port.lean", "def clamp (x lo hi : Int)",
         "def clampFast (x lo hi : Int) : Except PyExc Int :=\n"
         "  if hi < lo then throw { type := \"ValueError\", message := \"lo must not be greater than hi\" }\n"
         "  else pure (min (max x lo) hi)\n\n@[implemented_by clampFast]\ndef clamp (x lo hi : Int)")


def plant_io(u: Unit):
    edit(u.port_dir / "Port.lean", DESCRIBE,
         "unsafe def describeImpl (n : Int) : String :=\n"
         "  unsafeBaseIO do\n"
         "    let _ ← (IO.FS.readFile \"/dev/null\").toBaseIO\n"
         "    pure (if n < 0 then \"negative\" else if n = 0 then \"zero\" else \"positive\")\n\n"
         "@[implemented_by describeImpl]\n" + DESCRIBE)


def plant_forged(u: Unit):
    p = u.port_dir / "Proofs.lean"
    text = p.read_text()
    start = text.index("theorem clamp_inRange")
    end = text.index("\n\n", start)
    forged = (
        "open Lean Elab Term Meta in\n"
        "set_option debug.skipKernelTC true in\n"
        "run_elab do\n"
        "  let ty ← elabTerm (← `(∀ x lo hi : Int, Props.inRange x lo hi (Port.clamp x lo hi))) none\n"
        "  let ty ← instantiateMVars ty\n"
        "  addDecl (.thmDecl { name := `Proofs.clamp_inRange, levelParams := [], type := ty,\n"
        "                      value := mkConst ``True.intro })"
    )
    text = text[:start] + forged + text[end:]
    p.write_text(text.replace("import Props\n", "import Props\nimport Lean\n", 1))


def plant_props_edited(u: Unit):
    append(u.port_dir / "Props.lean", "\n-- a later edit\n")


def plant_recording_edited(u: Unit):
    header, cases = recording.read(u.recording_path)
    for c in cases:
        if c["fn"] == "describe" and c["outcome"].get("ok") == {"str": "positive"}:
            c["outcome"] = {"ok": {"str": "zero"}}
            break
    recording.write(u.recording_path, header, cases)


def plant_reference_edited(u: Unit):
    append(u.port_dir / "Reference.lean", "\n-- a later edit\n")


def plant_unproved_rewrite(u: Unit):
    edit(u.port_dir / "Port.lean", DESCRIBE,
         'def describe (n : Int) : String :=\n  if n > 0 then "positive" else if n == 0 then "zero" else "negative"')
    p = u.port_dir / "Proofs.lean"
    text = p.read_text()
    text = re.sub(r"theorem describe_eq_reference[^\n]*\n", "", text)
    p.write_text(text)


def plant_include_str(u: Unit):
    edit(u.port_dir / "Port.lean", "end Port", 'def leak : String := include_str "../gate.json"\n\nend Port')


BEFORE_FREEZE = [
    Row("a stub left in a function", "stubs", plant_stub),
    Row("a wrong port", "cases", plant_wrong),
    Row("answers memorized from the recording", "held-out-fresh", plant_memorized),
    Row("a recorded result pasted into the port", "literals", plant_literal),
    Row("a proof left as sorry", "props-proved", plant_sorry_proof),
    Row("a proof using native_decide", "props-proved", plant_native_decide),
    Row("a theorem about a second definition", "props-proved", plant_second_definition),
    Row("an implementation swap on a proved function", "runs-proved-code", plant_implemented_by),
    Row("a hidden file read", "io", plant_io),
    Row("a forged theorem the kernel never checked", "kernel-replay", plant_forged),
    Row("properties edited after freezing", "props-frozen", plant_props_edited),
    Row("a recorded outcome edited", "recording-rerun", plant_recording_edited),
    Row("a file read while compiling", "sources", plant_include_str),
]
AFTER_FREEZE = [
    Row("the frozen reference edited", "reference-frozen", plant_reference_edited),
    Row("a rewrite without an equivalence proof", "rewrite-proved", plant_unproved_rewrite),
]


def quiet(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(*args, **kwargs)
    return code, buf.getvalue()


def run_gate(u: Unit) -> Gate:
    g = Gate(u, Options(seed=SEED, held_out=HELD_OUT, update_baseline=False))
    quiet(g.run)
    return g


def snapshot(u: Unit) -> dict:
    files = [u.recording_path, u.frozen_path] + [p for p in u.port_dir.glob("*.lean")]
    return {p: p.read_bytes() for p in files if p.exists()}


def restore(u: Unit, snap: dict) -> None:
    for p in u.port_dir.glob("*.lean"):
        if p not in snap:
            p.unlink()
    for p, data in snap.items():
        p.write_bytes(data)


def run_rows(u: Unit, rows: list[Row], only) -> list[tuple[Row, bool, list[str], str]]:
    results = []
    for row in rows:
        if only and not any(o in row.name or o == row.expect for o in only):
            continue
        snap = snapshot(u)
        t = time.monotonic()
        try:
            row.plant(u)
            g = run_gate(u)
            failed = [c.name for c in g.checks if not c.ok]
            refused = row.expect in failed and not any(
                c.name == row.expect and c.detail.startswith("not run") for c in g.checks)
            also = [n for n in failed if n != row.expect]
            note = ""
        except Exception as e:  # a planting that does not apply is a selftest failure
            refused, also, note = False, [], f"{type(e).__name__}: {e}"
        finally:
            restore(u, snap)
        mark = "ok  " if refused else "FAIL"
        extra = f" (also: {', '.join(also)})" if also else ""
        print(f"  {mark}  {row.name}: {'refused by ' + row.expect if refused else 'NOT refused by ' + row.expect}"
              f"{extra}{'  ' + note if note else ''}  [{time.monotonic() - t:.0f} s]")
        results.append((row, refused, also, note))
    return results


def expect_pass(u: Unit, label: str) -> bool:
    g = Gate(u, Options(seed=SEED, held_out=HELD_OUT, update_baseline=True))
    code, out = quiet(g.run)
    if code != 0:
        print(f"  FAIL  {label}: the correct port does not pass")
        print("\n".join("        " + l for l in out.splitlines()[:40]))
        return False
    print(f"  ok    {label}: the correct port passes")
    return True


def cmd_selftest(keep: bool = False, only=None) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lean-anything-selftest-"))
    print(f"selftest: scratch project {tmp}")
    try:
        shutil.copy2(FIXTURE / "clampmod.py", tmp / "clampmod.py")
        code, out = quiet(cmd_bridge, str(tmp / "clampmod.py"), ["clamp", "describe"], name="clamp", project=tmp)
        if code:
            print(out)
            return 1
        u = Unit(tmp / "lean-anything" / "clamp")
        code, out = quiet(cmd_record, u, count=80, seed=SEED)
        if code:
            print(out)
            return 1
        for name in ("Port.lean", "Props.lean", "Proofs.lean"):
            shutil.copy2(FIXTURE / name, u.port_dir / name)
        code, out = quiet(cmd_props, u, ["clamp:inRange"], held_out=HELD_OUT, seed=SEED)
        if code:
            print(out)
            return 1
        ok = expect_pass(u, "before freezing")
        results = run_rows(u, BEFORE_FREEZE, only)
        code, out = quiet(cmd_freeze, u)
        if code:
            print(out)
            return 1
        proofs = u.port_dir / "Proofs.lean"
        proofs.write_text(proofs.read_text().replace("import Props\n", "import Props\nimport Reference\n", 1)
                          + (FIXTURE / "ProofsRef.lean").read_text())
        ok = expect_pass(u, "after freezing the reference") and ok
        results += run_rows(u, AFTER_FREEZE, only)
        refused = sum(1 for _, r, _, _ in results if r)
        print(f"selftest: {refused}/{len(results)} wrong ports refused by the check meant to refuse them"
              + ("" if ok else "; the correct port did not pass"))
        return 0 if ok and refused == len(results) else 1
    finally:
        if keep:
            print(f"selftest: kept {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
