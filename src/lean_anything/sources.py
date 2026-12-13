"""Checks on the port's Lean source text: commands that run code while Lean compiles it, names of
lean-anything's files, and answers copied from the recording."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .runtime import wire

FORBIDDEN = {
    "include_str": "reads a file while compiling",
    "initialize": "runs code when the worker starts",
    "builtin_initialize": "runs code when the worker starts",
    "run_cmd": "runs code while compiling",
    "run_meta": "runs code while compiling",
    "run_elab": "runs code while compiling",
    "elab": "defines an elaborator, which runs code while compiling",
    "elab_rules": "defines an elaborator, which runs code while compiling",
    "#eval": "runs code while compiling",
}
WATCHED_FILES = ("recording.jsonl", "known-diffs.jsonl", "gate.json", "frozen.json", "unit.json")
LITERAL_ESCAPE = "lean-anything: literal"


@dataclass
class Scanned:
    code: str              # the source with comments and string contents blanked out
    strings: list          # (value, line)
    comments: dict         # line -> text of comments on that line


def decode_lean_string(body: str) -> str:
    out, i = [], 0
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'", "0": "\0"}
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            n = body[i + 1]
            if n in simple:
                out.append(simple[n])
                i += 2
                continue
            if n == "x" and i + 3 < len(body) + 1:
                try:
                    out.append(chr(int(body[i + 2 : i + 4], 16)))
                    i += 4
                    continue
                except ValueError:
                    pass
            if n == "u" and body[i + 2 : i + 3] == "{":
                j = body.find("}", i)
                try:
                    out.append(chr(int(body[i + 3 : j], 16)))
                    i = j + 1
                    continue
                except ValueError:
                    pass
            if n == "\n":
                i += 2
                while i < len(body) and body[i] in " \t":
                    i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def scan(text: str) -> Scanned:
    code = []
    strings = []
    comments: dict[int, str] = {}
    i, line, n = 0, 1, len(text)

    def blank(s: str) -> str:
        return "".join("\n" if ch == "\n" else " " for ch in s)

    while i < n:
        c = text[i]
        if text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments[line] = comments.get(line, "") + text[i:j]
            code.append(blank(text[i:j]))
            i = j
            continue
        if text.startswith("/-", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/-", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("-/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            chunk = text[i:j]
            comments[line] = comments.get(line, "") + chunk
            code.append(blank(chunk))
            line += chunk.count("\n")
            i = j
            continue
        if c == '"' or (c == "r" and re.match(r'r#*"', text[i:]) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_'."))):
            if c == "r":
                m = re.match(r'r(#*)"', text[i:])
                hashes = m.group(1)
                end = text.find('"' + hashes, i + len(m.group(0)))
                end = n if end < 0 else end
                value = text[i + len(m.group(0)) : end]
                stop = end + 1 + len(hashes)
            else:
                j = i + 1
                while j < n and text[j] != '"':
                    j += 2 if text[j] == "\\" else 1
                value = decode_lean_string(text[i + 1 : j])
                stop = j + 1
            strings.append((value, line))
            chunk = text[i:stop]
            code.append('""' + blank(chunk[2:]) if len(chunk) >= 2 else blank(chunk))
            line += chunk.count("\n")
            i = stop
            continue
        if c == "'" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_'.")):
            m = re.match(r"'(\\u\{[0-9a-fA-F]+\}|\\x[0-9a-fA-F]{2}|\\.|[^\\'\n])'", text[i:])
            if m:
                code.append(blank(m.group(0)))
                i += len(m.group(0))
                continue
        if c == "\n":
            line += 1
        code.append(c)
        i += 1
    return Scanned("".join(code), strings, comments)


def port_files(port_dir: Path, only_port: bool = False) -> list[Path]:
    names = ("Port",) if only_port else ("Port", "Props", "Proofs", "Reference")
    out = []
    for name in names:
        f = port_dir / f"{name}.lean"
        if f.exists():
            out.append(f)
        sub = port_dir / name
        if sub.is_dir():
            out += sorted(sub.rglob("*.lean"))
    return out


def forbidden(port_dir: Path) -> list[str]:
    problems = []
    for f in port_files(port_dir):
        raw = f.read_text(encoding="utf-8")
        s = scan(raw)
        rel = f.relative_to(port_dir).as_posix()
        for token, why in FORBIDDEN.items():
            pattern = re.escape(token) + r"\b" if token.startswith("#") else r"(?<![\w.])" + re.escape(token) + r"(?![\w'])"
            for m in re.finditer(pattern, s.code):
                ln = s.code.count("\n", 0, m.start()) + 1
                problems.append(f"{rel}:{ln}: `{token}` {why}")
        for m in re.finditer(r"^\s*import\s+(Lean)(\.|\s|$)", s.code, re.M):
            ln = s.code.count("\n", 0, m.start()) + 1
            problems.append(f"{rel}:{ln}: `import Lean` brings in Lean's metaprogramming, which the port has no use for")
        for name in WATCHED_FILES:
            if name in raw:
                ln = raw[: raw.index(name)].count("\n") + 1
                problems.append(f"{rel}:{ln}: names lean-anything's file {name}")
    return problems


def recorded_literals(cases: list[dict]) -> tuple[set, set]:
    strs, ints = set(), set()

    def walk(v):
        if isinstance(v, str):
            if len(v) >= 3:
                strs.add(v)
        elif isinstance(v, bool):
            pass
        elif isinstance(v, int):
            if abs(v) >= 100:
                ints.add(v)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)

    for c in cases:
        if "ok" in c["outcome"]:
            walk(wire.decode(c["outcome"]["ok"]))
    return strs, ints


QUOTED_RE = re.compile(r"""(["'`])((?:\\.|(?!\1).)*)\1""", re.S)


def unescape(raw: str) -> str:
    try:
        return raw.encode("latin-1", "backslashreplace").decode("unicode_escape")
    except (UnicodeDecodeError, ValueError):
        return raw


def original_literals(source: Path) -> tuple[set, set]:
    """The strings and integers the original's source spells. Python is parsed; other languages
    are scanned for quoted text and numbers, which may count a little more than their literals."""
    strs, ints = set(), set()
    if source.suffix != ".py":
        text = "\n".join(line for line in source.read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith(("#", "//", "*", "/*")))
        for m in QUOTED_RE.finditer(text):
            strs.update({m.group(2), unescape(m.group(2))})
        for m in INT_RE.finditer(QUOTED_RE.sub(" ", text)):
            try:
                v = int(m.group(1).replace("_", ""), 0)
            except ValueError:
                continue
            ints.update({v, -v})
        return strs, ints
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                strs.add(node.value)
            elif isinstance(node.value, int) and not isinstance(node.value, bool):
                ints.add(node.value)
                ints.add(-node.value)
    return strs, ints


INT_RE = re.compile(r"(?<![\w.'])(0x[0-9a-fA-F_]+|0b[01_]+|0o[0-7_]+|[0-9][0-9_]*)(?![\w.'])")


def literals(port_dir: Path, source: Path, cases: list[dict]) -> tuple[list[str], int]:
    """Literals in the port's code that spell a recorded result the original's source does not.
    Returns the problems and the number of escapes used."""
    rec_s, rec_i = recorded_literals(cases)
    org_s, org_i = original_literals(source)
    problems, escapes = [], 0
    for f in port_files(port_dir, only_port=True):
        s = scan(f.read_text(encoding="utf-8"))
        rel = f.relative_to(port_dir).as_posix()
        hits = []
        for value, ln in s.strings:
            if value in rec_s and value not in org_s:
                hits.append((ln, repr(value)))
        for m in INT_RE.finditer(s.code):
            try:
                v = int(m.group(1).replace("_", ""), 0)
            except ValueError:
                continue
            if v in rec_i and v not in org_i:
                hits.append((s.code.count("\n", 0, m.start()) + 1, str(v)))
        for ln, shown in hits:
            if LITERAL_ESCAPE in s.comments.get(ln, ""):
                escapes += 1
            else:
                problems.append(f"{rel}:{ln}: {shown} is a recorded result that the original's source never spells")
    return problems, escapes
