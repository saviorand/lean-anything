import Port
open LeanAnything

/-!
What `fib_recursive` must do, for every integer n.
-/

namespace Props

/-- For n ≥ 0 the result holds n + 1 numbers; for n < 0 it raises ValueError. -/
def lengthOrError (n : Int) (out : Except PyExc (List Int)) : Prop :=
  match out with
  | .ok xs => 0 ≤ n ∧ xs.length = n.toNat + 1
  | .error e => n < 0 ∧ e.type = "ValueError"

/-- No number in the result is negative. -/
def nonNegative (n : Int) (out : Except PyExc (List Int)) : Prop :=
  match out with
  | .ok xs => ∀ x ∈ xs, 0 ≤ x
  | .error _ => True

end Props
