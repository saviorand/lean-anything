/-
The worker: a long-running process that runs the port's functions and checks properties, one
JSON request per line on standard input, one answer per line on standard output.

  {"op": "call", "fn": "escape", "args": [...]}
    -> {"ok": v} | {"raise": {"type": t, "message": m}} | {"rejected": why}
  {"op": "prop", "prop": "Props.noMarkup", "args": [...], "outcome": {"ok": v}}
    -> {"holds": true} | {"holds": false} | {"rejected": why}
  {"op": "list"} -> {"fns": [...], "props": [...]}

`rejected` means a value did not fit the Lean type: nothing was compared. lean-anything generates
the worker's `main` from the unit, so the port cannot change how it is called.
-/
import LeanAnything.Wire

namespace LeanAnything

open Lean (Json)

/-- A function of the port, called with positional arguments. -/
structure Fn where
  name : String
  call : List Value → Except String Outcome

/-- A property, checked on arguments and an outcome. -/
structure PropCheck where
  name : String
  check : List Value → Outcome → Except String Bool

def answer (pairs : List (String × Json)) : String := (Json.mkObj pairs).compress

def handle (fns : List Fn) (props : List PropCheck) (line : String) : String :=
  match go with
  | .ok s => s
  | .error e => answer [("protocol_error", Json.str e)]
where
  go : Except String String := do
    let j ← Json.parse line
    let op ← (← j.getObjVal? "op").getStr?
    match op with
    | "call" =>
      let name ← (← j.getObjVal? "fn").getStr?
      let args ← (← (← j.getObjVal? "args").getArr?).toList.mapM Value.ofJson
      let some f := fns.find? (·.name == name) | throw s!"no function {name}"
      match f.call args with
      | .ok outcome => pure outcome.toJson.compress
      | .error why => pure (answer [("rejected", Json.str why)])
    | "prop" =>
      let name ← (← j.getObjVal? "prop").getStr?
      let args ← (← (← j.getObjVal? "args").getArr?).toList.mapM Value.ofJson
      let outcome ← Outcome.ofJson (← j.getObjVal? "outcome")
      let some p := props.find? (·.name == name) | throw s!"no property {name}"
      match p.check args outcome with
      | .ok b => pure (answer [("holds", Json.bool b)])
      | .error why => pure (answer [("rejected", Json.str why)])
    | "list" =>
      pure (answer [("fns", Json.arr (fns.map (Json.str ·.name)).toArray),
                    ("props", Json.arr (props.map (Json.str ·.name)).toArray)])
    | other => throw s!"unknown op {other}"

/-- Answer requests until standard input closes. -/
partial def serve (fns : List Fn) (props : List PropCheck) : IO Unit := do
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  let rec loop : IO Unit := do
    let line ← stdin.getLine
    if line.isEmpty then return
    let line := line.trimAsciiEnd.toString
    if line.isEmpty then loop else
    stdout.putStrLn (handle fns props line)
    stdout.flush
    loop
  loop

/-- The arguments, if there are exactly `n`. -/
def takeArgs (n : Nat) (args : List Value) : Except String (List Value) :=
  if args.length == n then pure args
  else throw s!"expected {n} arguments, got {args.length}"

end LeanAnything
