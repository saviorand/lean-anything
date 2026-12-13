"""Type expressions: which Python types a port can take and return, their Lean types, and the
inputs lean-anything generates for them.

A type expression is a small JSON object: {"t": "int"}, {"t": "list", "of": T},
{"t": "tuple", "of": [T, ...]}, {"t": "optional", "of": T}, {"t": "dict", "key": K, "value": V},
and "str", "bool", "float", "bytes", "none". Anything else is {"t": "unsupported", "why": ...}.

An int may be bounded. {"t": "int", "bits": 64, "signed": true} is a fixed-width integer, as
in Go or Rust: its Lean type is Int64 (or UInt8, ...) and generated inputs stay in its range.
{"t": "int", "range": [lo, hi]} is an unbounded Lean Int whose inputs stay in [lo, hi], such
as a JavaScript number that holds an integer. {"t": "int", "js": "bigint"} is a JavaScript
bigint.
"""

from __future__ import annotations

import ast
import math
import random
import re
import struct

from .runtime import wire

SCALARS = {"int", "str", "bool", "float", "bytes", "none"}

LEAN_SCALARS = {
    "int": "Int",
    "str": "String",
    "bool": "Bool",
    "float": "Float",
    "bytes": "ByteArray",
    "none": "Unit",
}


WIDTHS = (8, 16, 32, 64)


def int_bounds(t: dict) -> tuple[int, int] | None:
    """The values a bounded int type can hold, or None when it is unbounded."""
    if "bits" in t:
        b = t["bits"]
        return (-(1 << (b - 1)), (1 << (b - 1)) - 1) if t.get("signed", True) else (0, (1 << b) - 1)
    if "range" in t:
        return t["range"][0], t["range"][1]
    return None


def int_name(t: dict) -> str:
    """int8 ... int64 and uint8 ... uint64 for a fixed-width int, int otherwise."""
    if "bits" in t:
        return f"{'' if t.get('signed', True) else 'u'}int{t['bits']}"
    return "int"


def problems(t: dict, where: str = "") -> list[str]:
    """Why a type cannot cross to Lean; empty when it can."""
    kind = t.get("t")
    if kind == "int" and "bits" in t and t["bits"] not in WIDTHS:
        return [f"{where or 'it'} is an integer of {t['bits']} bits; Lean has 8, 16, 32 and 64"]
    if kind in SCALARS:
        return []
    if kind == "missing":
        return [f"{where or 'it'} has no type annotation"]
    if kind == "unsupported":
        return [f"{where or 'it'} is {t.get('why')}"]
    if kind in ("list", "optional"):
        return problems(t["of"], where)
    if kind == "tuple":
        return [p for x in t["of"] for p in problems(x, where)]
    if kind == "dict":
        return problems(t["key"], where) + problems(t["value"], where)
    return [f"{where or 'it'} has an unknown type {t!r}"]


def lean_type(t: dict) -> str:
    kind = t["t"]
    if kind == "int" and "bits" in t:
        return f"{'Int' if t.get('signed', True) else 'UInt'}{t['bits']}"
    if kind in LEAN_SCALARS:
        return LEAN_SCALARS[kind]
    if kind == "list":
        return f"List {atom(t['of'])}"
    if kind == "optional":
        return f"Option {atom(t['of'])}"
    if kind == "dict":
        return f"PyDict {atom(t['key'])} {atom(t['value'])}"
    if kind == "tuple":
        parts = t["of"]
        if not parts:
            return "Unit"
        if len(parts) == 1:
            raise ValueError("a tuple of one value has no Lean counterpart yet")
        return " × ".join(atom(p) for p in parts)
    raise ValueError(f"no Lean type for {t!r}")


def atom(t: dict) -> str:
    s = lean_type(t)
    return f"({s})" if " " in s else s


def python_type(t: dict) -> str:
    kind = t["t"]
    if kind == "none":
        return "None"
    if kind == "int":
        return int_name(t)
    if kind in SCALARS:
        return kind
    if kind == "list":
        return f"list[{python_type(t['of'])}]"
    if kind == "optional":
        return f"{python_type(t['of'])} | None"
    if kind == "dict":
        return f"dict[{python_type(t['key'])}, {python_type(t['value'])}]"
    if kind == "tuple":
        return f"tuple[{', '.join(python_type(x) for x in t['of'])}]"
    return t.get("why", kind)


def nested_tuple_problem(t: dict) -> str | None:
    """A tuple in the last place of a tuple would be read as more values of the outer tuple."""
    kind = t["t"]
    if kind == "tuple":
        if t["of"] and t["of"][-1]["t"] == "tuple":
            return "a tuple whose last value is a tuple"
        if len(t["of"]) == 1:
            return "a tuple of one value"
        return next((p for x in t["of"] if (p := nested_tuple_problem(x))), None)
    if kind in ("list", "optional"):
        return nested_tuple_problem(t["of"])
    if kind == "dict":
        return nested_tuple_problem(t["key"]) or nested_tuple_problem(t["value"])
    return None


# ---------------------------------------------------------------------------
# Types written as text, for `bridge --types` and `analyze`

FIXED_NAMES = {
    **{f"int{b}": {"t": "int", "bits": b, "signed": True} for b in WIDTHS},
    **{f"uint{b}": {"t": "int", "bits": b, "signed": False} for b in WIDTHS},
    "byte": {"t": "int", "bits": 8, "signed": False},
    "rune": {"t": "int", "bits": 32, "signed": True},
}


def from_ast(node) -> dict:
    """A type annotation in Python source as a type expression."""
    if node is None:
        return {"t": "missing"}
    if isinstance(node, ast.Constant) and node.value is None:
        return {"t": "none"}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return from_ast(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return {"t": "unsupported", "why": repr(node.value)}
    if isinstance(node, ast.Name):
        if node.id in ("int", "str", "bool", "float", "bytes"):
            return {"t": node.id}
        if node.id in FIXED_NAMES:
            return dict(FIXED_NAMES[node.id])
        if node.id == "None":
            return {"t": "none"}
        if node.id in ("list", "dict", "tuple", "List", "Dict", "Tuple"):
            return {"t": "unsupported", "why": f"a bare {node.id} without item types"}
        return {"t": "unsupported", "why": node.id}
    if isinstance(node, ast.Attribute):
        return {"t": "unsupported", "why": ast.unparse(node)}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left, right = from_ast(node.left), from_ast(node.right)
        if right["t"] == "none" and left["t"] != "none":
            return {"t": "optional", "of": left}
        if left["t"] == "none" and right["t"] != "none":
            return {"t": "optional", "of": right}
        return {"t": "unsupported", "why": f"a union of several types ({ast.unparse(node)})"}
    if isinstance(node, ast.Subscript):
        base = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", "")
        args = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if base in ("list", "List") and len(args) == 1:
            return {"t": "list", "of": from_ast(args[0])}
        if base in ("dict", "Dict") and len(args) == 2:
            return {"t": "dict", "key": from_ast(args[0]), "value": from_ast(args[1])}
        if base in ("tuple", "Tuple"):
            if len(args) == 2 and isinstance(args[1], ast.Constant) and args[1].value is Ellipsis:
                return {"t": "unsupported", "why": "a tuple of any length (tuple[T, ...]); use list[T]"}
            if len(args) == 1 and isinstance(args[0], ast.Tuple) and not args[0].elts:
                return {"t": "tuple", "of": []}
            return {"t": "tuple", "of": [from_ast(a) for a in args]}
        if base == "Optional" and len(args) == 1:
            return {"t": "optional", "of": from_ast(args[0])}
        return {"t": "unsupported", "why": ast.unparse(node)}
    return {"t": "unsupported", "why": ast.unparse(node)}


def parse_signature(text: str) -> tuple[str, list[tuple[str, dict]], dict]:
    """`name(a: int, b: str = 'x') -> bool` as (name, [(param, type)], return type)."""
    src = text.strip().removeprefix("def ").strip()
    # A name of another language (`Shellwords.escape`, `Foo::bar`) is not a Python identifier.
    name_m = re.match(r"([^\s(]+)\s*\(", src)
    real_name = name_m.group(1) if name_m else None
    if real_name and not real_name.isidentifier():
        src = "_f" + src[name_m.end(1):]
    src = "def " + src
    if not src.rstrip().endswith(":"):
        src += ": ..."
    fn = ast.parse(src).body[0]
    if not isinstance(fn, ast.FunctionDef):
        raise ValueError(f"not a signature: {text}")
    a = fn.args
    params = [(p.arg, from_ast(p.annotation)) for p in a.posonlyargs + a.args + a.kwonlyargs]
    return real_name or fn.name, params, from_ast(fn.returns)


# ---------------------------------------------------------------------------
# Generated inputs

STR_ALPHABET = (
    "abcxyzABCXYZ0129 _-.,;:!?/\\@#$%^*()[]{}+=~`|"
    "<>&\"'\n\t"
    "éßñ中文😀́ \x00"
)

INT_EDGES = [0, 1, -1, 2, -2, 10, 100, 255, 256, 2**31 - 1, -(2**31), 2**63 - 1, -(2**63), 2**64, -(2**64) - 1]

FLOAT_EDGES = [0.0, -0.0, 1.0, -1.0, 0.5, 1e-10, 1e300, -1e300, 5e-324, 1.7976931348623157e308,
               math.inf, -math.inf, math.nan]


class Domain:
    """Limits on generated values, from the unit's "domain" entry for a parameter:
    {"min": 0, "max": 30, "max_len": 8, "alphabet": "ab"}. They apply at every depth."""

    def __init__(self, spec: dict | None = None):
        spec = spec or {}
        self.min = spec.get("min")
        self.max = spec.get("max")
        self.max_len = spec.get("max_len")
        self.alphabet = spec.get("alphabet")

    def clip(self, n: int) -> int:
        if self.min is not None:
            n = max(self.min, n)
        if self.max is not None:
            n = min(self.max, n)
        return n

    def length(self, rng: random.Random, typical: int) -> int:
        top = self.max_len if self.max_len is not None else typical
        if rng.random() < 0.1 and self.max_len is None:
            top = typical * 4
        return rng.randint(0, max(0, top))

    def ok_int(self, n: int) -> bool:
        return (self.min is None or n >= self.min) and (self.max is None or n <= self.max)

    def for_int(self, t: dict) -> "Domain":
        """This domain narrowed to what a bounded int type can hold."""
        bounds = int_bounds(t)
        if bounds is None:
            return self
        d = Domain({"max_len": self.max_len, "alphabet": self.alphabet})
        d.min = bounds[0] if self.min is None else max(bounds[0], self.min)
        d.max = bounds[1] if self.max is None else min(bounds[1], self.max)
        d.from_type = self.min is None and self.max is None
        return d


def gen_int(rng: random.Random, d: Domain) -> int:
    if getattr(d, "from_type", False):
        # Only the type bounds the value: draw as for an unbounded int, then keep it in range,
        # so small values stay common and the ends of the range come up often.
        r = rng.random()
        if r < 0.15:
            return rng.choice([d.min, d.max, d.min + 1, d.max - 1])
        v = gen_int(rng, Domain())
        return d.clip(abs(v) if d.min >= 0 else v)
    if d.min is not None or d.max is not None:
        lo = d.min if d.min is not None else (d.max - 1000)
        hi = d.max if d.max is not None else (d.min + 1000)
        r = rng.random()
        if r < 0.15:
            return rng.choice([lo, hi, min(hi, lo + 1), max(lo, hi - 1)])
        return rng.randint(lo, hi)
    r = rng.random()
    if r < 0.4:
        return rng.randint(-10, 10)
    if r < 0.65:
        return rng.randint(-1000, 1000)
    if r < 0.85:
        return rng.choice([1, -1]) * rng.getrandbits(rng.randint(1, 100))
    return rng.choice(INT_EDGES)


def gen_float(rng: random.Random, d: Domain) -> float:
    r = rng.random()
    if r < 0.2:
        x = rng.choice(FLOAT_EDGES)
    elif r < 0.6:
        x = rng.uniform(-1000.0, 1000.0)
    elif r < 0.8:
        x = float(rng.randint(-100, 100))
    else:
        x = struct.unpack(">d", struct.pack(">Q", rng.getrandbits(64)))[0]
    if (d.min is not None or d.max is not None) and math.isfinite(x):
        lo = d.min if d.min is not None else -1e9
        hi = d.max if d.max is not None else 1e9
        x = min(max(x, lo), hi)
    return x


def gen_str(rng: random.Random, d: Domain) -> str:
    alphabet = d.alphabet or STR_ALPHABET
    n = d.length(rng, 12)
    if d.alphabet is None and rng.random() < 0.3:
        alphabet = "abc <&>"  # few letters: repeats and edge cases are likelier
    return "".join(rng.choice(alphabet) for _ in range(n))


def generate(t: dict, rng: random.Random, d: Domain):
    kind = t["t"]
    if kind == "int":
        return gen_int(rng, d.for_int(t))
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "float":
        return gen_float(rng, d)
    if kind == "str":
        return gen_str(rng, d)
    if kind == "bytes":
        return bytes(rng.getrandbits(8) for _ in range(d.length(rng, 12)))
    if kind == "none":
        return None
    if kind == "list":
        return [generate(t["of"], rng, d) for _ in range(d.length(rng, 6))]
    if kind == "tuple":
        return tuple(generate(x, rng, d) for x in t["of"])
    if kind == "optional":
        return None if rng.random() < 0.25 else generate(t["of"], rng, d)
    if kind == "dict":
        out = {}
        for _ in range(d.length(rng, 4)):
            out[generate(t["key"], rng, d)] = generate(t["value"], rng, d)
        return out
    raise ValueError(f"cannot generate {t!r}")


def edges(t: dict, d: Domain) -> list:
    """A few boundary values of a type, always tried."""
    kind = t["t"]
    if kind == "int":
        d = d.for_int(t)
        vals = [d.clip(n) for n in INT_EDGES[:9]]
        if d.min is not None:
            vals += [d.min, d.min + 1]
        if d.max is not None:
            vals += [d.max, d.max - 1]
        return [v for v in dict.fromkeys(vals) if d.ok_int(v)]
    if kind == "bool":
        return [False, True]
    if kind == "float":
        return list(FLOAT_EDGES)
    if kind == "str":
        vals = ["", "a", " ", "abc", "<&>\"'", "é😀", "á", "\x00"]
        if d.alphabet:
            vals = ["", d.alphabet[0], d.alphabet]
        if d.max_len is not None:
            vals = [v[: d.max_len] for v in vals]
        return list(dict.fromkeys(vals))
    if kind == "bytes":
        return [b"", b"\x00", b"\xff", b"abc"]
    if kind == "none":
        return [None]
    if kind == "list":
        inner = edges(t["of"], d)
        vals = [[], inner[:1], inner[:3]]
        if d.max_len is not None:
            vals = [v[: d.max_len] for v in vals]
        return vals
    if kind == "tuple":
        return [tuple(edges(x, d)[0] for x in t["of"])]
    if kind == "optional":
        return [None] + edges(t["of"], d)[:2]
    if kind == "dict":
        return [{}]
    return []


def near(t: dict, v, rng: random.Random, d: Domain):
    """The value with one small change: an int ±1, a string one character longer or shorter,
    a list one item more or less, a flipped bool, ..."""
    kind = t["t"]
    if kind == "int":
        return d.for_int(t).clip(v + rng.choice([-1, 1]))
    if kind == "bool":
        return not v
    if kind == "float":
        if not math.isfinite(v):
            return gen_float(rng, d)
        return math.nextafter(v, rng.choice([math.inf, -math.inf]))
    if kind == "str":
        alphabet = d.alphabet or STR_ALPHABET
        if v and (rng.random() < 0.5 or (d.max_len is not None and len(v) >= d.max_len)):
            i = rng.randrange(len(v))
            return v[:i] + v[i + 1 :]
        i = rng.randint(0, len(v))
        return v[:i] + rng.choice(alphabet) + v[i:]
    if kind == "bytes":
        if v and rng.random() < 0.5:
            return v[:-1]
        return v + bytes([rng.getrandbits(8)])
    if kind == "none":
        return None
    if kind == "list":
        v = list(v)
        r = rng.random()
        if v and r < 0.35:
            del v[rng.randrange(len(v))]
        elif v and r < 0.7:
            i = rng.randrange(len(v))
            v[i] = near(t["of"], v[i], rng, d)
        elif d.max_len is None or len(v) < d.max_len:
            v.insert(rng.randint(0, len(v)), generate(t["of"], rng, d))
        return v
    if kind == "tuple":
        if not t["of"]:
            return v
        v = list(v)
        i = rng.randrange(len(v))
        v[i] = near(t["of"][i], v[i], rng, d)
        return tuple(v)
    if kind == "optional":
        if v is None:
            return generate(t["of"], rng, d)
        return None if rng.random() < 0.3 else near(t["of"], v, rng, d)
    if kind == "dict":
        v = dict(v)
        if v and rng.random() < 0.5:
            del v[rng.choice(list(v))]
        else:
            v[generate(t["key"], rng, d)] = generate(t["value"], rng, d)
        return v
    return v


def encode_args(values: list) -> list:
    return [wire.encode(v) for v in values]
