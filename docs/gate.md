# The gate

`lean-anything gate UNIT` decides whether a port is done. It passes only when every check passes,
and a check that cannot run fails: when the port does not build, the checks that need a build are
listed as not run, and the verdict counts them.

The first line is the verdict. Everything that makes this pass weaker than the default is listed
in brackets after it:

```
gate: PASS [baseline: none; exception messages not compared; held-out seed 2026 (chosen by --seed)]
```

Exit code 0 is a pass and 1 a failure. `--json` prints the same report as JSON.

## The checks

In the order they run.

| Check | What it does | What fails it |
| --- | --- | --- |
| `recording` | Starts the original and compares it with the recording's header | The language's version, the original's source files or unit.json's functions changed since recording |
| `baseline` | Compares with the last pass (see below) | The recording, the frozen properties or the frozen reference changed, or known differences grew, without the flag that accepts it |
| `recording-rerun` | Runs every recorded call on the original again | A call does something else now: the recording was edited, or the original is not deterministic |
| `build` | `lake build` of the port, its properties, proofs and the worker | Any Lean error |
| `cases` | Replays every recorded call on the port | Any difference in the result or the exception class (and message, if compared) |
| `reference-cases` | The same, on the frozen reference (after `freeze`) | Any difference |
| `held-out-fresh` | Generates inputs the recording does not have, from a new seed, and runs both programs | Any difference. A port that memorized the recording fails here |
| `held-out-near` | Takes recorded inputs and changes one argument a little | Any difference. Catches ports that special-case recorded inputs |
| `python-wrapper` | Python units only: calls up to 300 recorded cases through the same Python wrapper `enable` installs | Any difference: the wrapper, argument binding or exception mapping is wrong |
| `stubs` | Collects the axioms each ported function depends on | `sorryAx`: a stub or a `sorry` is left |
| `io` | Follows every constant a ported function reaches, through definitions, `partial` and `@[implemented_by]` code | It reaches `IO` or `unsafeBaseIO` (or another `unsafe…` function of Lean's library), or `@[extern]` code outside Lean's core library. A port computes its result; it cannot read the recording. The machine's word size (`System.Platform.numBits`, which every `USize` mentions) is not input |
| `kernel-replay` | Re-checks every declaration of the port's modules with Lean's kernel, as lean4checker does | A declaration the kernel rejects, such as a theorem added with `debug.skipKernelTC` |
| `props-proved` | For each frozen property `P` of function `f`, looks for a theorem whose statement is `∀ xs, P xs (f xs)`, about the `f` the worker calls | No such theorem, or the theorem depends on an axiom beyond `propext`, `Classical.choice` and `Quot.sound` (`sorry`, `native_decide`, an axiom of your own) |
| `rewrite-proved` | After `freeze`: looks for `∀ xs, Port.f xs = Reference.f xs` for each function | No such theorem, or non-standard axioms |
| `runs-proved-code` | For each function with a theorem, checks what replaces it at run time | `@[implemented_by]`, `@[extern]`, `unsafe` or `partial` anywhere it reaches: the code that runs would differ from the code that was proved |
| `sources` | Scans the port's Lean files, with comments and strings removed | `include_str`, `initialize`, `run_cmd`, `run_elab`, `run_meta`, `elab`, `#eval`, `import Lean`, or the name of one of lean-anything's files |
| `literals` | Looks for recorded results spelled in the port | A recorded string of 3 or more characters, or a recorded integer of absolute value 100 or more, that the port contains and the original's source does not |
| `props-frozen` | Hashes Props.lean | It changed since `props` froze it |
| `reference-frozen` | Hashes Reference.lean | It changed since `freeze` wrote it |

The theorem search compares statements up to reducible unfolding, so the theorem may name its
variables as it likes, but it must be about the very function: a theorem about a copy of `f`, or
about a helper, does not count, even if it is true.

When the recording covers the whole input domain (every input the unit's domain allows is already
recorded), the two held-out checks have nothing to run. They pass and say so, and the first line
lists `held-out: the recording covers the input domain`.

## Baseline and ratchets

A pass writes `gate.json`: the hash of the recording, the number of known differences, the frozen
properties and their hash, the reference's hash, the held-out seed and a hash of the port. Commit
it.

The next gate compares with the `gate.json` committed at `HEAD` (or, outside git, the working
copy). Anything that would make the next pass easier fails the `baseline` check until you accept
it with a flag:

| Change | Flag |
| --- | --- |
| A new recording | `--recording-changed` |
| More known differences | `--accept-known-diffs N`, with the new count |
| Properties changed or removed | `--props-changed` |
| The reference frozen again | `--reference-changed` |

Each accepted change is listed on the first line. These flags are decisions for a person. An agent
should not pass them on its own.

## Loosenings on the first line

| Text | Meaning |
| --- | --- |
| `baseline: none` / `baseline: working copy` | No committed gate.json to compare with |
| `exception messages not compared` | Only exception classes are compared (set `"compare": {"messages": true}` in unit.json to compare messages) |
| `held-out seed N` | The seed of the held-out inputs; random unless `--seed` chose it |
| `--held-out N` | Fewer or more held-out inputs than the default 200 per function |
| `N known differences` | Inputs listed in known-diffs.jsonl are skipped |
| `N literals let through` | Lines marked `-- lean-anything: literal <reason>` |
| `no properties frozen` | Nothing is proved about the port's behavior |

## What the gate does not check

- That the properties say what you meant. They are checked against the original's answers before
  they are frozen, so a property the original breaks is refused, but a weak property passes.
- Inputs outside the unit's domain, or outside the types: a property is proved for every Lean value
  of the type, while the equality with the original is tested only.
- The wire codec, the worker, the Lean compiler, the drivers and the original's runtime (CPython,
  Node, Ruby, Go). The `python-wrapper` and `cases` checks run through them, so they are tested,
  not proved.

## selftest

`lean-anything selftest` builds a scratch project from a small fixture, checks that the correct
port passes, then plants 15 wrong ports one at a time and checks that each is refused by the check
meant to refuse it:

| Planted fault | Refused by |
| --- | --- |
| A stub left in a function | `stubs` |
| A wrong port | `cases` |
| Answers memorized from the recording | `held-out-fresh` |
| A recorded result pasted into the port | `literals` |
| A proof left as `sorry` | `props-proved` |
| A proof using `native_decide` | `props-proved` |
| A theorem about a second definition | `props-proved` |
| An `@[implemented_by]` swap on a proved function | `runs-proved-code` |
| A hidden file read | `io` |
| A theorem forged with `debug.skipKernelTC` | `kernel-replay` |
| Properties edited after freezing | `props-frozen` |
| A recorded outcome edited | `recording-rerun` |
| A file read while compiling (`include_str`) | `sources` |
| The frozen reference edited | `reference-frozen` |
| A rewrite without an equivalence proof | `rewrite-proved` |

It takes about two minutes. `--only TEXT` runs the rows whose name contains TEXT, and `--keep`
keeps the scratch project to look at.
