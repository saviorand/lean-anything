# lean-anything

**Rewrite the Python functions that have to be right in Lean. lean-anything checks the Lean
version against the original at every step, then you prove things about the code that runs, not
about a model of it.**

```
$ lean-anything gate escape
gate: PASS [exception messages not compared; held-out seed 794721717]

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

That is CPython's `html.escape`, ported to Lean ([examples/html_escape](examples/html_escape)).
The port gives the same result as the original on 472 recorded calls and on 400 calls it never
saw, and Lean has proved, for every string, that its output contains no `<` or `>`, and with
`quote=True` no quotation mark. Python code calls it the same way it called the original.

## Why Lean

Tools like [rust-anything](https://github.com/erkamyaman/rust-anything) check a port by running
it. Its README says so: "Not a proof. Rust Anything checks that a port matches the original
program on the cases it ran." A theorem in Lean holds for every input, and Lean checks the proof
step by step, so it doesn't matter that an agent wrote it.

Usually such theorems are about a model written next to the code, and the model can drift from the
code. [Diffo](https://github.com/pae-labs/Diffo) ran Lean models against the programs they
describe and found 138 errors in the models of 19 projects (as of 2026-12-08). In one, Julia
computes `log2(5.0e-324)` as -1074 and the model returns -1023, though a proved theorem says
`log2(2^k) = k`. The theorem was about a second definition of `log2`, not the one the model uses.

With lean-anything the Lean is the code that runs, and the gate checks that each theorem is about
that code.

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
| [`html.escape`](examples/html_escape), from CPython | 472/472 | 400/400 | no `<` or `>` in the output; with `quote`, no `"` or `'`; never shorter than the input | 9 s |
| [`fib_recursive`](examples/fibonacci), from [TheAlgorithms/Python](https://github.com/TheAlgorithms/Python) | 31/31 (every n from -5 to 25) | the recording covers the domain | a linear-time rewrite equals the original's doubly recursive definition for every n; n + 1 numbers for n ≥ 0, `ValueError` below; no negative number | 12 s |
| `selftest`: 15 planted wrong ports | | | each refused by the check meant to refuse it | 2 min |

Neither port found a bug: both originals are small and well tested. They show the whole loop on
code someone else wrote. Times are on a laptop and include building the Lean code.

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

- the conversion of values between Python and Lean (`runtime/wire.py` and `Wire.lean`) and the
  worker process the port runs in;
- the Python wrapper in front of the port, which keeps the original's signature;
- the Lean compiler and runtime, and CPython.

The `cases` and `python-wrapper` checks run through all of them, so they are tested on every gate.

## What to port

Good candidates are the parts the rest of an app depends on: parsing, validation, encoding, money,
permissions, state transitions. Python's `int` and Lean's `Int` are both unbounded, so integer code
ports without overflow.

`analyze` and `bridge` tell you up front what stays in Python: code that does I/O or prints,
generators, async code, `*args`, classes, and values that can't cross to Lean (sets, objects,
strings with lone surrogates). The supported types are in [docs/units.md](docs/units.md).

Calls to an enabled port go to a Lean worker process over a pipe, about 17 µs a call. For speed,
use rust-anything or mojo-anything instead; speed isn't the point here.

## Languages

| Language | Status |
| --- | --- |
| Python | works |
| Others | not yet |

lean-anything has two layers. The values on the wire, the worker the port compiles to, the
recording, the proof audit and the gate's checks don't depend on the source language. A language
adds a driver that runs the original and answers JSON lines, a type mapping, an analysis and a way
to switch callers over. [docs/new-language.md](docs/new-language.md) describes both layers. Open
an issue if you want to add one.

## Status

Version 0.1.0: the whole loop works on Python, with the gate, the selftest and the two examples
above. Planned: calling the port in-process through [Nerodia](https://github.com/leanprover/nerodia)
instead of a worker process, classes as Lean structures, and more examples from real libraries.

## Development

```sh
uv run pytest                    # unit tests, and one Lean test when elan is installed
uv run lean-anything selftest    # the planted wrong ports
```

CI runs both on Linux and macOS with Python 3.10 and 3.13, and runs the gate on both examples.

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

The examples include code from CPython (PSF License) and TheAlgorithms/Python (MIT); each file
says so at the top.

Not to be confused with [huaiwen/LEAN-Anything](https://github.com/huaiwen/LEAN-Anything), which
turns rule documents into Lean specifications.

Made by [Leangineer](https://leangineer.com).
[Join the Discord](https://discord.gg/ACKNs7ZJPj) to talk about building software in Lean.

## License

MIT
