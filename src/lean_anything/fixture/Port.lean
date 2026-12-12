import LeanAnything
open LeanAnything

namespace Port

def clamp (x lo hi : Int) : Except PyExc Int :=
  if lo > hi then throw { type := "ValueError", message := "lo must not be greater than hi" }
  else pure (max lo (min x hi))

def describe (n : Int) : String :=
  if n < 0 then "negative" else if n = 0 then "zero" else "positive"

end Port
