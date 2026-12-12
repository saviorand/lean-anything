import Props
import Reference
open LeanAnything

/-!
The rewrite is proved equal to the frozen reference, and the properties are proved about the
reference, whose definition is the original's. The equality carries them over to the code that
runs.
-/

namespace Proofs

theorem fibTerm_nonneg : ∀ i, 0 ≤ Reference.fibTerm i
  | 0 => by simp [Reference.fibTerm]
  | 1 => by simp [Reference.fibTerm]
  | i + 2 => by
    have h1 := fibTerm_nonneg (i + 1)
    have h2 := fibTerm_nonneg i
    simp only [Reference.fibTerm]
    omega

/-- After m steps from the i-th pair, `go` has added the next m numbers. -/
theorem go_eq (m i : Nat) (acc : List Int) :
    Port.fibList.go m (Reference.fibTerm i) (Reference.fibTerm (i + 1)) acc
      = acc.reverse ++ (List.range' i m).map Reference.fibTerm := by
  induction m generalizing i acc with
  | zero => simp [Port.fibList.go]
  | succ m ih =>
    have h : Reference.fibTerm i + Reference.fibTerm (i + 1) = Reference.fibTerm (i + 1 + 1) := by
      simp only [Reference.fibTerm]
      omega
    simp only [Port.fibList.go, h]
    rw [ih (i + 1) (Reference.fibTerm i :: acc)]
    simp [List.range'_succ]

theorem fibList_eq (k : Nat) : Port.fibList k = (List.range k).map Reference.fibTerm := by
  unfold Port.fibList
  have h := go_eq k 0 []
  have h0 : Reference.fibTerm 0 = 0 := by simp [Reference.fibTerm]
  have h1 : Reference.fibTerm (0 + 1) = 1 := by simp [Reference.fibTerm]
  rw [h0, h1] at h
  rw [h, List.range_eq_range']
  simp

theorem fib_recursive_eq_reference (n : Int) :
    Port.fib_recursive n = Reference.fib_recursive n := by
  unfold Port.fib_recursive Reference.fib_recursive
  rw [fibList_eq]

theorem reference_lengthOrError (n : Int) : Props.lengthOrError n (Reference.fib_recursive n) := by
  unfold Reference.fib_recursive
  by_cases h : n < 0
  · simp only [h, ite_true]
    show n < 0 ∧ "ValueError" = "ValueError"
    exact ⟨h, rfl⟩
  · simp only [h, ite_false]
    show 0 ≤ n ∧ ((List.range (n.toNat + 1)).map Reference.fibTerm).length = n.toNat + 1
    exact ⟨by omega, by simp⟩

theorem reference_nonNegative (n : Int) : Props.nonNegative n (Reference.fib_recursive n) := by
  unfold Reference.fib_recursive
  by_cases h : n < 0
  · simp only [h, ite_true]
    show True
    trivial
  · simp only [h, ite_false]
    show ∀ x ∈ (List.range (n.toNat + 1)).map Reference.fibTerm, 0 ≤ x
    intro x hx
    simp only [List.mem_map] at hx
    obtain ⟨i, _, rfl⟩ := hx
    exact fibTerm_nonneg i

theorem fib_recursive_lengthOrError (n : Int) : Props.lengthOrError n (Port.fib_recursive n) := by
  rw [fib_recursive_eq_reference]
  exact reference_lengthOrError n

theorem fib_recursive_nonNegative (n : Int) : Props.nonNegative n (Port.fib_recursive n) := by
  rw [fib_recursive_eq_reference]
  exact reference_nonNegative n

end Proofs
