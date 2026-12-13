/-
The proof audit. `lean-anything gate` generates a file that imports the port and runs `Audit.run`
on it, then reads the one line of JSON it prints. The port cannot change this file or the
configuration: both are written fresh before every run.

For each function the worker calls, the audit reports:
- the axioms it depends on (`sorryAx` means a stub or a `sorry` is left);
- what the compiled code can reach that the proof does not see: `@[implemented_by]`, `@[extern]`,
  `unsafe` and `partial` definitions;
- input and output (`IO`, `unsafeBaseIO`, ...), which would let the port read the recording.

For each property and each frozen reference function, it looks for a theorem whose statement is
exactly the expected one, about the very function the worker calls, and lists its axioms.

Finally it replays every declaration of the port's modules through Lean's kernel, as
lean4checker does, so a declaration added without the kernel's check is caught.
-/
import Lean
import LeanAnything.Wire

open Lean Meta

namespace LeanAnything.Audit

structure Config where
  /-- The functions the worker calls: the port's and the frozen reference's. -/
  functions : List Name
  /-- (property, function): a theorem must state `∀ xs, prop xs (f xs)`. -/
  props : List (Name × Name) := []
  /-- (port function, reference function): a theorem must state `∀ xs, f xs = g xs`. -/
  equivs : List (Name × Name) := []
  /-- The root names of the port's own modules. -/
  portRoots : List Name := [`Port, `Props, `Proofs, `Reference]

/-- The axioms a proof may use: Lean's standard three. -/
def standardAxioms : List Name := [``propext, ``Classical.choice, ``Quot.sound]

def coreRoots : List Name := [`Init, `Std, `Lean, `Lake]

def moduleOf? (env : Environment) (c : Name) : Option Name := do
  let idx ← env.getModuleIdxFor? c
  env.header.moduleNames[idx.toNat]?

def isCore (env : Environment) (c : Name) : Bool :=
  match moduleOf? env c with
  | some m => coreRoots.any (·.isPrefixOf m)
  | none => false

def isPortModule (cfg : Config) (m : Name) : Bool :=
  cfg.portRoots.any (·.isPrefixOf m)

/-- The machine's word size is not input: every `USize`, the usual index of a fast array loop,
mentions it, and it cannot read a file, the clock or the recording. -/
def platformWordSize : List Name := [`System.Platform.numBits, `System.Platform.getNumBits]

/-- Core constants that do input or output, or step outside the logic. -/
def isIO (c : Name) : Bool :=
  !platformWordSize.contains c &&
  ([`IO, `EIO, `BaseIO, `System].any (·.isPrefixOf c) ||
   (match c with
    | .str _ s => s.startsWith "unsafe" || s == "ptrAddrUnsafe"
    | _ => false))

structure Reach where
  visited : NameSet := {}
  io : Array Name := #[]
  unsafeDefs : Array Name := #[]
  implementedBy : Array (Name × Name) := #[]
  externs : Array Name := #[]
  partials : Array Name := #[]

/-- Everything outside Lean's own library that the code of `c` can reach, logically or through
an implementation swap. -/
partial def reach (env : Environment) (c : Name) (st : Reach) : Reach := Id.run do
  if st.visited.contains c then return st
  let mut st := { st with visited := st.visited.insert c }
  if isCore env c then
    if isIO c then st := { st with io := st.io.push c }
    return st
  let some ci := env.find? c | return st
  -- The compiled code of a recursive definition is `c._unsafe_rec`, made by Lean from the same
  -- source: it is not unsafe code the port wrote, but it is the code that runs.
  let generated := (Compiler.isUnsafeRecName? c).isSome
  if ci.isUnsafe && !generated then st := { st with unsafeDefs := st.unsafeDefs.push c }
  if isExtern env c then st := { st with externs := st.externs.push c }
  let mut next : Array Name := ci.type.getUsedConstants
  if let some v := ci.value? (allowOpaque := true) then next := next ++ v.getUsedConstants
  let unsafeRec := Compiler.mkUnsafeRecName c
  if env.contains unsafeRec then
    -- A `partial def` is an opaque constant: the proof sees nothing of the code that runs.
    if let .opaqueInfo _ := ci then st := { st with partials := st.partials.push c }
    next := next.push unsafeRec
  if let some impl := Compiler.implementedByAttr.getParam? env c then
    st := { st with implementedBy := st.implementedBy.push (c, impl) }
    next := next.push impl
  for n in next do
    st := reach env n st
  return st

def names (xs : Array Name) : Json := Json.arr (xs.map (Json.str ·.toString))

def reachJson (r : Reach) : List (String × Json) :=
  [("io", names r.io), ("unsafe", names r.unsafeDefs), ("extern", names r.externs),
   ("partial", names r.partials),
   ("implemented_by", Json.arr (r.implementedBy.map fun (a, b) => Json.arr #[a.toString, b.toString]))]

/-- `∀ xs, prop xs (f xs)` -/
def expectedProp (prop f : Name) : MetaM Expr := do
  let fc ← mkConstWithLevelParams f
  let pc ← mkConstWithLevelParams prop
  forallTelescopeReducing (← inferType fc) fun xs _ => do
    let e := mkAppN pc (xs.push (mkAppN fc xs))
    Meta.check e
    unless ← isProp e do
      throwError "{prop} applied to the arguments and the result of {f} is not a proposition"
    mkForallFVars xs e

/-- `∀ xs, f xs = g xs` -/
def expectedEquiv (f g : Name) : MetaM Expr := do
  let fc ← mkConstWithLevelParams f
  let gc ← mkConstWithLevelParams g
  forallTelescopeReducing (← inferType fc) fun xs _ => do
    mkForallFVars xs (← mkEq (mkAppN fc xs) (mkAppN gc xs))

/-- The port's own theorems. -/
def portTheorems (cfg : Config) : MetaM (Array (Name × Expr)) := do
  let env ← getEnv
  let mut out := #[]
  for m in env.header.moduleNames, d in env.header.moduleData do
    if isPortModule cfg m then
      for n in d.constNames, ci in d.constants do
        if let .thmInfo t := ci then
          out := out.push (n, t.type)
  return out

/-- A theorem stating exactly `goal`, with its axioms. -/
def findTheorem (thms : Array (Name × Expr)) (goal : Expr) : MetaM (Option (Name × Array Name)) := do
  for (n, ty) in thms do
    if ← withReducible (withNewMCtxDepth (isDefEq ty goal)) then
      return some (n, ← collectAxioms n)
  return none

def obligation (thms : Array (Name × Expr)) (kind : String) (a b : Name)
    (mk : Name → Name → MetaM Expr) : MetaM Json := do
  let base := [("kind", Json.str kind), ("a", Json.str a.toString), ("b", Json.str b.toString)]
  try
    let goal ← mk a b
    let stmt := toString (← ppExpr goal)
    match ← findTheorem thms goal with
    | some (n, axs) =>
      return Json.mkObj (base ++ [("statement", Json.str stmt), ("theorem", Json.str n.toString),
                                  ("axioms", names axs)])
    | none =>
      return Json.mkObj (base ++ [("statement", Json.str stmt), ("theorem", Json.null)])
  catch e =>
    return Json.mkObj (base ++ [("error", Json.str (← e.toMessageData.toString))])

/-- Replay the port's declarations through the kernel, from the modules they import. -/
def replayPort (cfg : Config) : MetaM (Option String) := do
  let env ← getEnv
  let mut imports : Array Import := #[]
  let mut consts : Std.HashMap Name ConstantInfo := {}
  for m in env.header.moduleNames, d in env.header.moduleData do
    if isPortModule cfg m then
      for imp in d.imports do
        unless isPortModule cfg imp.module || imports.any (·.module == imp.module) do
          imports := imports.push imp
      for n in d.constNames, ci in d.constants do
        consts := consts.insert n ci
  try
    let base ← importModules imports {} (loadExts := false)
    discard <| Lean.Kernel.Environment.replay consts base.toKernelEnv
    return none
  catch e =>
    return some (← e.toMessageData.toString)

def run (cfg : Config) : MetaM Unit := do
  let env ← getEnv
  let mut fns := #[]
  for f in cfg.functions do
    if env.contains f then
      let axs ← collectAxioms f
      let r := reach env f {}
      fns := fns.push (Json.mkObj ([("name", Json.str f.toString), ("axioms", names axs)] ++ reachJson r))
    else
      fns := fns.push (Json.mkObj [("name", Json.str f.toString), ("missing", Json.bool true)])
  let thms ← portTheorems cfg
  let mut obligations := #[]
  for (p, f) in cfg.props do
    obligations := obligations.push (← obligation thms "prop" p f expectedProp)
  for (f, g) in cfg.equivs do
    obligations := obligations.push (← obligation thms "equiv" f g expectedEquiv)
  let replay ← replayPort cfg
  let result := Json.mkObj [
    ("functions", Json.arr fns),
    ("obligations", Json.arr obligations),
    ("theorems", toJson thms.size),
    ("standard_axioms", names standardAxioms.toArray),
    ("replay", match replay with | none => Json.str "ok" | some e => Json.str e)]
  IO.println ("LEAN_ANYTHING_AUDIT " ++ result.compress)

end LeanAnything.Audit
