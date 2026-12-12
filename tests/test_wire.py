import math

import pytest

from lean_anything.runtime import wire


@pytest.mark.parametrize("v", [
    0, -1, 2**200, -(2**70), True, False, "", "hé😀\n\x00", b"", b"\x00\xff", None,
    [], [1, [2, "x"]], (1, "a", None), (), {"a": 1, "b": [2.5]}, 1.5, -0.0, math.inf, -math.inf, 5e-324,
])
def test_roundtrip(v):
    back = wire.decode(wire.encode(v))
    assert type(back) is type(v)
    assert repr(back) == repr(v)


def test_bool_is_not_int():
    assert wire.encode(True) == {"bool": True}
    assert wire.encode(1) == {"int": "1"}


def test_one_nan_and_signed_zero():
    assert wire.encode(math.nan) == wire.encode(-math.nan) == {"float": wire.CANONICAL_NAN}
    assert wire.encode(0.0) != wire.encode(-0.0)
    assert wire.encode(3) != wire.encode(3.0)


def test_unencodable():
    with pytest.raises(wire.Unencodable):
        wire.encode("\ud800")
    with pytest.raises(wire.Unencodable):
        wire.encode(object())
    with pytest.raises(wire.Unencodable):
        wire.encode({1, 2})


def test_exception_type():
    class Mine(Exception):
        pass

    assert wire.exception_type(ValueError("x")) == "ValueError"
    assert wire.exception_type(Mine()).endswith("test_exception_type.<locals>.Mine")


def test_resolve_exception():
    from lean_anything.runtime import resolve_exception

    assert resolve_exception("ValueError") is ValueError
    assert resolve_exception("json.JSONDecodeError").__name__ == "JSONDecodeError"
    assert resolve_exception("NoSuchError") is None
    assert resolve_exception("len") is None
