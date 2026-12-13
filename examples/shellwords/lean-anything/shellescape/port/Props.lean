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

/-- It raises ArgumentError exactly when the text has a NUL character, which no shell word can hold. -/
def raisesOnNul (str : String) (out : Except Exc String) : Prop :=
  match out with
  | .ok _ => '\x00' ∉ str.toList
  | .error e => '\x00' ∈ str.toList ∧ e.type = "ArgumentError"

/-- The result is never empty: an empty argument becomes `''`, so the shell still sees an argument. -/
def neverEmpty (str : String) (out : Except Exc String) : Prop :=
  match out with
  | .ok o => o ≠ ""
  | .error _ => True

end Props
