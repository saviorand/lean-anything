import Props
open LeanAnything

/-!
Theorems. For each frozen property `Props.p` of a function `f`, a theorem stating exactly
`∀ xs, Props.p xs (Port.f xs)`. After `lean-anything freeze`, also `∀ xs, Port.f xs = Reference.f xs`
for each function. Any name works. Only Lean's standard axioms are allowed: no `sorry` and no
`native_decide`.
-/

namespace Proofs

theorem shellescape_raisesOnNul (str : String) :
    Props.raisesOnNul str (Port.shellescape str) := by
  unfold Props.raisesOnNul Port.shellescape
  by_cases he : str = ""
  · subst he; simp
  · by_cases hn : str.toList.contains '\x00' = true
    · simp only [he, hn, ↓reduceIte]
      simp_all [List.contains_eq_mem]
    · simp only [he, hn, ↓reduceIte, Bool.false_eq_true]
      simp_all [List.contains_eq_mem]

/-- A replacement never makes text shorter when no replacement is empty. -/
theorem length_le_gsubEach (s : String) (pattern : Char → Bool) (r : Char → String)
    (hr : ∀ c, 1 ≤ (r c).length) : s.length ≤ (Port.gsubEach s pattern r).length := by
  unfold Port.gsubEach
  rw [← String.length_toList, ← String.length_toList, String.toList_ofList]
  generalize s.toList = l
  induction l with
  | nil => simp
  | cons c cs ih =>
    simp only [List.flatMap_cons, List.length_append, List.length_cons]
    have : 1 ≤ (if pattern c then (r c).toList else [c]).length := by
      split
      · rw [String.length_toList]; exact hr c
      · simp
    omega

theorem shellescape_neverEmpty (str : String) :
    Props.neverEmpty str (Port.shellescape str) := by
  unfold Props.neverEmpty Port.shellescape
  by_cases he : str = ""
  · subst he; simp
  · by_cases hn : str.toList.contains '\x00' = true
    · simp only [he, hn, ↓reduceIte]
    · simp only [he, hn, ↓reduceIte, Bool.false_eq_true]
      have h0 : str.length ≠ 0 := fun h => he (String.length_eq_zero_iff.mp h)
      have h1 := length_le_gsubEach str (fun c => !Port.safe c) (fun c => "\\" ++ c.toString)
        (fun c => by simp)
      have h2 := length_le_gsubEach (Port.gsubEach str (fun c => !Port.safe c) (fun c => "\\" ++ c.toString))
        (· == '\n') (fun _ => "'\n'") (fun _ => by decide)
      intro h
      rw [h, (by decide : ("" : String).length = 0)] at h2
      omega

end Proofs
