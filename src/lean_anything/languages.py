"""The languages lean-anything ports from. Each one says how to run the original (its driver, a
small program in that language that speaks the JSON protocol described in runtime/driver.py),
where a function's types come from, and whether a function raises.

Everything else (recording, held-out inputs, the Lean side, proofs, the gate) is shared.
"""

from __future__ import annotations

import ast
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

RUNTIME_DIR = Path(__file__).resolve().parent / "runtime"


class Language:
    name = ""
    label = ""                  # as people write it: "Python", "JavaScript"
    extensions: tuple[str, ...] = ()
    exception_type = "Exc"      # the Lean type a port that can raise returns `Except _ α` of
    example_exception = "Error"
    env_var = ""                # overrides the command that runs the original
    default_command: tuple[str, ...] = ()
    enable = False              # `enable` can switch callers in place
    from_tests = False          # `record --from-tests` can watch the original's test suite
    compare_messages = False    # the gate compares exception messages unless the unit says otherwise

    def command(self) -> list[str]:
        explicit = os.environ.get(self.env_var) if self.env_var else None
        return shlex.split(explicit) if explicit else list(self.default_command)

    def version(self) -> tuple[bool, str]:
        """Whether the command that runs the original works here, and its version or the error."""
        cmd = self.command()
        if not cmd or not shutil.which(cmd[0]):
            return False, f"{cmd[0] if cmd else self.name} is not on PATH"
        try:
            out = subprocess.run(cmd + ["--version"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)
        text = (out.stdout or out.stderr).strip().splitlines()
        return out.returncode == 0, text[0] if text else "no version"

    def locate(self, source: Path, project: Path) -> tuple[Path, str]:
        """The folder the original is loaded from and the name the driver loads it by."""
        return project, source.relative_to(project).as_posix()

    def driver_argv(self, unit, *, with_port: bool = False) -> list[str]:
        raise NotImplementedError

    def declared_types(self, source: Path, fn: str) -> tuple[dict, dict | None] | None:
        """Types written in the source, when the driver cannot see them: ({param: type}, return)."""
        return None

    def raises_in(self, source: Path, fn: str, sig: dict) -> bool:
        return bool(sig.get("raises"))

    def lean_name(self, fn: str) -> str:
        return fn

    def adapt(self, t: dict) -> dict:
        """A type as this language's values hold it (JavaScript numbers bound their integers)."""
        return t


# ---------------------------------------------------------------------------
# Python

class Python(Language):
    name = "python"
    label = "Python"
    extensions = (".py",)
    exception_type = "PyExc"
    example_exception = "ValueError"
    env_var = "LEAN_ANYTHING_PYTHON"
    enable = True
    from_tests = True

    def command(self) -> list[str]:
        from .unit import python_for_originals
        return [python_for_originals()]

    def locate(self, source: Path, project: Path) -> tuple[Path, str]:
        source = source.resolve()
        parts = [source.stem]
        folder = source.parent
        while (folder / "__init__.py").exists():
            parts.insert(0, folder.name)
            folder = folder.parent
        return folder, ".".join(parts)

    def driver_argv(self, unit, *, with_port: bool = False) -> list[str]:
        argv = self.command() + ["-I", str(RUNTIME_DIR / "driver.py"),
                                 "--root", str(unit.import_root), "--module", unit.module]
        if with_port:
            argv += ["--unit", str(unit.path)]
        return argv

    def raises_in(self, source: Path, fn: str, sig: dict) -> bool:
        """Whether the function's own code has a raise or an assert."""
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn:
                return any(isinstance(n, (ast.Raise, ast.Assert)) for n in ast.walk(node))
        return False


# ---------------------------------------------------------------------------
# JavaScript and TypeScript

MAX_SAFE = 2**53 - 1


class JavaScript(Language):
    name = "javascript"
    label = "JavaScript"
    extensions = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")
    example_exception = "RangeError"
    env_var = "LEAN_ANYTHING_NODE"
    default_command = ("node",)

    def driver_argv(self, unit, *, with_port: bool = False) -> list[str]:
        return self.command() + ["--disable-warning=ExperimentalWarning", str(RUNTIME_DIR / "driver.mjs"),
                                 "--root", str(unit.import_root), "--module", unit.module,
                                 "--unit", str(unit.path)]

    def declared_types(self, source: Path, fn: str):
        if source.suffix not in (".ts", ".mts", ".cts"):
            return None
        return ts_signature(source.read_text(encoding="utf-8"), fn)

    def adapt(self, t: dict) -> dict:
        """A JavaScript number holds integers exactly only up to 2^53 - 1, so an int that is not a
        bigint is a number in that range."""
        kind = t.get("t")
        if kind == "int" and "bits" not in t and "range" not in t and t.get("js") != "bigint":
            return {**t, "range": [-MAX_SAFE, MAX_SAFE]}
        if kind in ("list", "optional"):
            return {**t, "of": self.adapt(t["of"])}
        if kind == "tuple":
            return {**t, "of": [self.adapt(x) for x in t["of"]]}
        if kind == "dict":
            return {**t, "key": self.adapt(t["key"]), "value": self.adapt(t["value"])}
        return t


def split_top(text: str, sep: str) -> list[str]:
    """Split at `sep` outside brackets and strings."""
    out, depth, cur, quote = [], 0, [], None
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        elif ch == sep and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


TS_NAMES = {
    "string": {"t": "str"},
    "boolean": {"t": "bool"},
    "number": {"t": "float"},
    "bigint": {"t": "int", "js": "bigint"},
    "void": {"t": "none"},
    "undefined": {"t": "none"},
    "null": {"t": "none"},
    "Uint8Array": {"t": "bytes"},
    "Buffer": {"t": "bytes"},
}


def ts_type(text: str) -> dict:
    """A TypeScript type as a type expression. `number` is a float: pass --types to say a
    number only holds integers."""
    text = text.strip()
    parts = split_top(text, "|")
    if len(parts) > 1:
        rest = [p for p in parts if p not in ("null", "undefined")]
        if len(rest) == 1:
            t = {"t": "optional", "of": ts_type(rest[0])}
            return {**t, "js": "undefined"} if "undefined" in parts and "null" not in parts else t
        return {"t": "unsupported", "why": f"a union of several types ({text})"}
    if text.startswith("readonly "):
        return ts_type(text[len("readonly "):])
    if text.startswith("(") and text.endswith(")"):
        return ts_type(text[1:-1])
    if text.endswith("[]"):
        return {"t": "list", "of": ts_type(text[:-2])}
    if text.startswith("[") and text.endswith("]"):
        return {"t": "tuple", "of": [ts_type(x) for x in split_top(text[1:-1], ",")]}
    m = re.fullmatch(r"([A-Za-z_][\w.]*)\s*<(.*)>", text, re.S)
    if m:
        base, args = m.group(1), split_top(m.group(2), ",")
        if base in ("Array", "ReadonlyArray") and len(args) == 1:
            return {"t": "list", "of": ts_type(args[0])}
        if base in ("Record", "Map", "ReadonlyMap") and len(args) == 2:
            t = {"t": "dict", "key": ts_type(args[0]), "value": ts_type(args[1])}
            return t if base == "Record" else {**t, "js": "map"}
        if base == "Promise" and len(args) == 1:
            return ts_type(args[0])
        return {"t": "unsupported", "why": text}
    m = re.fullmatch(r"\{\s*\[\s*\w+\s*:\s*(\w+)\s*\]\s*:\s*(.*?)\s*;?\s*\}", text, re.S)
    if m:
        return {"t": "dict", "key": ts_type(m.group(1)), "value": ts_type(m.group(2))}
    if text in TS_NAMES:
        return dict(TS_NAMES[text])
    return {"t": "unsupported", "why": text}


def matching(text: str, i: int) -> int:
    """The index of the bracket that closes the one at i."""
    pairs = {"(": ")", "[": "]", "{": "}", "<": ">"}
    stack, quote = [], None
    for j in range(i, len(text)):
        ch = text[j]
        if quote:
            if ch == quote and text[j - 1] != "\\":
                quote = None
            continue
        if ch in "'\"`":
            quote = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
            if not stack:
                return j
    return -1


def ts_signature(src: str, fn: str):
    """The annotated parameter and return types of `function fn(...)` or `const fn = (...) =>`."""
    name = re.escape(fn)
    m = (re.search(rf"\bfunction\s*\*?\s+{name}\s*(<[^>(]*>)?\s*\(", src)
         or re.search(rf"\b(?:const|let|var)\s+{name}\s*=\s*(?:async\s+)?(?:function\s*)?(<[^>(]*>)?\s*\(", src))
    if not m:
        return None
    open_at = m.end() - 1
    close_at = matching(src, open_at)
    if close_at < 0:
        return None
    params = {}
    for p in split_top(src[open_at + 1 : close_at], ","):
        p = re.sub(r"^(public|private|protected|readonly)\s+", "", p)
        if p.startswith("...") or p.startswith("{") or p.startswith("["):
            continue  # the driver reports these; bridge refuses them
        p = split_top(p, "=")[0] if "=" in p else p
        pm = re.match(r"([A-Za-z_$][\w$]*)\s*(\?)?\s*(?::\s*(.*))?$", p, re.S)
        if not pm:
            continue
        pname, optional, ptype = pm.groups()
        if ptype is None:
            continue
        t = ts_type(ptype)
        if optional and t.get("t") != "optional":
            t = {"t": "optional", "of": t, "js": "undefined"}
        params[pname] = t
    rest = src[close_at + 1 :]
    rm = re.match(r"\s*:\s*", rest)
    ret = None
    if rm:
        body = rest[rm.end():]
        end = len(body)
        depth = 0
        for j, ch in enumerate(body):
            if ch in "(<[":
                depth += 1
            elif ch in ")>]":
                if ch == ">" and j > 0 and body[j - 1] == "=":
                    if depth == 0:
                        end = j - 1
                        break
                    continue
                depth -= 1
            elif ch == "{" and depth == 0 and body[:j].strip():
                end = j
                break
        ret = ts_type(body[:end])
    return params, ret


# ---------------------------------------------------------------------------
# Ruby

class Ruby(Language):
    name = "ruby"
    label = "Ruby"
    extensions = (".rb",)
    example_exception = "ArgumentError"
    env_var = "LEAN_ANYTHING_RUBY"
    default_command = ("ruby",)

    def driver_argv(self, unit, *, with_port: bool = False) -> list[str]:
        return self.command() + [str(RUNTIME_DIR / "driver.rb"), "--root", str(unit.import_root),
                                 "--module", unit.module, "--unit", str(unit.path)]

    def lean_name(self, fn: str) -> str:
        """`Shellwords.escape` is ported as `escape`."""
        return re.split(r"::|\.|#", fn)[-1].rstrip("?!")

    def raises_in(self, source: Path, fn: str, sig: dict) -> bool:
        """Whether the method's own lines have a raise or a fail."""
        short = re.escape(re.split(r"::|\.|#", fn)[-1])
        lines = source.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = re.match(rf"(\s*)def\s+(?:self\.)?{short}\b", line)
            if not m:
                continue
            indent = m.group(1)
            for body in lines[i:]:
                if re.search(r"\b(raise|fail)\b", body):
                    return True
                if body is not line and re.match(rf"{indent}end\b", body):
                    break
            return False
        return bool(sig.get("raises"))


# ---------------------------------------------------------------------------
# Go

FUNCTIONS_GO = """//go:build leananything

// Written by lean-anything for the unit {unit}: the functions its driver can call.
package main

import target "{package}"

const packagePath = "{package}"

var functions = map[string]any{{
{entries}}}
"""


class Go(Language):
    name = "go"
    label = "Go"
    extensions = (".go",)
    example_exception = "error"
    env_var = "LEAN_ANYTHING_GO"
    default_command = ("go",)
    compare_messages = True     # Go code tells errors apart by their messages

    def version(self) -> tuple[bool, str]:
        cmd = self.command()
        if not shutil.which(cmd[0]):
            return False, f"{cmd[0]} is not on PATH"
        out = subprocess.run(cmd + ["version"], capture_output=True, text=True)
        return out.returncode == 0, (out.stdout or out.stderr).strip()

    @staticmethod
    def module_root(start: Path) -> tuple[Path, str]:
        for folder in [start, *start.parents]:
            mod = folder / "go.mod"
            if mod.exists():
                m = re.search(r"^module\s+(\S+)", mod.read_text(encoding="utf-8"), re.M)
                if m:
                    return folder, m.group(1)
        raise ValueError(f"no go.mod above {start}: lean-anything builds Go code inside its module")

    def locate(self, source: Path, project: Path) -> tuple[Path, str]:
        root, path = self.module_root(source.resolve().parent)
        rel = source.resolve().parent.relative_to(root).as_posix()
        return root, path if rel == "." else f"{path}/{rel}"

    def driver_argv(self, unit, *, with_port: bool = False) -> list[str]:
        return [str(self.build(unit)), "--root", str(unit.import_root), "--source", str(unit.source),
                "--unit", str(unit.path)]

    def build(self, unit) -> Path:
        """Write the driver for this unit inside the original's module and build it there."""
        from .unit import UnitError
        folder = unit.path / "runtime" / "godriver"
        try:
            rel = folder.relative_to(unit.import_root).as_posix()
        except ValueError:
            raise UnitError(f"{unit.path} is outside the Go module at {unit.import_root}: "
                            "run lean-anything from inside the module") from None
        folder.mkdir(parents=True, exist_ok=True)
        names = [f["python"] for f in unit.functions] + unit.data.get("bridging", [])
        entries = "".join(f'\t"{n}": target.{n},\n' for n in dict.fromkeys(names))
        (folder / "functions.go").write_text(FUNCTIONS_GO.format(unit=unit.name, package=unit.module, entries=entries))
        (folder / "driver.go").write_text((RUNTIME_DIR / "go" / "driver.go").read_text())
        binary = folder / "driver"
        out = subprocess.run(self.command() + ["build", "-tags", "leananything", "-o", str(binary), "./" + rel],
                             cwd=unit.import_root, capture_output=True, text=True)
        if out.returncode != 0:
            raise UnitError(f"the Go driver for {unit.name} does not build:\n{out.stderr.strip()}")
        return binary


# ---------------------------------------------------------------------------

LANGUAGES: dict[str, Language] = {lang.name: lang for lang in (Python(), JavaScript(), Ruby(), Go())}


def by_name(name: str | None) -> Language:
    return LANGUAGES[name or "python"]


def for_file(path: Path) -> Language | None:
    for lang in LANGUAGES.values():
        if path.suffix in lang.extensions:
            return lang
    return None
