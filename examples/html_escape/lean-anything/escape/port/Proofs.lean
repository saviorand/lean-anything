import Props
open LeanAnything

namespace Proofs

theorem toList_escape (s : String) (quote : Bool) :
    (Port.escape s quote).toList = s.toList.flatMap (Port.escapeChar quote) := by
  simp [Port.escape, String.toList_ofList]

theorem lt_not_mem_escapeChar (quote : Bool) (c : Char) : '<' ∉ Port.escapeChar quote c := by
  unfold Port.escapeChar
  repeat' split
  all_goals simp_all [eq_comm]

theorem gt_not_mem_escapeChar (quote : Bool) (c : Char) : '>' ∉ Port.escapeChar quote c := by
  unfold Port.escapeChar
  repeat' split
  all_goals simp_all [eq_comm]

theorem escape_noAngleBrackets (s : String) (quote : Bool) :
    Props.noAngleBrackets s quote (Port.escape s quote) := by
  unfold Props.noAngleBrackets
  rw [toList_escape]
  simp only [List.mem_flatMap, not_exists, not_and]
  exact ⟨fun c _ => lt_not_mem_escapeChar quote c, fun c _ => gt_not_mem_escapeChar quote c⟩

theorem dq_not_mem_escapeChar (c : Char) : '"' ∉ Port.escapeChar true c := by
  unfold Port.escapeChar
  repeat' split
  all_goals simp_all [eq_comm]

theorem sq_not_mem_escapeChar (c : Char) : '\'' ∉ Port.escapeChar true c := by
  unfold Port.escapeChar
  repeat' split
  all_goals simp_all [eq_comm]

theorem escape_noQuotesWhenQuoting (s : String) (quote : Bool) :
    Props.noQuotesWhenQuoting s quote (Port.escape s quote) := by
  unfold Props.noQuotesWhenQuoting
  intro hq
  subst hq
  rw [toList_escape]
  simp only [List.mem_flatMap, not_exists, not_and]
  exact ⟨fun c _ => dq_not_mem_escapeChar c, fun c _ => sq_not_mem_escapeChar c⟩

theorem one_le_length_escapeChar (quote : Bool) (c : Char) : 1 ≤ (Port.escapeChar quote c).length := by
  unfold Port.escapeChar
  repeat' split
  all_goals simp

theorem length_le_flatMap (quote : Bool) (l : List Char) :
    l.length ≤ (l.flatMap (Port.escapeChar quote)).length := by
  induction l with
  | nil => simp
  | cons c cs ih =>
    simp only [List.flatMap_cons, List.length_append, List.length_cons]
    have := one_le_length_escapeChar quote c
    omega

theorem escape_neverShorter (s : String) (quote : Bool) :
    Props.neverShorter s quote (Port.escape s quote) := by
  unfold Props.neverShorter
  rw [← String.length_toList, ← String.length_toList, toList_escape]
  exact length_le_flatMap quote s.toList

end Proofs
