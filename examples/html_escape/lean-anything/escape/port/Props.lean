import Port
open LeanAnything

/-!
What `escape` must do, whatever the input.
-/

namespace Props

/-- The escaped text never contains `<` or `>`, so it cannot open or close a tag. -/
def noAngleBrackets (s : String) (quote : Bool) (out : String) : Prop :=
  '<' ∉ out.toList ∧ '>' ∉ out.toList

/-- With `quote`, the escaped text contains no quotation mark, so it cannot end an attribute. -/
def noQuotesWhenQuoting (s : String) (quote : Bool) (out : String) : Prop :=
  quote = true → '"' ∉ out.toList ∧ '\'' ∉ out.toList

/-- Escaping never drops a character: the result is at least as long as the input. -/
def neverShorter (s : String) (quote : Bool) (out : String) : Prop :=
  s.length ≤ out.length

end Props
