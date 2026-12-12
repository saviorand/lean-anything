# Adding a language

lean-anything ports Python today. It is built in two layers so that a second source language
needs a driver and a few adapters, not a second tool.

## What every language shares

- **Values on the wire** (`Wire.lean`, `runtime/wire.py`): one JSON object per value, with the
  type as the key:

  ```
  {"int": "-12"}  {"bool": true}  {"str": "hé"}  {"float": "3ff8000000000000"}
  {"bytes": "00ff"}  {"none": null}  {"list": [...]}  {"tuple": [...]}  {"dict": [[k, v], ...]}
  ```

  Integers are decimal strings, so no size is lost. Floats are the 16 hex digits of their IEEE 754
  bits, so nothing is rounded, and every NaN is `7ff8000000000000`. An outcome is `{"ok": value}`
  or `{"raise": {"type": "ValueError", "message": "..."}}`.

- **The worker** (`Worker.lean`): the port compiled to a program that answers one JSON line with
  one JSON line:

  ```
  {"op": "call", "fn": "escape", "args": [...]}
    -> {"ok": v} | {"raise": {"type": t, "message": m}} | {"rejected": why}
  {"op": "prop", "prop": "Props.noAngleBrackets", "args": [...], "outcome": {"ok": v}}
    -> {"holds": true} | {"holds": false} | {"rejected": why}
  {"op": "list"} -> {"fns": [...], "props": [...]}
  ```

  `rejected` means a value did not fit the Lean type, so nothing was compared.

- **The recording format**: a header line (tool, seed, language version, source fingerprints,
  signature hash), then one case per line: `{"fn", "args", "outcome", "from"}`.

- **The proof audit** (`Audit.lean`) and the source scans: they read only the port's Lean files and
  the original's source text.

- **The gate's comparison logic**: it compares outcomes, whatever produced them.

## What a language provides

1. **A driver**: a program in that language that loads the original and answers JSON lines on its
   standard input and output. It first prints `{"ready": true}` (or `{"import_error": "..."}`),
   then:

   ```
   {"op": "hello"}                 -> {"python": "<version>", "files": {path: sha256}}
   {"op": "signature", "fn": "f"}  -> {"params": [{"name", "type", "default"?}], "returns": type}
   {"op": "call", "fn": "f", "args": [...]}
     -> {"ok": v} | {"raise": {"type": t, "message": m}} | {"unencodable": why}
        plus "stdout" when the call printed and "mutated": true when it changed an argument
   ```

   It must keep the original's own output off the protocol stream (the Python driver moves file
   descriptor 1 to stderr and writes the protocol to a copy of it).

2. **A type mapping**: from the language's types to the type expressions in `pytypes.py`
   (`{"t": "int"}`, `{"t": "list", "of": ...}`, ...). Those already map to Lean types and have
   input generators.

3. **The analysis**: what can be ported and what stays (`analyze.py` does it for Python with the
   `ast` module).

4. **The switch**: how callers reach the port once it passes. For Python, `enable` adds a block to
   the source file that wraps each function and talks to the worker. A language whose programs can
   start a process and write JSON can do the same.

5. **Exception names**: how the language names an error, so that `PyExc.type` round-trips.

## What would change in lean-anything

The Python parts are not yet behind an interface: `unit.py` starts the Python driver, `bridge.py`
and `analyze.py` read Python source, `record --from-tests` hooks Python's profiler, and `enable`
writes Python. A second language means a `language` field in unit.json and a small adapter for
each of these. The checks, the Lean library and the recording stay as they are.

If you want to add one, open an issue first, with the language and a library you would port.
