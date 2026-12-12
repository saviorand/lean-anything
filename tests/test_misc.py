import ast
import textwrap

from lean_anything import analyze, enable, recording


def verdict(src, name):
    tree = ast.parse(textwrap.dedent(src))
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    return analyze.analyze_function(fns[name], set(fns), analyze.module_names(tree))


def test_analyze_verdicts():
    src = """
    import os
    def good(x: int) -> int:
        if x < 0:
            raise ValueError("no")
        return x
    def untyped(x):
        return x
    def prints(x: int) -> None:
        print(x)
    def gen(n: int) -> int:
        yield n
    def env(k: str) -> str:
        return os.environ.get(k, "")
    """
    v, blockers, notes = verdict(src, "good")
    assert v == "ready" and any("raises" in n for n in notes)
    assert verdict(src, "untyped")[0] == "needs types"
    assert verdict(src, "prints")[0] == "stays in Python"
    assert verdict(src, "gen")[0] == "stays in Python"
    assert verdict(src, "env")[0] == "stays in Python"


def test_enable_block_roundtrip():
    original = "def f(x):\n    return x\n"
    marked = original.rstrip("\n") + "\n\n" + "# >>> lean-anything: u (switch back)\nf = f\n# <<< lean-anything: u\n"
    back, found = enable.strip_block(marked, "u")
    assert found and back == original
    assert enable.strip_block(original, "u") == (original, False)


def test_same_outcomes():
    ok = {"ok": {"int": "1"}}
    assert recording.same(ok, {"ok": {"int": "1"}})
    assert not recording.same(ok, {"ok": {"float": "3ff0000000000000"}})
    exc = {"raise": {"type": "ValueError", "message": "a"}}
    assert recording.same(exc, {"raise": {"type": "ValueError", "message": "b"}})
    assert not recording.same(exc, {"raise": {"type": "ValueError", "message": "b"}}, messages=True)
    assert not recording.same(exc, {"raise": {"type": "TypeError", "message": "a"}})
    assert not recording.same(ok, {"crash": "x"})
