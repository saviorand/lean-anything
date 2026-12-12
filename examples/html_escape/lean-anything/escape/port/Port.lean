import LeanAnything
open LeanAnything

/-!
Port of CPython's `html.escape`. The original replaces `&` first, then `<`, `>`, and with
`quote` the two quotation marks. No replacement inserts a character a later one replaces
(entities hold only `&`, letters, digits, `#` and `;`), so replacing each character on its own
gives the same text in one pass.
-/

namespace Port

/-- What one character of the input becomes. -/
def escapeChar (quote : Bool) (c : Char) : List Char :=
  if c = '&' then ['&', 'a', 'm', 'p', ';']
  else if c = '<' then ['&', 'l', 't', ';']
  else if c = '>' then ['&', 'g', 't', ';']
  else if quote ∧ c = '"' then ['&', 'q', 'u', 'o', 't', ';']
  else if quote ∧ c = '\'' then ['&', '#', 'x', '2', '7', ';']
  else [c]

def escape (s : String) (quote : Bool) : String :=
  String.ofList (s.toList.flatMap (escapeChar quote))

end Port
