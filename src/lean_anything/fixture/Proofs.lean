import Props
open LeanAnything

namespace Proofs

theorem clamp_inRange (x lo hi : Int) : Props.inRange x lo hi (Port.clamp x lo hi) := by
  unfold Port.clamp
  by_cases h : lo > hi
  · simp only [h, ite_true]
    show hi < lo
    omega
  · simp only [h, ite_false]
    show lo ≤ max lo (min x hi) ∧ max lo (min x hi) ≤ hi
    omega

end Proofs
