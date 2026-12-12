"""`analyze`: which functions of a Python file can be ported today, and what stays in Python.
It reads the source only: it runs nothing and needs no model."""

from __future__ import annotations

import ast
from pathlib import Path

from . import pytypes

IO_CALLS = {"print", "open", "input", "exec", "eval", "breakpoint", "exit", "quit"}
IO_MODULES = {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "requests", "urllib", "http",
              "random", "time", "datetime", "logging", "threading", "asyncio", "sqlite3", "tempfile"}
LIBRARY_NOTES = {
    "re": "regular expressions (Lean's standard library has none: the port reimplements the matching)",
    "json": "JSON (Lean has Lean.Json, but the port may not import Lean: reimplement the part it uses)",
    "math": "math (Lean's Float has sqrt, exp, log, sin, ...; integer math is exact in Lean)",
    "itertools": "itertools (write the iteration out in Lean)",
    "functools": "functools",
    "collections": "collections (Lean has HashMap and RBMap in Std)",
    "unicodedata": "Unicode tables (Lean has none beyond basic character classes)",
    "decimal": "decimal arithmetic (no Lean counterpart)",
    "fractions": "fractions (Lean's Rat lives in Batteries)",
}


def module_names(tree: ast.Module) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module.split(".")[0])
    return out


def analyze_function(fn: ast.FunctionDef | ast.AsyncFunctionDef, top_names: set[str],
                     imported: set[str]) -> tuple[str, list[str], list[str]]:
    blockers, notes = [], []
    if isinstance(fn, ast.AsyncFunctionDef):
        blockers.append("async functions stay in Python")
    a = fn.args
    if a.vararg or a.kwarg:
        blockers.append("*args and **kwargs are not supported yet")
    untyped = []
    for p in a.posonlyargs + a.args + a.kwonlyargs:
        t = pytypes.from_ast(p.annotation)
        if t["t"] == "missing":
            untyped.append(p.arg)
        else:
            blockers += pytypes.problems(t, f"parameter {p.arg}")
            if (nt := pytypes.nested_tuple_problem(t)):
                blockers.append(f"parameter {p.arg} is {nt}")
    ret = pytypes.from_ast(fn.returns)
    if ret["t"] == "missing":
        untyped.append("the return value")
    else:
        blockers += pytypes.problems(ret, "the return value")
    calls_io, uses_io_modules, calls_local, raises = set(), set(), set(), False
    for node in ast.walk(fn):
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            blockers.append("generators (yield) stay in Python")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            blockers.append("it changes state outside itself (global/nonlocal)")
        elif isinstance(node, (ast.Raise, ast.Assert)):
            raises = True
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                if f.id in IO_CALLS:
                    calls_io.add(f.id)
                if f.id in top_names and f.id != fn.name:
                    calls_local.add(f.id)
            elif isinstance(f, ast.Attribute):
                base = f.value
                while isinstance(base, ast.Attribute):
                    base = base.value
                if isinstance(base, ast.Name) and base.id in IO_MODULES & imported:
                    uses_io_modules.add(base.id)
    if calls_io:
        blockers.append(f"it calls {', '.join(sorted(calls_io))}: a port computes a result and does nothing else")
    if uses_io_modules:
        blockers.append(f"it uses {', '.join(sorted(uses_io_modules))}, which does input, output or depends on the clock")
    if untyped and not blockers:
        notes.append(f"no type annotation for {', '.join(untyped)}: give them with bridge --types")
    if raises:
        notes.append("it raises: the port returns Except PyExc and throws the same exception classes")
    if calls_local:
        notes.append(f"it calls {', '.join(sorted(calls_local))} of the same module: port them in the same unit "
                     "or inline them")
    verdict = "stays in Python" if blockers else ("needs types" if untyped else "ready")
    return verdict, sorted(set(blockers), key=blockers.index), notes


def cmd_analyze(file: str) -> int:
    path = Path(file)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as e:
        print(f"analyze: cannot read {file}: {e}")
        return 1
    imported = module_names(tree)
    fns = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    top = {n.name for n in fns}
    print(f"analyze: {file}: {len(fns)} function{'' if len(fns) == 1 else 's'}"
          + (f", {len(classes)} class{'' if len(classes) == 1 else 'es'}" if classes else ""))
    ready = []
    for fn in fns:
        verdict, blockers, notes = analyze_function(fn, top, imported)
        print(f"\n  {fn.name}: {verdict}")
        for b in blockers:
            print(f"    - {b}")
        for n in notes:
            print(f"    · {n}")
        if verdict != "stays in Python":
            ready.append(fn.name)
    if classes:
        print(f"\n  classes stay in Python for now: {', '.join(classes)} (lean-anything ports functions)")
    libs = [LIBRARY_NOTES[m] for m in sorted(imported) if m in LIBRARY_NOTES]
    if libs:
        print("\n  the module uses:")
        for l in libs:
            print(f"    · {l}")
    if ready:
        print(f"\nanalyze: next: lean-anything bridge {file} {' '.join(ready)}")
    else:
        print("\nanalyze: nothing here can be ported today")
    return 0
