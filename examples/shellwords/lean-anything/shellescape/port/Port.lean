import LeanAnything
open LeanAnything

/-!
The port. Write each function so it does what the original does: same results, same exception
classes (return `Except Exc α` and `throw { type := "ArgumentError", message := "..." }`).

Rules the gate checks:
- keep the names and argument types of the functions below: the worker calls them;
- no `sorry`, no input or output, and no `@[implemented_by]`, `@[extern]`, `unsafe` or
  `partial` in a function that has a theorem;
- never spell an answer from the recording: the gate tries inputs the recording does not have.
-/

namespace Port

/-- Ruby's `str.gsub!(/[...]/, replacement)` for a pattern that matches one character at a time:
each character `c` that `pattern` matches becomes `replacement c`, the others stay. -/
def gsubEach (s : String) (pattern : Char → Bool) (replacement : Char → String) : String :=
  String.ofList (s.toList.flatMap fun c => if pattern c then (replacement c).toList else [c])

/-- The characters `/[^A-Za-z0-9_\-.,:+\/@\n]/` leaves alone. -/
def safe (c : Char) : Bool := c.isAlphanum || "_-.,:+/@\n".toList.contains c

/-- Port of `Shellwords.shellescape` in `shellwords.rb`. -/
def shellescape (str : String) : Except Exc String :=
  -- An empty argument will be skipped, so return empty quotes.
  if str = "" then .ok "''"
  -- Shellwords cannot contain NUL characters.
  else if str.toList.contains '\x00' then .error { type := "ArgumentError", message := "NUL character" }
  else
    let str := gsubEach str (fun c => !safe c) (fun c => "\\" ++ c.toString)
    -- A LF cannot be escaped with a backslash because a backslash + LF
    -- combo is regarded as a line continuation and simply ignored.
    .ok (gsubEach str (· == '\n') (fun _ => "'\n'"))

end Port
