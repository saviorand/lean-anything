-- Written by `lean-anything freeze`: the port as it was when frozen. The gate fails if it changes.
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

namespace Reference

/-- `mod` is the largest prime that is less than 65536. -/
def mod : UInt32 := 65521

/-- `nmax` is the largest n such that 255 * n * (n+1) / 2 + (n+1) * (mod-1) <= 2^32-1. -/
def nmax : Nat := 5552

/-- The two inner loops of `update`: add each byte to `s1`, then `s1` to `s2`. Go unrolls the
first loop four bytes at a time; the additions happen in the same order. -/
def sums (s1 s2 : UInt32) (p : List UInt8) : UInt32 × UInt32 :=
  p.foldl (fun acc x => (acc.1 + x.toUInt32, acc.2 + (acc.1 + x.toUInt32))) (s1, s2)

/-- Port of `update` in `adler32.go`: the bytes in pieces of at most `nmax`, after each piece
both sums reduced modulo `mod`, then `s2<<16 | s1`. -/
def update (d : UInt32) (p : List UInt8) : UInt32 :=
  go (d &&& 0xffff) (d >>> 16) p
where
  go (s1 s2 : UInt32) (p : List UInt8) : UInt32 :=
    if h : p = [] then (s2 <<< 16) ||| s1
    else
      let r := sums s1 s2 (p.take nmax)
      go (r.1 % mod) (r.2 % mod) (p.drop nmax)
  termination_by p.length
  decreasing_by
    cases p with
    | nil => contradiction
    | cons _ _ => simp [nmax]; omega

/-- Port of `Checksum` in `adler32.go`. -/
def Checksum (data : ByteArray) : UInt32 :=
  update 1 data.data.toList

end Reference
