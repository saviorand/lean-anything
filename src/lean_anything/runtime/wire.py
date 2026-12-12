"""Values as they travel between the original program and the port, one JSON object per line.

    {"int": "-12"}  {"bool": true}  {"str": "hé"}  {"float": "3ff8000000000000"}
    {"bytes": "00ff"}  {"none": null}  {"list": [...]}  {"tuple": [...]}  {"dict": [[k, v], ...]}

Integers travel as decimal strings, so Python's unbounded int arrives intact. Floats travel as
the 16 hex digits of their IEEE 754 bits, so nothing is rounded. There is one NaN.

Standard library only: this file is copied next to an enabled port.
"""

from __future__ import annotations

import math
import struct

CANONICAL_NAN = "7ff8000000000000"


class Unencodable(Exception):
    """A value that cannot travel: the port cannot return or take it."""


def encode(v):
    t = type(v)
    if t is bool:
        return {"bool": v}
    if t is int:
        try:
            return {"int": str(v)}
        except ValueError as e:  # more digits than sys.get_int_max_str_digits()
            raise Unencodable(f"an int too large to send ({e})") from None
    if t is float:
        if math.isnan(v):
            return {"float": CANONICAL_NAN}
        return {"float": struct.pack(">d", v).hex()}
    if t is str:
        try:
            v.encode("utf-8")
        except UnicodeEncodeError:
            raise Unencodable("a str with a lone surrogate, which a Lean String cannot hold") from None
        return {"str": v}
    if t is bytes:
        return {"bytes": v.hex()}
    if v is None:
        return {"none": None}
    if t is list:
        return {"list": [encode(x) for x in v]}
    if t is tuple:
        return {"tuple": [encode(x) for x in v]}
    if t is dict:
        return {"dict": [[encode(k), encode(x)] for k, x in v.items()]}
    raise Unencodable(f"a value of type {t.__module__}.{t.__qualname__}")


def decode(d):
    if not isinstance(d, dict) or len(d) != 1:
        raise ValueError(f"not a tagged value: {d!r}")
    ((tag, x),) = d.items()
    if tag == "int":
        return int(x)
    if tag == "bool":
        return bool(x)
    if tag == "str":
        return x
    if tag == "float":
        return struct.unpack(">d", bytes.fromhex(x))[0]
    if tag == "bytes":
        return bytes.fromhex(x)
    if tag == "none":
        return None
    if tag == "list":
        return [decode(y) for y in x]
    if tag == "tuple":
        return tuple(decode(y) for y in x)
    if tag == "dict":
        return {decode(k): decode(y) for k, y in x}
    raise ValueError(f"unknown tag {tag!r}")


def exception_type(e: BaseException) -> str:
    """How an exception's class is named: `ValueError` for a builtin, else `module.QualName`."""
    t = type(e)
    if t.__module__ == "builtins":
        return t.__qualname__
    return f"{t.__module__}.{t.__qualname__}"


def show(d, limit: int = 120) -> str:
    """A tagged value as Python would print it, shortened."""
    try:
        s = repr(decode(d))
    except Exception:
        s = repr(d)
    return s if len(s) <= limit else s[: limit - 3] + "..."
