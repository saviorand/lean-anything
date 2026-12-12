import random

from lean_anything import pytypes as P

INT, STR = {"t": "int"}, {"t": "str"}


def test_lean_types():
    assert P.lean_type(INT) == "Int"
    assert P.lean_type({"t": "list", "of": {"t": "tuple", "of": [INT, STR]}}) == "List (Int × String)"
    assert P.lean_type({"t": "optional", "of": {"t": "list", "of": INT}}) == "Option (List Int)"
    assert P.lean_type({"t": "dict", "key": STR, "value": {"t": "float"}}) == "PyDict String Float"
    assert P.lean_type({"t": "tuple", "of": [{"t": "list", "of": INT}, STR, {"t": "bool"}]}) == "(List Int) × String × Bool"


def test_parse_signature():
    name, params, ret = P.parse_signature("escape(s: str, quote: bool = True) -> str")
    assert name == "escape"
    assert params == [("s", STR), ("quote", {"t": "bool"})]
    assert ret == STR
    _, params, ret = P.parse_signature("f(xs: list[int], m: dict[str, int] | None, t: tuple[int, ...]) -> Optional[str]")
    assert params[0][1] == {"t": "list", "of": INT}
    assert params[1][1]["t"] == "optional"
    assert params[2][1]["t"] == "unsupported"
    assert ret == {"t": "optional", "of": STR}


def test_problems():
    assert P.problems(INT) == []
    assert "no type annotation" in P.problems({"t": "missing"}, "x")[0]
    assert P.nested_tuple_problem({"t": "tuple", "of": [INT, {"t": "tuple", "of": [INT, INT]}]})
    assert P.nested_tuple_problem({"t": "tuple", "of": [{"t": "tuple", "of": [INT, INT]}, INT]}) is None


def test_generation_is_seeded_and_respects_domain():
    t = {"t": "list", "of": {"t": "tuple", "of": [INT, STR]}}
    a = [P.generate(t, random.Random(3), P.Domain()) for _ in range(5)]
    b = [P.generate(t, random.Random(3), P.Domain()) for _ in range(5)]
    assert repr(a) == repr(b)
    d = P.Domain({"min": 0, "max": 5, "max_len": 2})
    rng = random.Random(1)
    for _ in range(200):
        xs = P.generate({"t": "list", "of": INT}, rng, d)
        assert len(xs) <= 2 and all(0 <= x <= 5 for x in xs)
    assert all(0 <= v <= 5 for v in P.edges(INT, d))


def test_near_changes_the_value():
    rng = random.Random(0)
    assert P.near(INT, 5, rng, P.Domain()) in (4, 6)
    assert P.near({"t": "bool"}, True, rng, P.Domain()) is False
    s = P.near(STR, "abc", rng, P.Domain())
    assert abs(len(s) - 3) == 1
