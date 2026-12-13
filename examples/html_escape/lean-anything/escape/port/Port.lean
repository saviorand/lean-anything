import LeanAnything
open LeanAnything

/-!
Port of CPython's `html.escape`, line for line: the original's five replacements, in its order.
-/

namespace Port

/-- Python's `str.replace` with a one-character pattern: each `old` in `s` becomes `new`. -/
def replaceChar (s : String) (old : Char) (new : String) : String :=
  String.ofList (s.toList.flatMap fun c => if c = old then new.toList else [c])

def escape (s : String) (quote : Bool) : String :=
  let s := replaceChar s '&' "&amp;" -- Must be done first!
  let s := replaceChar s '<' "&lt;"
  let s := replaceChar s '>' "&gt;"
  if quote then
    let s := replaceChar s '"' "&quot;"
    replaceChar s '\'' "&#x27;"
  else s

end Port
