# Units, types and inputs

A unit is a folder under `lean-anything/` in your project, made by `bridge`:

```
lean-anything/
  .lib/                  a copy of the LeanAnything library (not committed)
  escape/
    unit.json            what is ported: the language, the source, the functions, their types and
                         input domains
    recording.jsonl      what the original did on each call
    known-diffs.jsonl    inputs where the port is meant to differ, with reasons (optional)
    frozen.json          the frozen properties and reference, with hashes
    gate.json            the last pass, written by the gate
    port/
      Port.lean          the port: namespace Port, one definition per function
      Props.lean         properties: what each function must do
      Proofs.lean        theorems about the port
      Reference.lean     the port as it was when frozen (written by `freeze`)
```

Commit everything except what the generated `.gitignore` files list (build output, the generated
lakefile and worker, the copy of the library and the runtime that `enable` copies).

## Types

`bridge` reads the functions' annotations, or a signature you give with
`--types "f(a: int, b: str) -> bool"`. Each Python type has one Lean type:

| Python | Lean | On the wire |
| --- | --- | --- |
| `int` | `Int` | decimal string, any size |
| `bool` | `Bool` | `true` / `false` |
| `str` | `String` | UTF-8 text |
| `float` | `Float` | the 16 hex digits of the IEEE 754 bits; one NaN |
| `bytes` | `ByteArray` | hex |
| `None` | `Unit` | `null` |
| `list[T]` | `List T` | array |
| `tuple[A, B, C]` | `A × B × C` | array |
| `dict[K, V]` | `PyDict K V` (a list of pairs, in insertion order) | array of pairs |
| `T \| None`, `Optional[T]` | `Option T` | `null` or the value |
| `int8` ... `int64`, `uint8` ... `uint64` | `Int8` ... `Int64`, `UInt8` ... `UInt64` | decimal string, in range |

The fixed-width integers are for Go, which `bridge` reads them from, and for `--types` in any
language. Generated inputs stay in their range and always include its two ends, and a value out of
range is refused when it reaches the port. Lean's fixed-width arithmetic wraps around as Go's
does.

The other languages use the same type expressions, written the same way in `--types`:

- **JavaScript and TypeScript**: `bridge` reads TypeScript annotations: `string` is `str`,
  `boolean` is `bool`, `number` is `float`, `bigint` is `int`, `T[]` is a list, `[A, B]` a tuple,
  `Record<string, V>` and `Map<K, V>` a dict, `Uint8Array` bytes, and `T | null`, `T | undefined`
  or `x?: T` an optional. A plain `.js` file needs `--types`. An `int` that is not a `bigint` is a
  number holding an integer, so its inputs stay within ±(2^53 − 1).
- **Ruby**: always `--types`. A function name may be `Module.method`.
- **Go**: the driver reads the types from the function itself; `--types` is not needed.

A port of another language throws `Exc`, the same structure as `PyExc` under a neutral name:
`throw { type := "RangeError", message := "..." }`. Go errors are `error` for `errors.New` and
`fmt.Errorf`, or the error's own type (`strconv.NumError`), and a panic is `panic`.

A function whose own code has a `raise` or an `assert` gets the stub type `Except PyExc T`. When
the original raises only from something it calls (`int("x")`, a dict lookup), `record` notices the
exceptions and tells you to change the type in Port.lean. `PyExc` holds the exception's class name and message, and the port throws the
same class: `throw { type := "ValueError", message := "n is negative" }`. Builtin exceptions go by
their bare name; others by `module.QualName`.

Not supported yet: classes and dataclasses (and Go structs and methods), `set`, `*args` and
`**kwargs` (and their equivalents: rest parameters, variadic Go functions, keyword arguments),
`tuple[T, ...]`, a tuple nested as a non-last element of another tuple, `float32`, and strings with
lone surrogates or that are not UTF-8 (a Lean `String` cannot hold them).

## What `record` refuses

A port computes a result from its arguments. So `record` fails, and says why, when a call of the
original:

- prints anything;
- changes one of its arguments in place;
- returns a value that cannot travel (an object of a class, a set, ...);
- times out or crashes (pass `--allow-dropped` to leave such calls out; the header counts them).

## Where the inputs come from

- **Edges and random values** for each parameter's type. The edges are always tried: integers
  0, ±1, ±2, 10, 100, 255, 256 and the 32- and 64-bit limits and one past them; floats ±0.0, ±1,
  the smallest subnormal, the largest float, ±inf and NaN; strings such as `""`, `" "`, `<&>"'`,
  `é😀` and `"\x00"`; empty lists. `--count N` per function (default 300),
  `--seed` to repeat a recording.
- **The original's own tests:** `record UNIT --from-tests -- -m pytest -q tests` runs your test
  command and records the arguments every call of a ported function receives.
- **A file:** `--inputs calls.jsonl`, one call per line: `{"fn": "escape", "args": [{"str": "<a>"}, {"bool": true}]}`.

The gate's held-out inputs come from the same generators with another seed, plus recorded inputs
with one argument changed. They are never written to disk.

## unit.json

```json
{
  "version": 1,
  "name": "fibonacci",
  "source": "fibonacci.py",
  "import_root": ".",
  "module": "fibonacci",
  "functions": [
    {
      "python": "fib_recursive",
      "lean": "Port.fib_recursive",
      "params": [{"name": "n", "lean_name": "n", "type": {"t": "int"}}],
      "returns": {"t": "list", "of": {"t": "int"}},
      "raises": true,
      "domain": {"n": {"min": -5, "max": 25}}
    }
  ],
  "timeout": 30.0,
  "compare": {"messages": false}
}
```

Fields you may edit:

- `domain`: limits on generated values for a parameter, at every depth: `min`, `max` (integers),
  `max_len` (strings, bytes, lists, dicts) and `alphabet` (the characters strings are made of).
  Use it when the original is slow on large inputs, as the doubly recursive Fibonacci is. Record
  again after changing it.
- `timeout`: seconds per call, for both programs (default 10).
- `compare.messages`: compare exception messages too, not only classes (default false).
- `lean_requires`: extra Lake dependencies for the port, a list of objects with Lake's `require`
  keys (`name`, `scope`, `git`, `rev`, `path`). The lakefile is generated before every build, so
  add them here, not there.

## known-diffs.jsonl

Inputs where the port is meant to differ from the original, one per line:

```json
{"fn": "parse", "args": [{"str": "1e999"}], "reason": "the original overflows to inf; the port raises ValueError, as the spec says"}
```

The gate skips them and lists their number on its first line. When their number grows, the gate
fails until you pass `--accept-known-diffs N`.

## Calling the port from Python

`enable UNIT` adds a marked block to the end of the original's source file. It loads the unit's
runtime and replaces each ported function with a wrapper that binds the arguments to the
original's signature (keywords and defaults work as before), sends them to the port's worker
process, and returns its result or raises the same exception class. `disable UNIT` removes the
block; the file is then byte for byte what it was.

The wrapper raises `PortError`, a subclass of `RuntimeError`, when the port cannot give the
original's kind of answer:

- an argument outside the unit's types, such as an `int` where the original takes a `str`. The
  original would have done whatever it does with it (`html.escape(5)` raises `AttributeError`);
  the port has no such case, and nothing tested it;
- an exception class that cannot be found by its name, or built from a message alone;
- a worker that is missing, crashed or stopped.

`enable` refuses a port that differs from the one the last gate passed (`--force` overrides). The
worker starts on the first call and stops when Python exits. A call costs about 17 µs on a laptop,
most of it the pipe.
