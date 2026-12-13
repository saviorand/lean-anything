# Adding a language

lean-anything ports Python, JavaScript, TypeScript, Ruby and Go. It is built in two layers, so a
language needs a driver and a small adapter, not a second tool.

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

Each language is a class in `src/lean_anything/languages.py` and a driver in
`src/lean_anything/runtime/`:

1. **A driver**: a program in that language that loads the original and answers JSON lines on its
   standard input and output. It first prints `{"ready": true}` (or `{"import_error": "..."}`),
   then:

   ```
   {"op": "hello"}                 -> {"runtime": "Node 22.18.0", "files": {path: sha256}}
   {"op": "signature", "fn": "f"}  -> {"params": [{"name", "kind", "type"}], "returns": type, "raises"?}
   {"op": "call", "fn": "f", "args": [...]}
     -> {"ok": v} | {"raise": {"type": t, "message": m}} | {"unencodable": why}
        plus "stdout" when the call printed and "mutated": true when it changed an argument
   ```

   It keeps the original's own output off the protocol stream, and reads the unit's declared types
   from unit.json when the values alone don't say (a JavaScript number is an int or a float; a Ruby
   array is a list or a tuple). `driver.py`, `driver.mjs`, `driver.rb` and `go/driver.go` are the
   four there are. The Go one is built for each unit with a generated file that lists its functions,
   since Go cannot look a function up by name.

2. **The adapter** (`Language` in `languages.py`): which file extensions it reads, the command
   that runs the driver, where a function's types come from when the driver cannot see them
   (TypeScript annotations), whether a function raises, how a function name becomes a Lean name,
   and the exception type and an example exception for the stub.

3. **Optional extras**, which only Python has so far: `analyze` (what can be ported, read with
   Python's `ast`), `record --from-tests` (Python's profiler watches the test suite), and `enable`
   (the source file wraps each function so callers reach the port). A language without them still
   gets everything else.

The recording header keeps the driver's `runtime` string, and the gate refuses a recording made on
another version, so CI must run the version that made the examples' recordings.

To add a language, open an issue first, with the language and a library you would port.
