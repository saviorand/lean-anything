import Port
open LeanAnything

/-!
Properties: what each function must do, written down before the port is proved.

A property takes a function's arguments and then its result, and is a decidable `Prop`:

    def noAngleBrackets (s : String) (quote : Bool) (out : String) : Prop :=
      '<' ∉ out.toList ∧ '>' ∉ out.toList

`lean-anything props <unit> escape:noAngleBrackets` checks it against every recorded answer of
the original, then freezes this file. The gate then needs a theorem in Proofs.lean stating
exactly `∀ s quote, Props.noAngleBrackets s quote (Port.escape s quote)`.
-/

namespace Props

/-- Each half of the checksum is a sum modulo 65521, so both are below 65521. -/
def halvesBelowMod (data : ByteArray) (out : UInt32) : Prop :=
  out &&& 0xffff < 65521 ∧ out >>> 16 < 65521

/-- The checksum of no data is 1: s1 starts at 1 and s2 at 0. -/
def emptyIsOne (data : ByteArray) (out : UInt32) : Prop :=
  data.size = 0 → out = 1

end Props
