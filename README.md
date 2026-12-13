# lean-anything

**Port the functions that have to be right to Lean, from Python, JavaScript, TypeScript, Ruby or
Go. lean-anything checks each port against the original, and then you prove things about the code
that runs, not about a model of it.**

```
$ lean-anything gate escape
gate: PASS [exception messages not compared; held-out seed 1030666847]

  ok    recording: 472 cases from Python 3.15.2, sources unchanged
  ok    baseline: nothing loosened since the last pass
  ok    recording-rerun: 472 recorded calls run again on the original
  ok    build: the port and its proofs build
  ok    cases: 472/472 match
  ok    held-out-fresh: fresh inputs: 200/200 match
  ok    held-out-near: recorded inputs with one change: 200/200 match
  ok    python-wrapper: 300/300 recorded calls through the Python wrapper callers will use
  ok    stubs: no stub or sorry left
  ok    io: no input, output or foreign code in the port
  ok    kernel-replay: every declaration of the port re-checked by Lean's kernel
  ok    props-proved: 3/3 properties proved, standard axioms only
  ok    rewrite-proved: no frozen reference
  ok    runs-proved-code: the code that runs is the code that was proved
  ok    sources: nothing in the port runs code while compiling or names lean-anything's files
  ok    literals: no recorded result spelled in the port
  ok    props-frozen: 3 properties, unchanged since frozen
```

That's CPython's `html.escape` ported to Lean ([examples/html_escape](examples/html_escape)),
with the original's five `str.replace` calls in the same order. It matches the original on 472
recorded calls and on 400 it never saw. Lean has proved that its output never contains `<` or `>`,
and with `quote=True` no quotation mark. Python code calls it just as it called the original.

## What you get

1. **The same behavior, tested.** The port matches the original on every recorded call, on fresh
   inputs and on recorded inputs with one argument changed: results and exception classes. This
   step is tested, not proved. If the original has a bug, the port has it too, until you decide
   otherwise.
2. **Properties, proved.** You write down what a function must do as Lean properties. They are
   checked against the original's answers first, so a property the original breaks is refused,
   then frozen, then proved about the port.
3. **Rewrites, proved.** Once the first port passes, you can freeze it as the reference. A later
   version, faster or cleaner, needs a theorem that it equals the reference on every input.

So the chain is: the original, tested against the first port, proved equal to every later
version, which has the properties you wrote.

## Results

| Code | Recorded | Held out | Proved | Gate |
| --- | ---: | ---: | --- | ---: |
| [`html.escape`](examples/html_escape), from CPython | 472/472 | 400/400 | no `<` or `>` in the output; with `quote`, no `"` or `'`; never shorter than the input | 3–7 s |
| [`fib_recursive`](examples/fibonacci), from [TheAlgorithms/Python](https://github.com/TheAlgorithms/Python) | 31/31 (every n from -5 to 25) | the recording covers the domain | a linear-time rewrite equals the original's doubly recursive definition for every n; n + 1 numbers for n ≥ 0, `ValueError` below; no negative number | 3–5 s |
| [`escapeStringRegexp`](examples/escape_string_regexp), JavaScript, from [escape-string-regexp](https://github.com/sindresorhus/escape-string-regexp) | 277/277 | 400/400 | no `-` left in the output; text without special characters comes back unchanged | 3–4 s |
| [`Shellwords.shellescape`](examples/shellwords), Ruby, from [ruby/shellwords](https://github.com/ruby/shellwords) | 277/277 (22 raise `ArgumentError`) | 400/400 | raises exactly when the text has a NUL character; the result is never empty | 3–5 s |
| [`Checksum`](examples/adler32), Go, Adler-32 from Go's `hash/adler32` | 104/104 (inputs up to 12,000 bytes) | 304/304 | a loop over the byte array equals the first, list-based port for every input; both 16-bit halves of the `uint32` checksum are below 65521; no data gives 1 | 6–10 s |
| `selftest`: 15 planted wrong ports | | | each refused by the check meant to refuse it | 2 min |

None of the ports found a bug: the originals are small and well tested. They show the whole loop
on code someone else wrote. Gate times are on an M1 MacBook Pro, from runs with and without a
rebuild of the port.

## Quick start

You need Python 3.10 or later and [elan](https://github.com/leanprover/elan), Lean's installer.
lean-anything has no Python dependencies and fetches its Lean toolchain (v4.34.1) on first use.

```sh
uv tool install git+https://github.com/saviorand/lean-anything   # or pipx install git+...
lean-anything doctor
lean-anything selftest      # optional: two minutes, checks that the gate refuses wrong ports
```

Then, in your project's folder:

```sh
lean-anything analyze app/textutil.py           # what can be ported, and what stays in Python
lean-anything bridge app/textutil.py escape     # lean-anything/escape/ with a Lean stub
lean-anything record escape                     # run the original, save what each call does
# write lean-anything/escape/port/Port.lean
lean-anything diff escape                       # until every recorded case matches
# write the properties in port/Props.lean
lean-anything props escape escape:noAngleBrackets
# prove them in port/Proofs.lean
lean-anything gate escape                       # the definition of done; commit gate.json
lean-anything enable escape                     # callers now run the Lean port
lean-anything disable escape                    # and back
```

`record --from-tests -- -m pytest -q tests` also records the calls your own tests make. Functions
without type annotations take `--types "escape(s: str, quote: bool) -> str"`.

The same commands work on JavaScript, TypeScript, Ruby and Go files, except `analyze`, `enable`,
`disable` and `record --from-tests`, which are for Python. See [Languages](#languages).

## With a coding agent

The loop is meant to be run by an agent, with you deciding what the properties are and accepting
anything that loosens the gate.

In Claude Code:

```
/plugin marketplace add saviorand/lean-anything
/plugin install lean-anything@lean-anything
```

The plugin carries the skill and the tool. Then ask, for example, "port `escape` in
app/textutil.py to Lean with lean-anything, and prove that its output has no angle brackets".

Read the first port next to the original. Agents sometimes drift from a translation toward a
program that is easier to prove, and the checks can't tell when both give the same answers. Keep
the first port line for line, and put anything cleverer in a rewrite proved equal to it. The
[post](https://leangineer.com/blog/lean-anything/) shows an example.

For other agents, point them at [skills/lean-anything/SKILL.md](skills/lean-anything/SKILL.md).
It holds the loop, the rules that keep the gate meaningful (port the logic, not the recorded
answers; never edit what lean-anything owns; loosening is your decision), the differences between
Python and Lean semantics that ports trip on, and proof tactics that work without Mathlib.

## What counts as done

`gate` passes only when every check passes, and a check that cannot run fails. In short:

- **Behavior**: every recorded call matches, and so do fresh inputs and recorded inputs with one
  change, which the agent never sees. The same calls go through the Python wrapper that `enable`
  installs.
- **No shortcuts**: no stub or `sorry`; no recorded result pasted into the port; no input or output
  in it (it cannot read the recording); nothing that runs code at compile time.
- **Proofs**: each frozen property has a theorem stated about the very function the worker calls,
  using only Lean's three standard axioms (so no `sorry` and no `native_decide`). Every
  declaration is re-checked by Lean's kernel, which catches theorems added without it.
- **The code that runs is the code that was proved**: no `@[implemented_by]`, `@[extern]`,
  `unsafe` or `partial` under a proved function.
- **Ratchets**: the recording, the frozen properties and the reference can't change, and known
  differences can't grow, without a flag you pass and the gate's first line names.

The checks follow the lessons [mojo-anything](https://github.com/msaelices/mojo-anything) drew
from [rust-anything's history](https://github.com/msaelices/mojo-anything/blob/main/docs/lessons-from-rust-anything.md),
and add the ones proofs need. Every check, and what fails it: [docs/gate.md](docs/gate.md).

## Outside the proof

A theorem covers the Lean function and nothing else. These are trusted, not proved:

- the conversion of values between the original's language and Lean (`runtime/wire.py`, the
  language's driver and `Wire.lean`) and the worker process the port runs in;
- in Python, the wrapper in front of the port, which keeps the original's signature;
- the Lean compiler and runtime, and the original language's own (CPython, Node, Ruby or Go).

The `cases` check runs through all of them, and in Python so does `python-wrapper`, so they are
tested on every gate.

## What to port

Good candidates are the parts the rest of an app depends on: parsing, validation, encoding, money,
permissions, state transitions. Python's and Ruby's integers and Lean's `Int` are all unbounded,
so their integer code ports without overflow. Go's `int64`, `uint32` and the rest become Lean's
`Int64`, `UInt32` and so on, which wrap around exactly as Go's do.

`analyze` and `bridge` tell you up front what stays in Python: code that does I/O or prints,
generators, async code, `*args`, classes, and values that can't cross to Lean (sets, objects,
strings with lone surrogates). Go's structs and methods stay in Go for the same reason. Classes and
structs are next on the [to-do list](#to-do). The supported types are in
[docs/units.md](docs/units.md).

Calls to an enabled port go to a Lean worker process over a pipe, about 17 µs a call. For speed,
use rust-anything or mojo-anything instead; speed isn't the point here.

## Languages

| Language | Runs on | Types come from | Python-only extras it lacks |
| --- | --- | --- | --- |
| Python | Python 3.10 or later | annotations, or `--types` | none |
| JavaScript, TypeScript | Node 22.18 or later, which runs TypeScript itself | TypeScript annotations, or `--types` | `analyze`, `enable`, `--from-tests` |
| Ruby | Ruby 2.6 or later | `--types` | `analyze`, `enable`, `--from-tests` |
| Go | Go 1.22 or later | the code | `analyze`, `enable`, `--from-tests` |

The recording, the held-out inputs, the Lean side, the proofs and every gate check are the same
for all of them. What differs is how values cross:

- **JavaScript** has one number type. A `number` is a Lean `Float` unless `--types` says it only
  holds integers (`int`), and then generated inputs stay within ±(2^53 − 1), where a number is
  exact. A `bigint` is an `Int`. An exception's type is its class name (`RangeError`), and an
  `async` function is awaited.
- **Ruby** functions are top-level methods or methods of a module or class (`Shellwords.escape`).
  A binary (`ASCII-8BIT`) string travels as bytes, any other string as text.
- **Go** functions keep their exact types: `int` is `Int64`, `uint8` is `UInt8`, `[]byte` is a
  `ByteArray`. A last result of type `error` is how a function fails, a panic is an exception of
  type `panic`, and Go units compare error messages, since Go code tells errors apart by them. Map
  keys travel sorted, because Go's map order is random. lean-anything builds a small driver
  program inside the module, behind a build tag that keeps it out of `go build ./...`.

`enable` switches callers in place only for Python. In the other languages the port stays beside
the original, and running the gate in CI keeps the two in step, since it fails when the original
changes.

To call the port itself from another language, [Lungo](https://machinefabric.com/lungo/) generates
packages for Go, TypeScript, Python, Swift, Rust and C from a Lean project. On the Adler-32 port
(Lungo 1.132.0), the generated Go `Checksum` matched `hash/adler32` on 10,008 random inputs of up
to 1 MB, at about 7 ns a byte. The same port compiled by Lean takes 0.35 ns a byte, and
`hash/adler32` takes 0.34 ns.

[docs/new-language.md](docs/new-language.md) describes how a language plugs in.

## Status

Version 0.1.0: the whole loop works on Python, JavaScript, TypeScript, Ruby and Go, with the
gate, the selftest and the five examples above.

## To do

- **Objects as Lean structures:** dataclasses, TypeScript object types and Go structs as values,
  and their methods as functions of `self`. Objects are built by calling the original's
  constructor, so the generated inputs are ones it allows.
- **Methods that change their object**, ported as functions that return the new object, with the
  object recorded before and after each call. Objects reachable from two places at once are
  refused.
- **Stateful objects:** a unit that is a sequence of calls on one object, ported as a Lean state
  machine, so that a property can be an invariant that holds after every call.
- **In-process calls** through [Nerodia](https://github.com/leanprover/nerodia), instead of a
  worker process.
- More examples from real libraries.

## Development

```sh
uv run pytest                    # unit tests, and one Lean test when elan is installed
uv run lean-anything selftest    # the planted wrong ports
```

CI runs both on Linux and macOS with Python 3.10 and 3.13, with Node, Ruby and Go installed so
their drivers are tested too, and runs the gate on all five examples.

## Credits

- [rust-anything](https://github.com/erkamyaman/rust-anything): the workflow, from recording to
  gate.
- [mojo-anything](https://github.com/msaelices/mojo-anything): its
  [lessons from rust-anything](https://github.com/msaelices/mojo-anything/blob/main/docs/lessons-from-rust-anything.md),
  which shaped the gate, and the plugin layout.
- [Diffo](https://github.com/pae-labs/Diffo): differential testing of Lean against the programs it
  describes, and checking properties against the original's answers.
- [lean4checker](https://github.com/leanprover/lean4checker): re-checking declarations with the
  kernel.
- [Nerodia](https://github.com/leanprover/nerodia) (Python modules written in Lean) and
  [lean.py](https://github.com/BasisResearch/lean.py) (bindings between Lean and Python): other
  ways to use the two together. Nerodia is the planned way to call a port in-process.

The examples include code from CPython (PSF License), TheAlgorithms/Python (MIT),
escape-string-regexp by Sindre Sorhus (MIT), ruby/shellwords (Ruby license or BSD-2-Clause) and
Go (BSD-3-Clause); each file says so at the top.

Not to be confused with [huaiwen/LEAN-Anything](https://github.com/huaiwen/LEAN-Anything), which
turns rule documents into Lean specifications.

Made by [Leangineer](https://leangineer.com).
[Join the Discord](https://discord.gg/ACKNs7ZJPj) to talk about building software in Lean.

## License

MIT
