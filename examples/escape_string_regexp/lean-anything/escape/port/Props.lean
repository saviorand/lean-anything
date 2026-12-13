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

/-- No `-` is left in the result: it becomes `\x2d`, so the result can go inside a character
class of a pattern with the `u` or `v` flag, where `\-` is an error. -/
def noHyphen (string : String) (out : String) : Prop :=
  '-' ∉ out.toList

/-- Text without any character a pattern treats specially comes back unchanged. -/
def plainUnchanged (string : String) (out : String) : Prop :=
  (∀ c ∈ string.toList, c ∉ "|\\{}()[]^$+*?.-".toList) → out = string

end Props
