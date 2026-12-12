"""`enable` and `disable`: switch callers of the original to the port, and back.

`enable` adds one marked block at the end of the original module. The block wraps each ported
function, so every caller, including `from module import f`, gets the port. `disable` removes
the block. Nothing else in the file changes."""

from __future__ import annotations

import os
import re
import shutil

from . import sources
from .unit import RUNTIME_DIR, Unit, read_json, sha256_file

BEGIN = "# >>> lean-anything: {name}"
END = "# <<< lean-anything: {name}"


def port_hash(unit: Unit) -> str:
    import hashlib

    h = hashlib.sha256()
    for f in sources.port_files(unit.port_dir):
        h.update(f.relative_to(unit.port_dir).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def block(unit: Unit) -> str:
    rel = os.path.relpath(unit.path, unit.source.parent).replace(os.sep, "/")
    var = f"_lean_anything_port_{re.sub(r'[^0-9A-Za-z_]', '_', unit.name)}"
    lines = [
        BEGIN.format(name=unit.name) + f" (switch back with: lean-anything disable {unit.path.relative_to(unit.project).as_posix()})",
        "def _lean_anything_load(unit):",
        "    import importlib.util, pathlib, sys",
        "    path = (pathlib.Path(__file__).resolve().parent / unit).resolve()",
        "    name = '_lean_anything_runtime_' + path.name",
        "    if name not in sys.modules:",
        "        spec = importlib.util.spec_from_file_location(",
        "            name, path / 'runtime' / '__init__.py', submodule_search_locations=[str(path / 'runtime')])",
        "        module = importlib.util.module_from_spec(spec)",
        "        sys.modules[name] = module",
        "        spec.loader.exec_module(module)",
        "    return sys.modules[name].Port(path, __name__)",
        f"{var} = _lean_anything_load({rel!r})",
    ]
    for f in unit.functions:
        lines.append(f"{f['python']} = {var}.wrap({f['python']}, {f['python']!r})")
    lines += ["del _lean_anything_load", END.format(name=unit.name)]
    return "\n".join(lines) + "\n"


def strip_block(text: str, name: str) -> tuple[str, bool]:
    pattern = re.compile(r"\n?" + re.escape(BEGIN.format(name=name)) + r".*?" + re.escape(END.format(name=name)) + r"\n?", re.S)
    new, n = pattern.subn("\n", text)
    if n:
        new = new.rstrip("\n") + "\n"
    return new, bool(n)


def cmd_enable(unit: Unit, force: bool = False) -> int:
    baseline = read_json(unit.gate_path)
    if not force:
        if baseline is None:
            print("enable: the gate has not passed yet: run `lean-anything gate` first")
            return 1
        if baseline.get("port_sha256") != port_hash(unit):
            print("enable: the port changed since the gate last passed: run `lean-anything gate` first")
            return 1
    if not unit.worker_path.exists():
        print("enable: the port is not built: run `lean-anything gate` first")
        return 1
    dest = unit.path / "runtime"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir()
    for name in ("__init__.py", "wire.py"):
        shutil.copy2(RUNTIME_DIR / name, dest / name)
    text = unit.source.read_text(encoding="utf-8")
    text, _ = strip_block(text, unit.name)
    unit.source.write_text(text.rstrip("\n") + "\n\n" + block(unit), encoding="utf-8")
    names = ", ".join(f["python"] for f in unit.functions)
    print(f"enable: {unit.data['source']} now calls the port for {names}. "
          f"Switch back with: lean-anything disable {unit.path.relative_to(unit.project).as_posix()}")
    print("enable: record and gate still run the original itself, never the port in its place")
    return 0


def cmd_disable(unit: Unit) -> int:
    text = unit.source.read_text(encoding="utf-8")
    new, found = strip_block(text, unit.name)
    if not found:
        print(f"disable: {unit.data['source']} has no lean-anything block for {unit.name}")
        return 1
    unit.source.write_text(new, encoding="utf-8")
    print(f"disable: {unit.data['source']} calls the original again")
    return 0


__all__ = ["cmd_enable", "cmd_disable", "port_hash", "sha256_file"]
