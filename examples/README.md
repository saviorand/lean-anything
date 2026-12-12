# Examples

Two ports of code someone else wrote, each with its recording, properties, proofs and the
`gate.json` of its last pass. To run a gate, from the example's folder:

```sh
cd examples/html_escape
lean-anything gate escape
```

The recordings were made on Python 3.15.2, and the gate refuses a recording made on another
version. Run the originals on 3.15.2 (`LEAN_ANYTHING_PYTHON=/path/to/python3.15`), or record again
with `lean-anything record UNIT` and accept the new recording with `--recording-changed`.

## html_escape

`escape` from CPython's `html` module, copied verbatim. The port maps each character to its
replacement in one pass, where the original calls `str.replace` five times; the two agree because
no replacement inserts a character a later one replaces.

- Recorded: 472 calls (9 edge cases, 463 generated), with `--types "escape(s: str, quote: bool) -> str"`
  since the original has no annotations.
- Proved, for every string: the output has no `<` or `>`; with `quote=True` it has no `"` or `'`;
  it is never shorter than the input.

## fibonacci

`fib_recursive` from TheAlgorithms/Python, which computes each Fibonacci number by the doubly
recursive definition, in exponential time. Its `domain` in unit.json limits n to -5..25, so the
recording holds every input and the held-out checks have nothing left to run.

- The first port was a literal translation, frozen with `lean-anything freeze` as
  `port/Reference.lean`.
- The current port computes each number from the two before it, in linear time, and
  `Proofs.fib_recursive_eq_reference` proves it equal to the reference for every integer n.
- Proved about the reference, and carried over by that equality: for n ≥ 0 the result has n + 1
  numbers, for n < 0 it raises `ValueError`; no number is negative.
