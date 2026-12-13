import Props
import Reference
open LeanAnything

/-!
Theorems. For each frozen property `Props.p` of a function `f`, a theorem stating exactly
`∀ xs, Props.p xs (Port.f xs)`. After `lean-anything freeze`, also `∀ xs, Port.f xs = Reference.f xs`
for each function. Any name works. Only Lean's standard axioms are allowed: no `sorry` and no
`native_decide`.
-/

namespace Proofs

theorem halves (s1 s2 : UInt32) (h1 : s1 < 65521) (h2 : s2 < 65521) :
    ((s2 <<< 16) ||| s1) &&& 0xffff < 65521 ∧ ((s2 <<< 16) ||| s1) >>> 16 < 65521 := by
  simp only [UInt32.lt_iff_toNat_lt, UInt32.toNat_and, UInt32.toNat_or, UInt32.toNat_shiftLeft,
    UInt32.toNat_shiftRight, UInt32.toNat_ofNat] at h1 h2 ⊢
  have c16 : (16 % 2 ^ 32 % 32 : Nat) = 16 := by decide
  have c1 : (65521 % 2 ^ 32 : Nat) = 65521 := by decide
  have c2 : (65535 % 2 ^ 32 : Nat) = 2 ^ 16 - 1 := by decide
  have c3 : (2 : Nat) ^ 16 = 65536 := by decide
  have c4 : (2 : Nat) ^ 32 = 4294967296 := by decide
  simp only [c16, c1, c2] at h1 h2 ⊢
  have hshift : s2.toNat <<< 16 % 2 ^ 32 = s2.toNat <<< 16 := by
    rw [Nat.shiftLeft_eq, c3, c4]; exact Nat.mod_eq_of_lt (by omega)
  rw [hshift, ← Nat.shiftLeft_add_eq_or_of_lt (by rw [c3]; omega : s1.toNat < 2 ^ 16),
    Nat.and_two_pow_sub_one_eq_mod, Nat.shiftRight_eq_div_pow, Nat.shiftLeft_eq, c3]
  omega

theorem mod_lt (x : UInt32) : x % Reference.mod < 65521 := by
  rw [Reference.mod, UInt32.lt_iff_toNat_lt, UInt32.toNat_mod]
  exact Nat.mod_lt _ (by decide)

/-- If both sums start below 65521, both halves of the result are below 65521: every piece
ends with both sums reduced modulo 65521. -/
theorem go_halves (s1 s2 : UInt32) (p : List UInt8) (h1 : s1 < 65521) (h2 : s2 < 65521) :
    Reference.update.go s1 s2 p &&& 0xffff < 65521 ∧ Reference.update.go s1 s2 p >>> 16 < 65521 := by
  rw [Reference.update.go]
  split
  · exact halves s1 s2 h1 h2
  · next h => exact go_halves _ _ _ (mod_lt _) (mod_lt _)
termination_by p.length
decreasing_by
  cases p with
  | nil => contradiction
  | cons _ _ => simp [Reference.nmax]; omega

/-- `sums` from index `i` of a piece is the reference's `sums` on the rest of the piece as a list. -/
theorem sums_eq (q : ByteArray) (h : q.size < USize.size) (i : USize) (s1 s2 : UInt32) :
    Port.sums q h i s1 s2 = Reference.sums s1 s2 (q.data.toList.drop i.toNat) := by
  rw [Port.sums]
  have hu : q.usize.toNat = q.size := by
    rw [ByteArray.usize, Nat.toUSize, USize.toNat_ofNat_of_lt' h]
  by_cases hi : i < q.usize
  · have hn : i.toNat < q.size := by have := USize.lt_iff_toNat_lt.mp hi; omega
    have hl : i.toNat < q.data.toList.length := by simpa [ByteArray.size_data] using hn
    have h1 : (i + 1).toNat = i.toNat + 1 := by
      rw [USize.toNat_add, USize.toNat_one, ← USize.size_eq_two_pow, Nat.mod_eq_of_lt (by omega)]
    rw [dite_eq_left hi, sums_eq, h1, List.drop_eq_getElem_cons hl]
    simp [Reference.sums, ByteArray.uget]
  · have hl : q.data.toList.length ≤ i.toNat := by
      have := mt USize.lt_iff_toNat_lt.mpr hi
      simp [ByteArray.size_data] at *; omega
    rw [dite_eq_right hi, List.drop_eq_nil_iff.mpr hl]
    simp [Reference.sums]
termination_by q.size - i.toNat
decreasing_by
  have := USize.lt_iff_toNat_lt.mp hi
  rw [USize.toNat_add, USize.toNat_one, ← USize.size_eq_two_pow, Nat.mod_eq_of_lt (by omega)]
  omega

/-- Each piece of the array loop is the reference's piece of the list. -/
theorem go_eq (data : ByteArray) (k : Nat) (s1 s2 : UInt32) :
    Port.update.go data k s1 s2 = Reference.update.go s1 s2 (data.data.toList.drop k) := by
  rw [Port.update.go, Reference.update.go]
  by_cases hk : k < data.size
  · have hne : data.data.toList.drop k ≠ [] := by
      rw [Ne, List.drop_eq_nil_iff]; simpa [ByteArray.size_data] using hk
    have hq : (data.extract k (k + Port.nmax)).data.toList = (data.data.toList.drop k).take Reference.nmax := by
      simp [Port.nmax, Reference.nmax]
    rw [ite_eq_left hk, dite_eq_right hne, sums_eq, USize.toNat_zero, List.drop_zero, hq, go_eq,
      List.drop_drop]
    rfl
  · have he : data.data.toList.drop k = [] := by
      rw [List.drop_eq_nil_iff]; simpa [ByteArray.size_data] using hk
    rw [ite_eq_right hk, dite_eq_left he]
termination_by data.size - k
decreasing_by simp [Port.nmax]; omega

/-- The array version equals the frozen list version for every input. -/
theorem Checksum_eq_reference (data : ByteArray) :
    Port.Checksum data = Reference.Checksum data := by
  unfold Port.Checksum Reference.Checksum Port.update Reference.update
  rw [go_eq, List.drop_zero]

theorem Checksum_halvesBelowMod (data : ByteArray) :
    Props.halvesBelowMod data (Port.Checksum data) := by
  rw [Checksum_eq_reference]
  exact go_halves _ _ _ (by decide) (by decide)

theorem Checksum_emptyIsOne (data : ByteArray) :
    Props.emptyIsOne data (Port.Checksum data) := by
  intro h
  rw [Checksum_eq_reference]
  have : data.data.toList = [] := by
    rw [← List.length_eq_zero_iff, Array.length_toList]
    exact h
  unfold Reference.Checksum Reference.update
  rw [this, Reference.update.go]
  decide

end Proofs
