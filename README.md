<a name="readme-top"></a>

<div align="center">
  <h3 align="center">lean-anything</h3>

  <p align="center">
    Port functions to Lean from Python, JavaScript, TypeScript, Ruby or Go, and prove things about them
    <br/>

   ![Python and Lean][language-shield]
   [![MIT License][license-shield]][license-url]
   [![Contributors Welcome][contributors-shield]][contributors-url]

  </p>
</div>

## Overview

lean-anything moves the functions that have to be right into Lean. An agent writes each port.
lean-anything checks it against the original, including on inputs the agent never saw, and then
you prove properties about the Lean code that actually runs, not about a model of it.

```
$ lean-anything gate escape
gate: PASS [exception messages not compared; held-out seed 1030666847]
  ...
  ok    cases: 472/472 match
  ok    held-out-fresh: fresh inputs: 200/200 match
  ok    held-out-near: recorded inputs with one change: 200/200 match
  ...
  ok    props-proved: 3/3 properties proved, standard axioms only
  ...
  ok    runs-proved-code: the code that runs is the code that was proved
  ...
```

That's CPython's `html.escape`, ported with the original's five `str.replace` calls in the same
order. Lean has proved that its output never contains `<` or `>`, and with `quote=True` no
quotation mark. The [write-up](https://leangineer.com/blog/lean-anything/) tells how its first port
passed every check and still wasn't a translation.

Version 0.1.0, tested with Lean v4.34.1 on macOS and Linux.

- [x] Python, JavaScript, TypeScript, Ruby and Go
- [x] A gate of 19 checks, and a selftest that plants 15 wrong ports for it to refuse
- [x] Properties checked against the original's answers, then frozen and proved
- [x] Faster rewrites proved equal to the first port
- [x] Python callers switch to the port with one command, and back with another

## Getting Started

You need Python 3.10 or later and [elan](https://github.com/leanprover/elan). lean-anything has no
Python dependencies and fetches its Lean toolchain on first use.

```sh
uv tool install git+https://github.com/saviorand/lean-anything   # or pipx install git+...
lean-anything doctor
```

The loop is meant for a coding agent, with you deciding what the properties say. In Claude Code:

```
/plugin marketplace add saviorand/lean-anything
/plugin install lean-anything@lean-anything
```

Then ask, for example, "port `escape` in app/textutil.py to Lean with lean-anything, and prove that
its output has no angle brackets". Other agents can read
[skills/lean-anything/SKILL.md](skills/lean-anything/SKILL.md).

Read the first port next to the original. An agent sometimes writes a different program that is
easier to prove, and the checks can't tell when both give the same answers. Keep the first port
line for line, and prove anything cleverer equal to it.

The same loop by hand:

```sh
lean-anything bridge app/textutil.py escape          # a Lean stub for the function
lean-anything record escape                          # run the original, save every call
# write the port in lean-anything/escape/port/Port.lean
lean-anything diff escape                            # until every recorded call matches
# write properties in port/Props.lean
lean-anything props escape escape:noAngleBrackets    # check them against the original, freeze
# prove them in port/Proofs.lean
lean-anything gate escape                            # all checks; commit gate.json
lean-anything enable escape                          # Python callers now run the port
```

| Language | Needs | Types come from |
| --- | --- | --- |
| Python | 3.10 or later | annotations, or `--types "escape(s: str, quote: bool) -> str"` |
| JavaScript, TypeScript | Node 22.18 or later | TypeScript annotations, or `--types` |
| Ruby | 2.6 or later | `--types` |
| Go | 1.22 or later | the code |

`analyze`, `enable` and `record --from-tests` are for Python only. In the other languages the port
stays beside the original, and the gate in CI keeps the two in step, since it fails when the
original changes. How values cross between each language and Lean: [docs/units.md](docs/units.md).

## Examples

| Port | Proved |
| --- | --- |
| [`html.escape`](examples/html_escape), from CPython | no `<` or `>` in the output; with `quote`, no `"` or `'`; never shorter than the input |
| [`fib_recursive`](examples/fibonacci), from TheAlgorithms/Python | a linear-time rewrite equals the doubly recursive original for every n |
| [`escapeStringRegexp`](examples/escape_string_regexp), JavaScript | no `-` left in the output; text without special characters comes back unchanged |
| [`Shellwords.shellescape`](examples/shellwords), Ruby | raises exactly when the text has a NUL character; the result is never empty |
| [`Checksum`](examples/adler32), Go's Adler-32 | a loop over the byte array equals the first, list-based port; both 16-bit halves stay below 65521 |

Each gate takes 3 to 10 seconds on an M1 MacBook Pro. None of the ports found a bug, since the
originals are small and well tested, but they run the whole loop on code someone else wrote.

## The gate

- **Behavior is tested.** Every recorded call has to match, and so do 400 inputs the agent never
  saw: 200 fresh ones and 200 recorded ones with one argument changed, from a new seed each run.
- **Properties are proved.** Each one needs a theorem about the very function that runs, using
  only Lean's three standard axioms, and every declaration is re-checked by Lean's kernel.
- **The code that runs is the code that was proved.** No `@[implemented_by]`, `@[extern]`,
  `unsafe` or `partial` under a proved function.
- **No shortcuts.** No `sorry`, no I/O, no recorded results pasted into the port, nothing that runs
  at compile time.
- **Nothing loosens quietly.** The recording, the properties and the reference can't change
  without a flag, and the gate's first line names it.

Every check, and what fails it: [docs/gate.md](docs/gate.md).

## Limits

- **Only functions that compute a result from their arguments.** I/O, Python's generators and async
  code, `*args`, classes and Go structs stay in the original language, and `analyze` and
  `bridge` say so up front.
- **The glue is tested, not proved.** Converting values between the languages, the Python wrapper,
  and the compilers and runtimes on both sides are trusted, and every gate runs the recorded calls
  through them.
- **It isn't for speed.** An enabled port runs in a Lean worker process, about 17 µs a call. For
  speed, use rust-anything or mojo-anything.

## Roadmap

- [ ] Objects as Lean structures, built through the original's constructor, and their methods
- [ ] Methods that change their object
- [ ] Stateful objects as Lean state machines, with invariants as properties
- [ ] In-process calls through [Nerodia](https://github.com/leanprover/nerodia) instead of a
      worker process
- [ ] More examples from real libraries

## Related

- [Lungo](https://machinefabric.com/lungo/) — generates Go, TypeScript, Python, Swift, Rust and C
  packages from a Lean project, so other code can call a port directly
- [Nerodia](https://github.com/leanprover/nerodia) and [lean.py](https://github.com/BasisResearch/lean.py)
  — other ways to use Lean from Python
- [huaiwen/LEAN-Anything](https://github.com/huaiwen/LEAN-Anything) — a different project, which
  turns rule documents into Lean specifications

## Contributing

Contributions are welcome, particularly new languages ([docs/new-language.md](docs/new-language.md))
and ports of real library code. To run the tests:

```sh
uv run pytest                    # unit tests
uv run lean-anything selftest    # the 15 planted wrong ports, about two minutes
```

Questions, and ports to show: the [Leangineer Discord](https://discord.gg/ACKNs7ZJPj).

## License

Distributed under the MIT License. See [LICENSE](LICENSE) for more information. The examples
include code from CPython (PSF License), TheAlgorithms/Python (MIT), escape-string-regexp (MIT),
ruby/shellwords (Ruby license or BSD-2-Clause) and Go (BSD-3-Clause); each file says so at the top.

## Acknowledgments

* [rust-anything](https://github.com/erkamyaman/rust-anything), whose workflow this follows, from
  recording to gate
* [mojo-anything](https://github.com/msaelices/mojo-anything) and its
  [lessons from rust-anything](https://github.com/msaelices/mojo-anything/blob/main/docs/lessons-from-rust-anything.md),
  which shaped the gate
* [Diffo](https://github.com/pae-labs/Diffo), for testing Lean against the program it describes and
  checking properties against the original's answers
* [lean4checker](https://github.com/leanprover/lean4checker), for re-checking declarations with the
  kernel

<!-- MARKDOWN LINKS & IMAGES -->
[language-shield]: https://img.shields.io/badge/language-python%20%2B%20lean4-blueviolet
[license-shield]: https://img.shields.io/github/license/saviorand/lean-anything?logo=github
[license-url]: https://github.com/saviorand/lean-anything/blob/main/LICENSE
[contributors-shield]: https://img.shields.io/badge/contributors-welcome!-blue
[contributors-url]: https://github.com/saviorand/lean-anything#contributing
