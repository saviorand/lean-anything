"""Building the port. lean-anything owns everything around the port's own Lean files: its
lakefile, its copy of the LeanAnything library, the worker's `main` and the audit. They are
written fresh before every build, so editing them changes nothing."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .unit import Unit

LIB_SRC = Path(__file__).resolve().parent / "lean"
TOOLCHAIN = (LIB_SRC / "lean-toolchain").read_text().strip()
GEN_DIR = "LeanAnythingGen"
PORT_FILES = ("Port.lean", "Props.lean", "Proofs.lean", "Reference.lean")


@dataclass
class BuildResult:
    ok: bool
    log: str

    def errors(self, limit: int = 40) -> str:
        """The error messages of the log, without Lake's progress and trace lines."""
        out, keep = [], False
        for line in self.log.splitlines():
            head = line.lstrip("✖✔⚠ ")
            if head.startswith("error"):
                keep = True
            elif head.startswith(("warning", "info", "trace", "[")) or line.startswith(("✔", "⚠", "✖")):
                keep = False
            if keep and not head.startswith("error: build failed"):
                out.append(line)
        if not out:
            out = [l for l in self.log.splitlines() if not l.startswith("trace")]
        return "\n".join(out[:limit])


def lib_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and ".lake" not in p.parts
                  and p.name != "lake-manifest.json")


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in lib_files(root):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def refresh_lib(dest: Path) -> None:
    """Make dest an exact copy of the shipped LeanAnything library, keeping its build cache."""
    dest.mkdir(parents=True, exist_ok=True)
    if dest.exists() and tree_hash(dest) == tree_hash(LIB_SRC):
        return
    for p in lib_files(dest):
        p.unlink()
    for p in lib_files(LIB_SRC):
        target = dest / p.relative_to(LIB_SRC)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)


def port_modules(unit: Unit) -> dict[str, bool]:
    d = unit.port_dir
    return {f[:-5]: (d / f).exists() for f in PORT_FILES}


def lakefile(unit: Unit) -> str:
    d = unit.port_dir
    have = port_modules(unit)
    port_globs = ["Port"] + [m for m in ("Props", "Reference") if have[m]]
    if (d / "Port").is_dir():
        port_globs.append("Port.+")
    proof_globs = ["Proofs"] if have["Proofs"] else []
    if (d / "Proofs").is_dir():
        proof_globs.append("Proofs.+")
    lines = [
        "# Written by lean-anything before every build: edits here are overwritten.",
        "# Add Lean dependencies under \"lean_requires\" in ../unit.json instead.",
        'name = "port"',
        'version = "0.1.0"',
        f'defaultTargets = {json.dumps(["Port"] + (["Proofs"] if proof_globs else []) + ["worker"])}',
        "",
        "# A property takes every argument of its function, used or not.",
        "[leanOptions]",
        'linter.unusedVariables = false',
        "",
        "[[require]]",
        'name = "leananything"',
        'path = "../../.lib"',
    ]
    for req in unit.data.get("lean_requires", []):
        lines += ["", "[[require]]"]
        for k in ("name", "scope", "git", "rev", "path"):
            if k in req:
                lines.append(f"{k} = {json.dumps(req[k])}")
    lines += ["", "[[lean_lib]]", 'name = "Port"', f"globs = {json.dumps(port_globs)}"]
    if proof_globs:
        lines += ["", "[[lean_lib]]", 'name = "Proofs"', f"globs = {json.dumps(proof_globs)}"]
    lines += ["", "[[lean_exe]]", 'name = "worker"', f'root = "{GEN_DIR}.Worker"', ""]
    return "\n".join(lines)


def lean_name(name: str) -> str:
    """A Lean name in source, with «» around components that are not plain identifiers."""
    parts = []
    for comp in name.split("."):
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_']*", comp) and comp not in LEAN_KEYWORDS:
            parts.append(comp)
        else:
            parts.append(f"«{comp}»")
    return ".".join(parts)


LEAN_KEYWORDS = {
    "at", "by", "do", "else", "end", "for", "from", "fun", "have", "if", "import", "in",
    "instance", "let", "match", "mut", "namespace", "open", "return", "section", "show", "then",
    "theorem", "def", "try", "catch", "finally", "unless", "where", "with", "structure",
    "inductive", "class", "deriving", "variable", "universe", "axiom", "example", "abbrev",
    "break", "continue", "local", "private", "protected", "partial", "unsafe", "macro",
    "syntax", "notation", "mutual", "noncomputable", "Type", "Prop", "Sort", "this", "calc",
    "suffices", "obtain", "nomatch", "nofun", "termination_by", "decreasing_by",
}


def reference_name(lean: str) -> str:
    return "Reference." + lean.split(".", 1)[1] if lean.startswith("Port.") else "Reference." + lean


def worker_source(unit: Unit, props: list[dict]) -> str:
    have = port_modules(unit)
    imports = ["LeanAnything", "Port"] + [m for m in ("Props", "Reference") if have[m]]
    out = [f"-- Written by lean-anything before every build: edits here are overwritten.",
           *(f"import {m}" for m in imports), "open LeanAnything", "", "def fns : List Fn := ["]
    entries = []
    for f in unit.functions:
        n = len(f["params"])
        targets = [(f["python"], f["lean"])]
        if have["Reference"]:
            targets.append(("ref:" + f["python"], reference_name(f["lean"])))
        for label, lean in targets:
            args = " ".join(f"(← fromWire a{i})" for i in range(n))
            pat = ", ".join(f"a{i}" for i in range(n))
            entries.append(
                f"  {{ name := {json.dumps(label)}, call := fun args => do\n"
                f"      let [{pat}] ← takeArgs {n} args | throw \"unreachable\"\n"
                f"      pure (toOutcome ({lean_name(lean)} {args})) }}"
                if n else
                f"  {{ name := {json.dumps(label)}, call := fun args => do\n"
                f"      let [] ← takeArgs 0 args | throw \"unreachable\"\n"
                f"      pure (toOutcome {lean_name(lean)}) }}"
            )
    out.append(",\n".join(entries))
    out += ["]", "", "def props : List PropCheck := ["]
    pentries = []
    for p in props:
        f = unit.function(p["function"])
        n = len(f["params"])
        pat = ", ".join([f"a{i}" for i in range(n)])
        args = " ".join(f"(← fromWire a{i})" for i in range(n))
        pentries.append(
            f"  {{ name := {json.dumps(p['name'])}, check := fun args out => do\n"
            f"      let [{pat}] ← takeArgs {n} args | throw \"unreachable\"\n"
            f"      pure (@decide ({lean_name(p['name'])} {args} (← fromOutcome out))\n"
            f"        (by first | infer_instance | (unfold {lean_name(p['name'])}; infer_instance) "
            f"| (unfold {lean_name(p['name'])}; split <;> infer_instance))) }}"
        )
    out.append(",\n".join(pentries))
    out += ["]", "", "def main : IO Unit := serve fns props", ""]
    return "\n".join(out)


def audit_source(unit: Unit, props: list[dict], equivs: list[tuple[str, str]]) -> str:
    have = port_modules(unit)
    imports = ["LeanAnything.Audit", "Port"] + [m for m in ("Props", "Proofs", "Reference") if have[m]]
    fns = [f["lean"] for f in unit.functions]
    if have["Reference"]:
        fns += [reference_name(f["lean"]) for f in unit.functions]
    fn_list = ", ".join(f"`{lean_name(n)}" for n in fns)
    prop_list = ", ".join(f"(`{lean_name(p['name'])}, `{lean_name(unit.function(p['function'])['lean'])})" for p in props)
    eq_list = ", ".join(f"(`{lean_name(a)}, `{lean_name(b)})" for a, b in equivs)
    return "\n".join([
        "-- Written by lean-anything before every audit: edits here are overwritten.",
        *(f"import {m}" for m in imports),
        "#eval LeanAnything.Audit.run {",
        f"  functions := [{fn_list}],",
        f"  props := [{prop_list}],",
        f"  equivs := [{eq_list}] }}",
        "",
    ])


def write_scaffold(unit: Unit, props: list[dict] | None = None,
                   equivs: list[tuple[str, str]] | None = None) -> None:
    props = unit.frozen.get("props", []) if props is None else props
    refresh_lib(unit.lib_dir)
    d = unit.port_dir
    (d / GEN_DIR).mkdir(parents=True, exist_ok=True)
    (d / "lean-toolchain").write_text(TOOLCHAIN + "\n")
    (d / "lakefile.toml").write_text(lakefile(unit))
    (d / GEN_DIR / "Worker.lean").write_text(worker_source(unit, props))
    (d / GEN_DIR / "Audit.lean").write_text(audit_source(unit, props, equivs or []))
    manifest = d / "lake-manifest.json"
    if manifest.exists():
        manifest.unlink()  # paths and requirements come from the lakefile written above


def lake(unit: Unit, *args: str, timeout: int = 3600) -> BuildResult:
    try:
        r = subprocess.run(["lake", *args], cwd=unit.port_dir, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return BuildResult(False, "lake is not on PATH: install elan (https://github.com/leanprover/elan)")
    except subprocess.TimeoutExpired:
        return BuildResult(False, f"lake {' '.join(args)} took more than {timeout} s")
    return BuildResult(r.returncode == 0, r.stdout + r.stderr)


def build_worker(unit: Unit, props: list[dict] | None = None) -> BuildResult:
    write_scaffold(unit, props)
    return lake(unit, "build", "worker")


def build_all(unit: Unit, props: list[dict] | None = None,
              equivs: list[tuple[str, str]] | None = None) -> BuildResult:
    write_scaffold(unit, props, equivs)
    r = lake(unit, "build")
    if not r.ok:
        return r
    r2 = lake(unit, "build", "+LeanAnything.Audit")
    return BuildResult(r2.ok, r.log + r2.log)


def run_audit(unit: Unit) -> dict:
    r = lake(unit, "env", "lean", f"{GEN_DIR}/Audit.lean", timeout=1800)
    for line in r.log.splitlines():
        if line.startswith("LEAN_ANYTHING_AUDIT "):
            return json.loads(line[len("LEAN_ANYTHING_AUDIT "):])
    raise RuntimeError("the audit printed no result:\n" + BuildResult(False, r.log).errors())
