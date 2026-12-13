"""`bridge`: set up a unit for some functions of a source file: unit.json, and a Lean package with
a stub for each function that the agent replaces with the port."""

from __future__ import annotations

import os
from pathlib import Path

from . import leanbuild, pytypes
from .languages import Python, for_file
from .unit import PROJECT_DIR, Unit, UnitError, write_json

GITIGNORE_UNIT = "port/.lake/\nport/LeanAnythingGen/\nport/lakefile.toml\nport/lean-toolchain\nport/lake-manifest.json\nruntime/\n"
GITIGNORE_PROJECT = ".lib/\n"


def raises_in(source: Path, name: str) -> bool:
    """Whether a Python function's own code has a raise or an assert."""
    return Python().raises_in(source, name, {})


def stub(f: dict, source_rel: str, lang=Python()) -> str:
    params = " ".join(f"({leanbuild.lean_name(p['lean_name'])} : {pytypes.lean_type(p['type'])})" for p in f["params"])
    ret = pytypes.lean_type(f["returns"])
    if f["raises"]:
        ret = f"Except {lang.exception_type} {pytypes.atom(f['returns'])}"
    py_params = ", ".join(
        f"{p['name']}: {pytypes.python_type(p['type'])}" + (" = …" if "default" in p else "") for p in f["params"])
    name = leanbuild.lean_name(f["lean"].split(".", 1)[1])
    head = f"def {name} {params} : {ret} :=" if params else f"def {name} : {ret} :="
    return (f"/-- Port of `{f['python']}` in `{source_rel}`.\n"
            f"{lang.label}: `{f['python']}({py_params}) -> {pytypes.python_type(f['returns'])}` -/\n"
            f"{head}\n  sorry -- lean-anything: stub. Replace it with the port.\n")


PORT_HEADER = """import LeanAnything
open LeanAnything

/-!
The port. Write each function so it does what the original does: same results, same exception
classes (return `Except {exc} α` and `throw {{ type := "{example}", message := "..." }}`).

Rules the gate checks:
- keep the names and argument types of the functions below: the worker calls them;
- no `sorry`, no input or output, and no `@[implemented_by]`, `@[extern]`, `unsafe` or
  `partial` in a function that has a theorem;
- never spell an answer from the recording: the gate tries inputs the recording does not have.
-/

namespace Port

{stubs}
end Port
"""

PROPS_TEMPLATE = """import Port
open LeanAnything

/-!
Properties: what each function must do, written down before the port is proved.

A property takes a function's arguments and then its result, and is a decidable `Prop`:

    def noAngleBrackets (s : String) (quote : Bool) (out : String) : Prop :=
      '<' ∉ out.toList ∧ '>' ∉ out.toList

`lean-anything props <unit> escape:noAngleBrackets` checks it against every recorded answer of
the original, then freezes this file. The gate then needs a theorem in Proofs.lean stating
exactly `∀ s quote, Props.noAngleBrackets s quote (Port.escape s quote)`.
-/

namespace Props

end Props
"""

PROOFS_TEMPLATE = """import Props
open LeanAnything

/-!
Theorems. For each frozen property `Props.p` of a function `f`, a theorem stating exactly
`∀ xs, Props.p xs (Port.f xs)`. After `lean-anything freeze`, also `∀ xs, Port.f xs = Reference.f xs`
for each function. Any name works. Only Lean's standard axioms are allowed: no `sorry` and no
`native_decide`.
-/

namespace Proofs

end Proofs
"""


def cmd_bridge(file: str, fns: list[str], *, name: str | None = None, types: list[str] | None = None,
               force: bool = False, build: bool = True, project: Path | None = None) -> int:
    project = (project or Path.cwd()).resolve()
    source = Path(file).resolve()
    if not source.exists():
        print(f"bridge: no file {file}")
        return 1
    lang = for_file(source)
    if lang is None:
        print(f"bridge: lean-anything reads Python, JavaScript, TypeScript, Ruby and Go files; {source.name} is none of them")
        return 1
    try:
        source_rel = source.relative_to(project).as_posix()
    except ValueError:
        print(f"bridge: {file} is outside the project {project}: run lean-anything from the project's folder")
        return 1
    name = name or fns[0]
    unit_dir = project / PROJECT_DIR / name
    if (unit_dir / "unit.json").exists() and not force:
        print(f"bridge: {unit_dir.relative_to(project)} exists (pass --force to set it up again)")
        return 1
    try:
        import_root, module = lang.locate(source, project)
    except ValueError as e:
        print(f"bridge: {e}")
        return 1
    unit_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "version": 1,
        "name": name,
        **({"language": lang.name} if lang.name != "python" else {}),
        "source": source_rel,
        "import_root": Path(os.path.relpath(import_root, project)).as_posix(),
        "module": module,
        "functions": [],
        "timeout": 10.0,
        "compare": {"messages": lang.compare_messages},
        "bridging": fns,
    }
    write_json(unit_dir / "unit.json", data)
    unit = Unit(unit_dir)
    del data["bridging"]

    overrides = {}
    for text in types or []:
        fn_name, params, ret = pytypes.parse_signature(text)
        overrides[fn_name] = (dict(params), ret)

    problems = []
    try:
        driver = unit.driver()
    except UnitError as e:
        print(f"bridge: {e}")
        return 1
    try:
        for fn in fns:
            sig = driver.request({"op": "signature", "fn": fn})
            if "protocol_error" in sig:
                problems.append(f"{fn}: {sig['protocol_error']}")
                continue
            o_params, o_ret = overrides.get(fn, ({}, None))
            declared = lang.declared_types(source, fn) or ({}, None)
            params = []
            for p in sig["params"]:
                if p["kind"] in ("VAR_POSITIONAL", "VAR_KEYWORD"):
                    problems.append(f"{fn}: *{p['name']} and **{p['name']} parameters are not supported yet")
                    continue
                t = lang.adapt(o_params.get(p["name"]) or declared[0].get(p["name"]) or p["type"])
                params.append({"name": p["name"], "lean_name": p["name"], "type": t,
                               **({"default": p["default"]} if "default" in p else {})})
                problems += [f"{fn}: {x}" for x in pytypes.problems(t, f"parameter {p['name']}")]
                if (nt := pytypes.nested_tuple_problem(t)) and t["t"] != "missing":
                    problems.append(f"{fn}: parameter {p['name']} is {nt}, which has no Lean counterpart yet")
            ret = lang.adapt(o_ret or declared[1] or sig["returns"])
            problems += [f"{fn}: {x}" for x in pytypes.problems(ret, "the return value")]
            if (nt := pytypes.nested_tuple_problem(ret)) and ret["t"] != "missing":
                problems.append(f"{fn}: the return value is {nt}, which has no Lean counterpart yet")
            for extra in set(o_params) - {p["name"] for p in sig["params"]}:
                problems.append(f"{fn}: --types names a parameter {extra} the function does not have")
            data["functions"].append({
                "python": fn, "lean": f"Port.{lang.lean_name(fn)}", "params": params, "returns": ret,
                "raises": lang.raises_in(source, fn, sig), "domain": {},
            })
    finally:
        driver.close()
    if problems:
        for p in problems:
            print(f"bridge: {p}")
        if any("no type annotation" in p for p in problems):
            print("bridge: give the types with --types \"name(a: int, b: str) -> bool\""
                  + ("" if lang.name == "python" else
                     f" ({lang.label} has no types the driver can read; the notation is lean-anything's, "
                     "see docs/units.md)"))
        (unit_dir / "unit.json").unlink()
        return 1

    write_json(unit_dir / "unit.json", data)
    unit = Unit(unit_dir)
    port = unit.port_dir
    port.mkdir(exist_ok=True)
    stubs = "\n".join(stub(f, source_rel, lang) for f in data["functions"])
    if not (port / "Port.lean").exists() or force:
        (port / "Port.lean").write_text(PORT_HEADER.format(stubs=stubs, exc=lang.exception_type,
                                                           example=lang.example_exception))
    if not (port / "Props.lean").exists():
        (port / "Props.lean").write_text(PROPS_TEMPLATE)
    if not (port / "Proofs.lean").exists():
        (port / "Proofs.lean").write_text(PROOFS_TEMPLATE)
    (unit_dir / ".gitignore").write_text(GITIGNORE_UNIT)
    (project / PROJECT_DIR / ".gitignore").write_text(GITIGNORE_PROJECT)

    print(f"bridge: {unit_dir.relative_to(project)} for {', '.join(fns)} from {source_rel} "
          f"({lang.label}{f', module {module}' if lang.name == 'python' else ''})")
    for f in data["functions"]:
        sig = ", ".join(f"{p['name']} : {pytypes.lean_type(p['type'])}" for p in f["params"])
        ret = pytypes.lean_type(f["returns"])
        if f["raises"]:
            ret = f"Except {lang.exception_type} {pytypes.atom(f['returns'])}"
        print(f"  {f['lean']} ({sig}) : {ret}")
    if lang.name == "javascript" and any(pytypes.python_type(p["type"]).startswith("float")
                                         for f in data["functions"] for p in f["params"]):
        print("bridge: note: a TypeScript number is a Lean Float. If a number only ever holds integers, "
              "say so with --types (int), so the port can use Int")
    if build:
        print("bridge: building the port's Lean package (the first build fetches nothing, but compiles the library)...")
        r = leanbuild.build_worker(unit)
        if not r.ok:
            print("bridge: the stub package does not build:")
            print(r.errors())
            return 1
        print("bridge: built. Next: lean-anything record " + str(unit_dir.relative_to(project)))
    return 0
