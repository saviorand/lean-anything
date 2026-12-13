import Props
open LeanAnything

namespace Proofs

open Port (replaceChar)

/-- After `replaceChar s old new`, a character `x` is gone if it was `old` or was not there, and
`new` does not contain it. -/
theorem not_mem_replaceChar {x old : Char} {s new : String}
    (hs : x ∉ s.toList ∨ x = old) (hn : x ∉ new.toList) : x ∉ (replaceChar s old new).toList := by
  simp only [replaceChar, String.toList_ofList, List.mem_flatMap, not_exists, not_and]
  intro c hc
  split
  · exact hn
  · rename_i hne
    simp only [List.mem_singleton]
    rintro rfl
    rcases hs with hs | rfl
    · exact hs hc
    · exact hne rfl

/-- `replaceChar` never makes text shorter when the replacement is not empty. -/
theorem le_length_replaceChar (s : String) (old : Char) (new : String) (hn : 1 ≤ new.length) :
    s.length ≤ (replaceChar s old new).length := by
  rw [← String.length_toList, ← String.length_toList, replaceChar, String.toList_ofList]
  rw [← String.length_toList] at hn
  induction s.toList with
  | nil => simp
  | cons c cs ih =>
    simp only [List.flatMap_cons, List.length_append, List.length_cons]
    split <;> (try simp only [List.length_singleton]) <;> omega

/-- The three replacements made whatever `quote` is. -/
abbrev first3 (s : String) : String :=
  replaceChar (replaceChar (replaceChar s '&' "&amp;") '<' "&lt;") '>' "&gt;"

theorem escape_false (s : String) : Port.escape s false = first3 s := rfl

theorem escape_true (s : String) :
    Port.escape s true = replaceChar (replaceChar (first3 s) '"' "&quot;") '\'' "&#x27;" := rfl

theorem lt_first3 (s : String) : '<' ∉ (first3 s).toList :=
  not_mem_replaceChar (.inl (not_mem_replaceChar (.inr rfl) (by decide))) (by decide)

theorem gt_first3 (s : String) : '>' ∉ (first3 s).toList :=
  not_mem_replaceChar (.inr rfl) (by decide)

theorem escape_noAngleBrackets (s : String) (quote : Bool) :
    Props.noAngleBrackets s quote (Port.escape s quote) := by
  cases quote
  · exact ⟨by rw [escape_false]; exact lt_first3 s, by rw [escape_false]; exact gt_first3 s⟩
  · rw [Props.noAngleBrackets, escape_true]
    exact ⟨not_mem_replaceChar (.inl (not_mem_replaceChar (.inl (lt_first3 s)) (by decide))) (by decide),
      not_mem_replaceChar (.inl (not_mem_replaceChar (.inl (gt_first3 s)) (by decide))) (by decide)⟩

/-- The last two replacements remove the quotation marks, and the entities hold none. -/
theorem escape_noQuotesWhenQuoting (s : String) (quote : Bool) :
    Props.noQuotesWhenQuoting s quote (Port.escape s quote) := by
  intro hq
  subst hq
  rw [escape_true]
  exact ⟨not_mem_replaceChar (.inl (not_mem_replaceChar (.inr rfl) (by decide))) (by decide),
    not_mem_replaceChar (.inr rfl) (by decide)⟩

theorem escape_neverShorter (s : String) (quote : Bool) :
    Props.neverShorter s quote (Port.escape s quote) := by
  have h3 : s.length ≤ (first3 s).length :=
    Nat.le_trans (le_length_replaceChar s _ _ (by decide))
      (Nat.le_trans (le_length_replaceChar _ _ _ (by decide)) (le_length_replaceChar _ _ _ (by decide)))
  cases quote
  · rw [Props.neverShorter, escape_false]; exact h3
  · rw [Props.neverShorter, escape_true]
    exact Nat.le_trans h3 (Nat.le_trans (le_length_replaceChar _ _ _ (by decide))
      (le_length_replaceChar _ _ _ (by decide)))

end Proofs
