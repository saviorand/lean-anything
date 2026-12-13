# Examples

Five ports of code someone else wrote, from Python, JavaScript, Ruby and Go, each with its
recording, properties, proofs and the `gate.json` of its last pass. To run a gate, from the example's folder:

```sh
cd examples/html_escape
lean-anything gate escape
```

The gate refuses a recording made on another version of the language. The recordings were made
on Python 3.15.2, Node 26.13.1, Ruby 4.0.10 and Go 1.27.5. Run the originals on those versions
(for example `LEAN_ANYTHING_PYTHON=/path/to/python3.15` or `LEAN_ANYTHING_RUBY=/path/to/ruby`), or
record again with `lean-anything record UNIT` and accept the new recording with
`--recording-changed`.

## html_escape

`escape` from CPython's `html` module, copied verbatim.

- Recorded: 472 calls (9 edge cases, 463 generated), with `--types "escape(s: str, quote: bool) -> str"`
  since the original has no annotations.
- The port makes the original's five replacements in its order, with a `replaceChar` helper for
  Python's `str.replace` with a one-character pattern.
- Proved, for every string: the output has no `<` or `>`; with `quote=True` it has no `"` or `'`;
  it is never shorter than the input. Each proof follows the five replacements: a replacement
  removes its character, and none of the entities holds `<`, `>` or a quotation mark.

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

## escape_string_regexp

`escapeStringRegexp` from [escape-string-regexp](https://github.com/sindresorhus/escape-string-regexp)
5.0.0, a JavaScript package that escapes text for use inside a regular expression. Copied
verbatim.

- Recorded: 277 calls (8 edge cases, 269 generated) on Node, with
  `--types "escapeStringRegexp(string: str) -> str"`, since a `.mjs` file has no type annotations.
  Its `throw` fires only for an argument that is not a string, which a `String` can't be.
- The port makes the original's two `replace` calls in order, with a `replaceEach` helper for a
  pattern that matches one character at a time.
- Proved, for every string: no `-` is left in the output, so it can go inside a character class
  under the `u` flag; text without special characters comes back unchanged.

## shellwords

`Shellwords.shellescape` from [ruby/shellwords](https://github.com/ruby/shellwords) 0.3.0, which
quotes text so a POSIX shell reads it as one word. Copied verbatim.

- Recorded: 277 calls on Ruby, with `--types "Shellwords.shellescape(str: str) -> str"`. 22 of them
  raise `ArgumentError`, for text with a NUL character.
- The port returns `''` for empty text, throws the same `ArgumentError` for a NUL character, and
  otherwise makes the original's two `gsub` calls in order.
- Proved, for every string: it raises exactly when the text has a NUL character; the result is
  never empty, so the shell always sees an argument.

## adler32

`Checksum` from Go's `hash/adler32`, with the `update` function it calls, copied from Go 1.27.5
into a module of its own (`go.mod`).

- Types: read by the Go driver from the function itself: `Checksum(data []byte) uint32` is
  `(data : ByteArray) : UInt32`. Its `domain` in unit.json allows inputs up to 12,000 bytes, so
  some of them take more than one of `update`'s 5552-byte pieces.
- Recorded: 104 calls (4 edge cases, 100 generated, `--count 100` to keep the file near 1 MB).
- The port keeps Go's `uint32` arithmetic, which wraps around as Go's does, and Go's pieces of at
  most 5552 bytes, after each of which both sums are reduced modulo 65521.
- The first port read the bytes as a list, with `take` and `drop` for the pieces. It is frozen as
  `port/Reference.lean`. The current port takes each piece with `extract`, like Go's `p[:nmax]`,
  and loops over it with a machine-size index (`USize`), which always fits a piece of 5552 bytes.
  `Proofs.Checksum_eq_reference` proves the two equal for every input.
- Compiled by Lean, the current port takes about 0.35 ns a byte on 1 MB, the same as Go's
  `hash/adler32` (0.34 ns), against 1.6 ns for an earlier version that indexed with `Nat`.
- Proved about the reference, and carried over by that equality: both 16-bit halves of the
  checksum are below 65521; the checksum of no data is 1.
