-- Written by `lean-anything freeze`: the port as it was when frozen. The gate fails if it changes.
import LeanAnything
open LeanAnything

/-!
Port of `fib_recursive` from TheAlgorithms/Python, first as a literal translation: the i-th
number by the same doubly recursive definition, for every i from 0 to n.
-/

namespace Reference

/-- The i-th Fibonacci number, by the original's recursion. -/
def fibTerm : Nat → Int
  | 0 => 0
  | 1 => 1
  | i + 2 => fibTerm (i + 1) + fibTerm i

def fib_recursive (n : Int) : Except PyExc (List Int) :=
  if n < 0 then throw { type := "ValueError", message := "n is negative" }
  else pure ((List.range (n.toNat + 1)).map fibTerm)

end Reference
