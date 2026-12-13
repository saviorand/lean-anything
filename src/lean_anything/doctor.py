"""`doctor`: check what lean-anything needs, with the fix for each problem."""

from __future__ import annotations

import shutil
import subprocess
import sys

from . import __version__
from .leanbuild import TOOLCHAIN
from .unit import python_for_originals


def run(argv: list[str]) -> tuple[bool, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def cmd_doctor() -> int:
    ok = True
    print(f"lean-anything {__version__} (running on Python {sys.version.split()[0]})")
    for tool in ("elan", "lake"):
        if shutil.which(tool):
            print(f"  ok    {tool}: {shutil.which(tool)}")
        else:
            ok = False
            print(f"  FAIL  {tool} is not on PATH: install elan, https://github.com/leanprover/elan")
    if shutil.which("elan"):
        good, out = run(["elan", "toolchain", "list"])
        name = TOOLCHAIN.replace("leanprover/lean4:", "")
        if good and name in out:
            print(f"  ok    Lean toolchain {TOOLCHAIN} is installed")
        else:
            print(f"  note  Lean toolchain {TOOLCHAIN} is not installed yet: the first build downloads it "
                  f"(or run `elan toolchain install {TOOLCHAIN}`)")
    py = python_for_originals()
    good, out = run([py, "-c", "import sys; print(sys.version.split()[0])"])
    if good:
        major, minor = (int(x) for x in out.split(".")[:2])
        if (major, minor) < (3, 10):
            ok = False
            print(f"  FAIL  the originals run on {py} (Python {out}): lean-anything needs Python 3.10 or newer. "
                  "Set LEAN_ANYTHING_PYTHON")
        else:
            print(f"  ok    the originals run on {py} (Python {out}); set LEAN_ANYTHING_PYTHON to choose another")
    else:
        ok = False
        print(f"  FAIL  cannot run {py}: {out}. Set LEAN_ANYTHING_PYTHON to your project's Python")
    from .languages import LANGUAGES
    for lang in LANGUAGES.values():
        if lang.name == "python":
            continue
        good, version = lang.version()
        mark = "ok   " if good else "note "
        need = "" if good else f": needed only for {lang.label} units"
        print(f"  {mark} {lang.label}: {' '.join(lang.command())} ({version}){need}; set {lang.env_var} to choose another")
    return 0 if ok else 1
