import LeanAnything
open LeanAnything

/-!
Port of `fib_recursive` from TheAlgorithms/Python. The first port was a literal translation,
frozen as `Reference.fib_recursive`: it computes each number by the original's doubly recursive
definition, which takes exponential time. This version computes each number from the two before
it, in linear time, and Proofs.lean proves it equal to the reference for every n.
-/

namespace Port

/-- The first k Fibonacci numbers, each the sum of the two before it. -/
def fibList (k : Nat) : List Int := go k 0 1 []
where
  go : Nat → Int → Int → List Int → List Int
    | 0, _, _, acc => acc.reverse
    | m + 1, a, b, acc => go m b (a + b) (a :: acc)

def fib_recursive (n : Int) : Except PyExc (List Int) :=
  if n < 0 then throw { type := "ValueError", message := "n is negative" }
  else pure (fibList (n.toNat + 1))

end Port
