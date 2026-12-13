import Props
open LeanAnything

/-!
Theorems. For each frozen property `Props.p` of a function `f`, a theorem stating exactly
`∀ xs, Props.p xs (Port.f xs)`. After `lean-anything freeze`, also `∀ xs, Port.f xs = Reference.f xs`
for each function. Any name works. Only Lean's standard axioms are allowed: no `sorry` and no
`native_decide`.
-/

namespace Proofs

/-- The second replacement alone removes every `-`: what it leaves for each character is
`\x2d` or that character, and the character is not `-`. -/
theorem escapeStringRegexp_noHyphen (string : String) :
    Props.noHyphen string (Port.escapeStringRegexp string) := by
  unfold Props.noHyphen Port.escapeStringRegexp Port.replaceEach
  simp only [String.toList_ofList, List.mem_flatMap, not_exists, not_and]
  intro c _
  split
  · decide
  · rename_i hne
    simp only [List.mem_singleton]
    intro h'
    exact hne (by simp [← h'])

/-- A replacement changes nothing when its pattern matches no character. -/
theorem replaceEach_of_none (s : String) (pattern : Char → Bool) (r : Char → String)
    (h : ∀ c ∈ s.toList, pattern c = false) : Port.replaceEach s pattern r = s := by
  unfold Port.replaceEach
  suffices hl : ∀ l : List Char, (∀ c ∈ l, pattern c = false) →
      l.flatMap (fun c => if pattern c then (r c).toList else [c]) = l by
    rw [hl s.toList h, String.ofList_toList]
  intro l
  induction l with
  | nil => simp
  | cons c cs ih =>
    intro hl
    simp [hl c (by simp), ih (fun x hx => hl x (by simp [hx]))]

theorem escapeStringRegexp_plainUnchanged (string : String) :
    Props.plainUnchanged string (Port.escapeStringRegexp string) := by
  unfold Props.plainUnchanged Port.escapeStringRegexp
  intro h
  have hsub : "|\\{}()[]^$+*?.-".toList = "|\\{}()[]^$+*?.".toList ++ ['-'] := by decide
  have h1 : ∀ c ∈ string.toList, Port.special c = false := by
    intro c hc
    cases hs : Port.special c
    · rfl
    · exfalso
      simp only [Port.special, List.contains_eq_mem, decide_eq_true_eq] at hs
      exact h c hc (hsub ▸ List.mem_append_left _ hs)
  rw [replaceEach_of_none string _ _ h1, replaceEach_of_none]
  intro c hc
  have := h c hc
  simp only [beq_eq_false_iff_ne, ne_eq]
  intro hc'
  subst hc'
  revert this
  decide

end Proofs
