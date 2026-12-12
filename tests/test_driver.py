import json
import sys
import textwrap

from lean_anything.procs import JsonProcess
from lean_anything.unit import RUNTIME_DIR

MODULE = textwrap.dedent('''
    class Oops(Exception):
        pass

    def add(a: int, b: list[int] | None = None) -> int:
        return a + sum(b or [])

    def boom(x: str) -> str:
        raise Oops("no " + x)

    def chatty(x: int) -> int:
        print("hello")
        return x

    def mutate(xs: list[int]) -> None:
        xs.append(1)

    def weird() -> object:
        return object()
''')


def driver(tmp_path):
    (tmp_path / "mod.py").write_text(MODULE)
    p = JsonProcess([sys.executable, "-I", str(RUNTIME_DIR / "driver.py"), "--root", str(tmp_path), "--module", "mod"],
                    ready=True)
    p.start()
    return p


def test_driver(tmp_path):
    p = driver(tmp_path)
    try:
        assert p.greeting == {"ready": True}
        hello = p.request({"op": "hello"})
        assert "mod.py" in hello["files"]
        sig = p.request({"op": "signature", "fn": "add"})
        assert sig["params"][1]["type"] == {"t": "optional", "of": {"t": "list", "of": {"t": "int"}}}
        assert sig["params"][1]["default"] == {"none": None}
        assert p.request({"op": "call", "fn": "add", "args": [{"int": "1"}, {"list": [{"int": "2"}]}]}) == {"ok": {"int": "3"}}
        assert p.request({"op": "call", "fn": "boom", "args": [{"str": "x"}]}) == {"raise": {"type": "mod.Oops", "message": "no x"}}
        assert p.request({"op": "call", "fn": "chatty", "args": [{"int": "1"}]})["stdout"] == "hello\n"
        assert p.request({"op": "call", "fn": "mutate", "args": [{"list": []}]})["mutated"] is True
        assert "unencodable" in p.request({"op": "call", "fn": "weird", "args": []})
    finally:
        p.close()
