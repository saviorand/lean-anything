---
name: lean-anything
description: Port Python, JavaScript, TypeScript, Ruby or Go functions to Lean 4 with lean-anything, checked against the original on recorded and held-out inputs, then prove properties about the code that runs. Use when the user asks to port, rewrite or verify code from one of those languages in Lean, to prove something about one of its functions, or mentions lean-anything, a unit under lean-anything/, or its gate.
---

# lean-anything

lean-anything ports Python, JavaScript, TypeScript, Ruby and Go functions to Lean one unit at a
time. The original stays the oracle:
every step is checked against what it does. Then you prove properties about the Lean function that
actually runs. `lean-anything gate UNIT` is the definition of done.

Run every command from the user's project folder (the one that has, or will have, `lean-anything/`).
If `lean-anything` is not on the PATH, install it with
`uv tool install git+https://github.com/saviorand/lean-anything`, or run `bin/lean-anything` from a
checkout of the repository (it needs only Python 3.10 or later). `lean-anything doctor` checks Lean and
the runtimes of the languages (Python, Node, Ruby, Go). The Lean toolchain is pinned (`leanprover/lean4:v4.34.1`), without Mathlib.

## The loop

1. For Python, `lean-anything analyze FILE`: which functions can be ported and which stay in
   Python. Port only the "ready" ones; for "needs types", pass `--types` to bridge. Do not port
   what "stays in Python" (I/O, printing, generators, classes). Other languages have no `analyze`:
   pick functions that take and return plain values and do no I/O.
2. `lean-anything bridge FILE FN... [--name UNIT] [--types "f(a: int) -> str"]`: makes
   `lean-anything/UNIT/` with `port/Port.lean` holding a stub per function.
3. `lean-anything record UNIT [--count N] [--from-tests -- -m pytest -q tests]` (`--from-tests` is
   for Python only): runs the original
   and saves what each call does. If the original is slow on large inputs, set a `domain` in
   unit.json first (docs/units.md).
4. Write the port in `port/Port.lean`, from the original's source. Then `lean-anything diff UNIT`
   until every recorded case matches.
5. Properties: agree with the user on what each function must do, write them in `port/Props.lean`,
   then `lean-anything props UNIT FN:PROP...`. This checks them against the original's answers and
   freezes them.
6. Prove each property in `port/Proofs.lean`.
7. `lean-anything gate UNIT`. Fix what fails, until PASS. The gate writes `gate.json`: tell the
   user to commit it.
8. Optional, for a faster or cleaner version: `lean-anything freeze UNIT` freezes the passing port
   as `port/Reference.lean`. Rewrite `Port.lean`, then prove `Port.f xs = Reference.f xs` for each
   function in Proofs.lean (add `import Reference` there). Proving the properties about the
   reference and rewriting with the equality carries them over.
9. Python only: `lean-anything enable UNIT` switches the callers to the port; `disable UNIT`
   switches back. Ask the user before enabling: it edits their source file.

## Rules

These keep the result trustworthy. Breaking one makes the gate meaningless, even if it passes.

- **Port the logic, not the answers.** Never read recorded outputs to write the port, never
  special-case inputs, never paste a recorded result. The gate runs inputs you have not seen.
- **Do not edit what lean-anything owns**: `recording.jsonl`, `frozen.json`, `gate.json`,
  `Reference.lean`, and `Props.lean` once frozen. Do not edit generated files (`lakefile.toml`,
  `LeanAnythingGen/`).
- **Loosening is the user's decision.** Do not pass `--recording-changed`, `--props-changed`,
  `--reference-changed`, `--accept-known-diffs`, `enable --force` or `record --allow-dropped`,
  do not add lines to `known-diffs.jsonl`, and do not narrow a `domain` in unit.json to avoid
  failing inputs, unless the user decided it. When the original has a bug, port the bug, and tell the user.
- **Prove the theorem about the function the worker calls**: `∀ xs, Props.P xs (Port.f xs)`, with
  `Port.f` itself, not a copy or a helper with the same body.
- **Nothing the kernel does not check**: no `sorry`, `native_decide`, `axiom`, `debug.skipKernelTC`
  or `implemented_by`/`extern`/`unsafe` anywhere a proved function reaches. No `partial def` in a
  proved function: use structural recursion or `termination_by`.
- **No metaprogramming in the port**: no `import Lean`, `run_cmd`, `elab`, `#eval`, `include_str`
  or `initialize`.
- A literal that the logic truly needs and that also appears in the recording (a magic number of
  the algorithm) takes the comment `-- lean-anything: literal <reason>` on its line. Use it only
  when the original's source has the value in another form.

## Python semantics in Lean

Write the port so it gives the original's results, including its edge cases:

- `//` and `%` on integers floor in Python. Lean's `/` and `%` on `Int` are Euclidean and differ
  when the divisor is negative (`7 / -2` is -3 in Lean, `7 // -2` is -4 in Python). Use
  `Int.fdiv` and `Int.fmod`.
- `len(s)` and indexing count code points: use `s.length` and `s.toList`, not byte positions.
- `str.lower()` and `str.upper()` handle all of Unicode; `Char.toLower` and `String.toLower` change
  only ASCII letters.
- `round()` rounds half to even; `Float.round` rounds half away from zero.
- `str(1.5)` is `"1.5"`; Lean's `toString (1.5 : Float)` is `"1.500000"`.
- Python's `int` and Lean's `Int` are both unbounded. Floats are IEEE doubles in both.
- A function that raises returns `Except PyExc T` and throws the same class:
  `throw { type := "ValueError", message := "n is negative" }`. Exception messages are compared
  only if unit.json says so.
- `dict` is `PyDict K V`, a list of pairs in insertion order.

## Other languages in Lean

Ports of other languages throw `Exc` (the same structure as `PyExc`) with the original's exception
type. `docs/units.md` has each language's type mapping.

- **JavaScript, TypeScript**: types come from TypeScript annotations, or `--types` for `.js`. A
  `number` is a `Float`; with `--types ... int` it is an `Int` within ±(2^53 − 1). `s.length` and
  indexing count UTF-16 code units, not code points: they differ from `String.length` outside the
  Basic Multilingual Plane. `throw new RangeError(m)` is `throw { type := "RangeError", message := m }`.
- **Ruby**: always `--types`; a method of a module is named `Module.method`. Integers are
  unbounded like `Int`; `Integer#/` and `%` floor, so use `Int.fdiv` and `Int.fmod`.
- **Go**: types come from the code. `int` is `Int64`, `uint32` is `UInt32` and so on, and Lean's
  arithmetic on them wraps around as Go's does; keep the same types in the port. `/` and `%`
  truncate toward zero, which Lean's `Int64` and `Int32` division also does. Go panics on division by
  zero where Lean returns 0: check the divisor and throw `panic`. A function returning
  `(T, error)` throws: `errors.New("x")` and `fmt.Errorf` are type `error`, and messages are
  compared. A panic is type `panic`. Proofs about fixed-width integers move to `Nat` with
  `UInt32.lt_iff_toNat_lt`, `UInt32.toNat_and` and the like, or use `bv_decide`
  (`import Std.Tactic.BVDecide`).

## Proofs without Mathlib

- `split_ifs` is Mathlib; in core use `repeat' split` then `all_goals simp_all`, or `by_cases h : c`
  then `simp only [h, ite_true, ite_false]`.
- `omega` closes linear arithmetic over `Int` and `Nat`; `decide` closes small decidable goals.
- To state a goal after unfolding, `show` the exact form you expect, then prove it.
- For a property of a recursive function, prove a lemma by `induction` with `generalizing` the
  accumulator, as in examples/fibonacci.
- `String.toList_ofList`, `String.length_toList` and the `List` lemmas (`List.mem_flatMap`,
  `List.length_map`, ...) move string goals to lists.

## Reading the gate

The first line is the verdict, with every loosening in brackets. Each failing check prints its
first differences and a `fix:` line. `docs/gate.md` explains every check. Common failures:

- `cases`: the port disagrees on a recorded call. `lean-anything diff UNIT` lists every one.
- `held-out-fresh` / `held-out-near`: it agrees on the recording but not on new inputs. Port the
  logic, not the cases.
- `props-proved: no theorem states …`: the theorem is missing, or is about another function, or
  its statement differs from the one printed.
- `literals`: a recorded result is spelled in the port. Compute it.
- `recording`: the original's source or the language's version changed. Record again; the user
  decides on `--recording-changed`.

When you report to the user, quote the gate's first line and say which checks failed, or that it
passed.
