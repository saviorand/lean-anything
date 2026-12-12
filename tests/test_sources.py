from lean_anything import sources


def test_scan_blanks_comments_and_strings():
    s = sources.scan('def f := "include_str" -- run_cmd here\n/- elab /- nested -/ -/ def g := 1')
    assert "include_str" not in s.code and "run_cmd" not in s.code and "elab" not in s.code
    assert s.strings == [("include_str", 1)]
    assert "run_cmd" in s.comments[1]


def test_scan_char_literals_and_primes():
    s = sources.scan("def x' := 'a'\ndef y := '\\n'\ndef z := \"a\\\"b\\u{1F600}\"")
    assert s.strings == [('a"b😀', 3)]
    assert "x'" in s.code


def test_forbidden(tmp_path):
    (tmp_path / "Port.lean").write_text('def leak : String := include_str "x"\n-- #eval is fine in a comment\n')
    (tmp_path / "Proofs.lean").write_text("import Lean\nrun_meta pure ()\n")
    found = sources.forbidden(tmp_path)
    assert any("include_str" in f for f in found)
    assert any("import Lean" in f for f in found)
    assert any("run_meta" in f for f in found)
    assert not any("#eval" in f for f in found)


def test_literals(tmp_path):
    src = tmp_path / "orig.py"
    src.write_text('def f(x):\n    return "known" if x else 7\n')
    cases = [{"fn": "f", "args": [], "outcome": {"ok": {"str": "secret answer"}}},
             {"fn": "f", "args": [], "outcome": {"ok": {"int": "123456"}}},
             {"fn": "f", "args": [], "outcome": {"ok": {"str": "known"}}}]
    port = tmp_path / "port"
    port.mkdir()
    (port / "Port.lean").write_text(
        'def a := "secret answer"\ndef b : Int := 123_456\ndef c := "known"\n'
        'def d : Int := 123456 -- lean-anything: literal the spec names it\n')
    problems, escapes = sources.literals(port, src, cases)
    assert len(problems) == 2 and escapes == 1
    assert "secret answer" in problems[0] and "123456" in problems[1]
