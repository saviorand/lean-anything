"""A unit: some functions of one source file (Python, JavaScript, TypeScript or Ruby), ported to Lean, and everything lean-anything
keeps about them in `lean-anything/<unit>/` of the user's project:

    unit.json          what is ported: the language, the source, the functions, their types and
                       input domains
    recording.jsonl    what the original did on every recorded call (written by `record`)
    known-diffs.jsonl  inputs where the port is meant to differ from the original, with reasons
    frozen.json        the frozen properties and reference (written by `props` and `freeze`)
    gate.json          the baseline of the last passing gate (commit it)
    port/              the Lean package: Port.lean, Props.lean, Proofs.lean, Reference.lean
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from . import procs

PROJECT_DIR = "lean-anything"
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime"


class UnitError(Exception):
    pass


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read_json(p: Path, default=None):
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p: Path, data) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def find_unit(arg: str) -> "Unit":
    p = Path(arg)
    for candidate in (p, Path(PROJECT_DIR) / arg):
        if (candidate / "unit.json").exists():
            return Unit(candidate)
    raise UnitError(f"no unit at {arg} (looked for {p}/unit.json and {PROJECT_DIR}/{arg}/unit.json)")


def python_for_originals() -> str:
    """The Python that runs the original: $LEAN_ANYTHING_PYTHON, the active virtualenv's, or
    python3 on PATH."""
    explicit = os.environ.get("LEAN_ANYTHING_PYTHON")
    if explicit:
        return explicit
    venv = os.environ.get("VIRTUAL_ENV")
    if venv:
        for name in ("bin/python", "Scripts/python.exe"):
            cand = Path(venv) / name
            if cand.exists():
                return str(cand)
    found = shutil.which("python3") or shutil.which("python")
    return found or sys.executable


class Unit:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.data = read_json(self.path / "unit.json")
        if self.data is None:
            raise UnitError(f"no unit.json in {self.path}")

    # Paths -----------------------------------------------------------------
    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def language(self):
        from .languages import by_name
        return by_name(self.data.get("language"))

    @property
    def project(self) -> Path:
        """The user's project: the folder that holds lean-anything/."""
        return self.path.parent.parent

    @property
    def lib_dir(self) -> Path:
        return self.path.parent / ".lib"

    @property
    def port_dir(self) -> Path:
        return self.path / "port"

    @property
    def source(self) -> Path:
        return (self.project / self.data["source"]).resolve()

    @property
    def import_root(self) -> Path:
        return (self.project / self.data["import_root"]).resolve()

    @property
    def module(self) -> str:
        return self.data["module"]

    @property
    def recording_path(self) -> Path:
        return self.path / "recording.jsonl"

    @property
    def known_diffs_path(self) -> Path:
        return self.path / "known-diffs.jsonl"

    @property
    def frozen_path(self) -> Path:
        return self.path / "frozen.json"

    @property
    def gate_path(self) -> Path:
        return self.path / "gate.json"

    @property
    def worker_path(self) -> Path:
        return self.port_dir / ".lake" / "build" / "bin" / "worker"

    # Contents --------------------------------------------------------------
    @property
    def functions(self) -> list[dict]:
        return self.data["functions"]

    def function(self, name: str) -> dict:
        for f in self.functions:
            if f["python"] == name:
                return f
        raise UnitError(f"{self.name} has no function {name}")

    @property
    def frozen(self) -> dict:
        return read_json(self.frozen_path, {}) or {}

    def save_frozen(self, data: dict) -> None:
        write_json(self.frozen_path, data)

    @property
    def timeout(self) -> float:
        return float(self.data.get("timeout", 10.0))

    @property
    def compare_messages(self) -> bool:
        return bool(self.data.get("compare", {}).get("messages", False))

    def save(self) -> None:
        write_json(self.path / "unit.json", self.data)

    def known_diffs(self) -> list[dict]:
        if not self.known_diffs_path.exists():
            return []
        out = []
        for line in self.known_diffs_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
        return out

    # Processes -------------------------------------------------------------
    def driver(self, *, python: str | None = None, with_port: bool = False) -> procs.JsonProcess:
        """A fresh process running the original."""
        argv = self.language.driver_argv(self, with_port=with_port)
        if python:
            argv[0] = python
        p = procs.JsonProcess(argv, cwd=str(self.project), name="the original", timeout=self.timeout, ready=True)
        p.start()
        if p.greeting is None or "import_error" in p.greeting:
            detail = (p.greeting or {}).get("import_error") or p.stderr_tail()
            p.kill()
            raise UnitError(f"cannot load {self.module} from {self.import_root} "
                            f"({self.language.label}): {detail}")
        return p

    def worker(self) -> procs.JsonProcess:
        if not self.worker_path.exists():
            raise UnitError(f"no worker at {self.worker_path}: the port is not built")
        return procs.JsonProcess([str(self.worker_path)], cwd=str(self.port_dir), name="the port",
                                 timeout=self.timeout)

    def domain(self, fn: str, param: str) -> dict:
        return self.function(fn).get("domain", {}).get(param, {})


def module_location(source: Path) -> tuple[Path, str]:
    """The folder to put on sys.path and the dotted module name for a .py file: packages (folders
    with __init__.py) are walked up."""
    source = source.resolve()
    parts = [source.stem]
    folder = source.parent
    while (folder / "__init__.py").exists():
        parts.insert(0, folder.name)
        folder = folder.parent
    return folder, ".".join(parts)
