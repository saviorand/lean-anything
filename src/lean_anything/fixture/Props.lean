import Port
open LeanAnything

namespace Props

/-- When the range is not empty, the result lies in it; otherwise clamp raises. -/
def inRange (x lo hi : Int) (out : Except PyExc Int) : Prop :=
  match out with
  | .ok y => lo ≤ y ∧ y ≤ hi
  | .error _ => hi < lo

instance (x lo hi : Int) (out : Except PyExc Int) : Decidable (inRange x lo hi out) := by
  unfold inRange; split <;> infer_instance

end Props
