import LeanAnything
open LeanAnything

/-!
The port. Write each function so it does what the original does: same results, same exception
classes (return `Except Exc α` and `throw { type := "RangeError", message := "..." }`).

Rules the gate checks:
- keep the names and argument types of the functions below: the worker calls them;
- no `sorry`, no input or output, and no `@[implemented_by]`, `@[extern]`, `unsafe` or
  `partial` in a function that has a theorem;
- never spell an answer from the recording: the gate tries inputs the recording does not have.
-/

namespace Port

/-- JavaScript's `s.replace(/[...]/g, replacement)` for a pattern that matches one character at a
time: each character `c` that `pattern` matches becomes `replacement c`, the others stay. -/
def replaceEach (s : String) (pattern : Char → Bool) (replacement : Char → String) : String :=
  String.ofList (s.toList.flatMap fun c => if pattern c then (replacement c).toList else [c])

/-- The characters `/[|\\{}()[\]^$+*?.]/` matches. -/
def special (c : Char) : Bool := "|\\{}()[]^$+*?.".toList.contains c

/-- Port of `escapeStringRegexp` in `escape_string_regexp.mjs`. Its `throw` fires only for an
argument that is not a string, which the declared type rules out, so the port returns a String. -/
def escapeStringRegexp (string : String) : String :=
  let s := replaceEach string special (fun c => "\\" ++ c.toString) -- '\\$&'
  replaceEach s (· == '-') (fun _ => "\\x2d")

end Port
