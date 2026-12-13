import LeanAnything
open LeanAnything

/-!
The port. Write each function so it does what the original does: same results, same exception
classes (return `Except Exc α` and `throw { type := "error", message := "..." }`).

Rules the gate checks:
- keep the names and argument types of the functions below: the worker calls them;
- no `sorry`, no input or output, and no `@[implemented_by]`, `@[extern]`, `unsafe` or
  `partial` in a function that has a theorem;
- never spell an answer from the recording: the gate tries inputs the recording does not have.
-/

namespace Port

/-- `mod` is the largest prime that is less than 65536. -/
def mod : UInt32 := 65521

/-- `nmax` is the largest n such that 255 * n * (n+1) / 2 + (n+1) * (mod-1) <= 2^32-1. -/
def nmax : Nat := 5552

/-- A piece of at most `nmax` bytes is far smaller than the largest `USize`, which holds at least
32 bits, so the piece can be indexed with a machine-size integer, as Go does. -/
theorem size_extract_lt (p : ByteArray) (k : Nat) : (p.extract k (k + nmax)).size < USize.size := by
  have := USize.le_size
  have : (2 : Nat) ^ 32 = 4294967296 := by decide
  simp only [ByteArray.size_extract, nmax]
  omega

/-- The two inner loops of `update`, on the bytes of one piece `q`: add each byte to `s1`, then
`s1` to `s2`. Go unrolls the first loop four bytes at a time; the additions happen in the same
order. -/
def sums (q : ByteArray) (h : q.size < USize.size) (i : USize) (s1 s2 : UInt32) : UInt32 × UInt32 :=
  if hi : i < q.usize then
    let s1 := s1 + (q.uget i (by
      have := USize.lt_iff_toNat_lt.mp hi
      rwa [ByteArray.usize, Nat.toUSize, USize.toNat_ofNat_of_lt' h] at this)).toUInt32
    sums q h (i + 1) s1 (s2 + s1)
  else (s1, s2)
termination_by q.size - i.toNat
decreasing_by
  have := USize.lt_iff_toNat_lt.mp hi
  rw [ByteArray.usize, Nat.toUSize, USize.toNat_ofNat_of_lt' h] at this
  rw [USize.toNat_add, USize.toNat_one, ← USize.size_eq_two_pow, Nat.mod_eq_of_lt (by omega)]
  omega

/-- Port of `update` in `adler32.go`: the bytes in pieces of at most `nmax`, after each piece
both sums reduced modulo `mod`, then `s2<<16 | s1`. -/
def update (d : UInt32) (p : ByteArray) : UInt32 :=
  go p 0 (d &&& 0xffff) (d >>> 16)
where
  go (p : ByteArray) (k : Nat) (s1 s2 : UInt32) : UInt32 :=
    if k < p.size then
      let r := sums (p.extract k (k + nmax)) (size_extract_lt p k) 0 s1 s2
      go p (k + nmax) (r.1 % mod) (r.2 % mod)
    else (s2 <<< 16) ||| s1
  termination_by p.size - k
  decreasing_by simp [nmax]; omega

/-- Port of `Checksum` in `adler32.go`. -/
def Checksum (data : ByteArray) : UInt32 :=
  update 1 data

end Port
