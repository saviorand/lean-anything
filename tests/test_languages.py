"""The languages besides Python: their drivers speak the protocol, types come from where each
language keeps them, and fixed-width integers stay in range. A driver's test is skipped when its
runtime is not installed."""

import json
import random
import shutil
import textwrap
from pathlib import Path

import pytest

from lean_anything import pytypes
from lean_anything.languages import JavaScript, for_file, ts_signature
from lean_anything.sources import original_literals
from lean_anything.unit import Unit

I = lambda n: {"int": str(n)}  # noqa: E731


def unit_at(tmp_path: Path, language: str, source: str, module: str, functions: list[dict]) -> Unit:
    d = tmp_path / "lean-anything" / "u"
    d.mkdir(parents=True)
    (d / "unit.json").write_text(json.dumps({
        "version": 1, "name": "u", "language": language, "source": source, "import_root": ".",
        "module": module, "functions": functions, "timeout": 10.0, "compare": {"messages": False}}))
    return Unit(d)


def fn(name: str, params: list[dict], returns: dict) -> dict:
    return {"python": name, "lean": f"Port.{name}", "params": [{"name": f"a{i}", "lean_name": f"a{i}", "type": t}
                                                               for i, t in enumerate(params)],
            "returns": returns, "raises": False, "domain": {}}


# Types ---------------------------------------------------------------------------------------

def test_fixed_width_ints():
    u8 = {"t": "int", "bits": 8, "signed": False}
    assert pytypes.lean_type(u8) == "UInt8" and pytypes.python_type(u8) == "uint8"
    assert pytypes.lean_type({"t": "int", "bits": 64, "signed": True}) == "Int64"
    assert {0, 255, 254, 1} <= set(pytypes.edges(u8, pytypes.Domain()))
    values = [pytypes.generate(u8, random.Random(i), pytypes.Domain()) for i in range(200)]
    assert all(0 <= v <= 255 for v in values) and len(set(values)) > 20
    assert pytypes.problems({"t": "int", "bits": 12})
    assert pytypes.parse_signature("Shellwords.escape(s: str, n: int32) -> uint64") == (
        "Shellwords.escape", [("s", {"t": "str"}), ("n", {"t": "int", "bits": 32, "signed": True})],
        {"t": "int", "bits": 64, "signed": False})


def test_typescript_signatures():
    src = textwrap.dedent("""
        export function f(s: string, n?: number, xs: readonly bigint[] = []): [string, boolean] { return [s, true] }
        export const g = async (m: Map<string, number>, r: Record<string, Uint8Array | null>): Promise<void> => {}
    """)
    params, ret = ts_signature(src, "f")
    assert params == {"s": {"t": "str"}, "n": {"t": "optional", "of": {"t": "float"}, "js": "undefined"},
                      "xs": {"t": "list", "of": {"t": "int", "js": "bigint"}}}
    assert ret == {"t": "tuple", "of": [{"t": "str"}, {"t": "bool"}]}
    params, ret = ts_signature(src, "g")
    assert params["m"]["js"] == "map" and params["r"]["value"] == {"t": "optional", "of": {"t": "bytes"}}
    assert ret == {"t": "none"}


def test_javascript_ints_are_safe_numbers():
    t = JavaScript().adapt({"t": "list", "of": {"t": "int"}})
    assert t["of"]["range"] == [-(2**53 - 1), 2**53 - 1]
    assert JavaScript().adapt({"t": "int", "js": "bigint"}) == {"t": "int", "js": "bigint"}


def test_languages_by_extension(tmp_path):
    names = {ext: for_file(Path("x" + ext)).name for ext in (".py", ".ts", ".mjs", ".rb", ".go")}
    assert names == {".py": "python", ".ts": "javascript", ".mjs": "javascript", ".rb": "ruby", ".go": "go"}
    js = tmp_path / "a.js"
    js.write_text("// it's a comment\nexport const f = (s) => s.replace(/-/g, '\\\\x2d') + `x${1}` + 42;\n")
    strs, ints = original_literals(js)
    assert "\\x2d" in strs and 42 in ints and not any("comment" in s for s in strs)


# Drivers -------------------------------------------------------------------------------------

def check_common(p):
    assert p.request({"op": "call", "fn": "boom", "args": [{"str": "x"}]})["raise"]["type"] == "Oops"
    assert "stdout" in p.request({"op": "call", "fn": "chatty", "args": [I(1)]})
    assert p.request({"op": "call", "fn": "mutate", "args": [{"list": []}]}).get("mutated")
    assert "unencodable" in p.request({"op": "call", "fn": "weird", "args": []})
    assert "protocol_error" in p.request({"op": "call", "fn": "nope", "args": []})


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_node_driver(tmp_path):
    (tmp_path / "mod.ts").write_text(textwrap.dedent("""
        export class Oops extends Error {}
        export function add(a: number, b: number[]): number { return a + b.reduce((x, y) => x + y, 0); }
        export function boom(x: string): string { throw new Oops("no " + x); }
        export function chatty(x: number): number { console.log("hi"); return x; }
        export function mutate(xs: number[]): void { xs.push(1); }
        export function weird(): object { return new Date(0); }
        export async function later(s: string): Promise<string> { return s.toUpperCase(); }
        export function opt(n?: number): string { return n === undefined ? "undefined" : "other"; }
    """))
    ints = {"t": "int", "range": [-(2**53 - 1), 2**53 - 1]}
    u = unit_at(tmp_path, "javascript", "mod.ts", "mod.ts", [
        fn("add", [ints, {"t": "list", "of": ints}], ints), fn("chatty", [ints], ints),
        fn("opt", [{"t": "optional", "of": {"t": "float"}, "js": "undefined"}], {"t": "str"})])
    p = u.driver()
    try:
        assert p.request({"op": "hello"})["runtime"].startswith("Node ")
        assert p.request({"op": "signature", "fn": "boom"})["raises"] is True
        assert p.request({"op": "call", "fn": "add", "args": [I(2), {"list": [I(3)]}]}) == {"ok": I(5)}
        assert "unencodable" in p.request({"op": "call", "fn": "add", "args": [I(2**60), {"list": []}]})
        assert p.request({"op": "call", "fn": "later", "args": [{"str": "é"}]}) == {"ok": {"str": "É"}}
        assert p.request({"op": "call", "fn": "opt", "args": [{"none": None}]}) == {"ok": {"str": "undefined"}}
        check_common(p)
    finally:
        p.close()


@pytest.mark.skipif(not shutil.which("ruby"), reason="ruby is not installed")
def test_ruby_driver(tmp_path):
    (tmp_path / "mod.rb").write_text(textwrap.dedent("""
        class Oops < StandardError; end

        def add(a, b)
          a + b.sum
        end

        def boom(x)
          raise Oops, "no #{x}"
        end

        def chatty(x)
          puts "hi"
          x
        end

        def mutate(xs)
          xs << 1
          nil
        end

        def weird
          Object.new
        end

        module Util
          def self.pair(n)
            [n, n.to_s]
          end
        end
    """))
    u = unit_at(tmp_path, "ruby", "mod.rb", "mod.rb", [
        fn("Util.pair", [{"t": "int"}], {"t": "tuple", "of": [{"t": "int"}, {"t": "str"}]})])
    p = u.driver()
    try:
        assert p.request({"op": "hello"})["runtime"].split()[0] in ("Ruby", "jruby", "truffleruby")
        assert p.request({"op": "call", "fn": "add", "args": [I(2**70), {"list": [I(1)]}]}) == {"ok": I(2**70 + 1)}
        assert p.request({"op": "call", "fn": "Util.pair", "args": [I(5)]}) == {"ok": {"tuple": [I(5), {"str": "5"}]}}
        check_common(p)
    finally:
        p.close()


@pytest.mark.skipif(not shutil.which("go"), reason="go is not installed")
def test_go_driver(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/m\n\ngo 1.22\n")
    (tmp_path / "m.go").write_text(textwrap.dedent("""
        package m

        import (
            "errors"
            "fmt"
        )

        func Add(a int64, b uint8) int64 { return a + int64(b) }
        func Half(n int) (int, error) {
            if n%2 != 0 {
                return 0, errors.New("odd")
            }
            return n / 2, nil
        }
        func Index(xs []string, i int) string { return xs[i] }
        func Count(words []string) map[string]int {
            out := map[string]int{}
            for _, w := range words {
                out[w]++
            }
            return out
        }
        func Chatty(x int) int { fmt.Println("hi"); return x }
        func Mutate(xs []int) { xs[0] = 9 }
    """))
    names = ["Add", "Half", "Index", "Count", "Chatty", "Mutate"]
    u = unit_at(tmp_path, "go", "m.go", "example.com/m", [{"python": n} for n in names])
    p = u.driver()
    try:
        assert p.request({"op": "hello"})["runtime"].startswith("Go ")
        sig = p.request({"op": "signature", "fn": "Add"})
        assert [x["name"] for x in sig["params"]] == ["a", "b"]
        assert sig["params"][1]["type"] == {"t": "int", "bits": 8, "signed": False}
        assert p.request({"op": "signature", "fn": "Half"})["raises"] is True
        assert p.request({"op": "call", "fn": "Add", "args": [I(2**63 - 1), I(1)]}) == {"ok": I(-(2**63))}
        assert "unencodable" in p.request({"op": "call", "fn": "Add", "args": [I(1), I(256)]})
        assert p.request({"op": "call", "fn": "Half", "args": [I(3)]}) == {"raise": {"type": "error", "message": "odd"}}
        assert p.request({"op": "call", "fn": "Index", "args": [{"list": []}, I(1)]})["raise"]["type"] == "panic"
        words = {"list": [{"str": w} for w in "b a b c".split()]}
        assert p.request({"op": "call", "fn": "Count", "args": [words]}) == {"ok": {"dict": [
            [{"str": "a"}, I(1)], [{"str": "b"}, I(2)], [{"str": "c"}, I(1)]]}}
        assert p.request({"op": "call", "fn": "Chatty", "args": [I(1)]})["stdout"] == "hi\n"
        assert p.request({"op": "call", "fn": "Mutate", "args": [{"list": [I(1)]}]}).get("mutated")
    finally:
        p.close()
