/-
Values as they travel between the original program and the port: one JSON object per line.

  {"int": "-12"}  {"bool": true}  {"str": "hé"}  {"float": "3ff8000000000000"}
  {"bytes": "00ff"}  {"none": null}  {"list": [...]}  {"tuple": [...]}  {"dict": [[k, v], ...]}

Integers travel as decimal strings, so Python's unbounded `int` arrives intact. Floats travel as
the 16 hex digits of their IEEE 754 bits, so nothing is rounded on the way. There is one NaN.
-/
import Lean.Data.Json

namespace LeanAnything

open Lean (Json)

/-- A value as it travels between the original program and the port. -/
inductive Value where
  | int (i : Int)
  | bool (b : Bool)
  | str (s : String)
  | float (bits : UInt64)
  | bytes (b : ByteArray)
  | none
  | list (xs : Array Value)
  | tuple (xs : Array Value)
  | dict (kvs : Array (Value × Value))
  deriving Inhabited

/-- A Python dict, in insertion order. -/
structure PyDict (κ ν : Type) where
  items : List (κ × ν)
  deriving Repr, BEq, Inhabited

/-- A Python exception: its class (`ValueError`, or `module.Name` for a class of the original's
own) and its message. A port that can raise returns `Except PyExc α`. -/
structure PyExc where
  type : String
  message : String := ""
  deriving Repr, BEq, Inhabited

/-- The same for an original in another language: the class of a JavaScript or Ruby exception
(`RangeError`, `ArgumentError`), or a Go error's kind (`error`, `panic`, or the error's own type),
and its message. -/
abbrev Exc := PyExc

/-- What a call did: returned a value or raised. -/
inductive Outcome where
  | ok (v : Value)
  | raise (type message : String)
  deriving Inhabited

/-! ## Hex -/

def hexDigit (n : Nat) : Char :=
  if n < 10 then Char.ofNat (48 + n) else Char.ofNat (87 + n)

def hexValue (c : Char) : Option Nat :=
  if '0' ≤ c ∧ c ≤ '9' then some (c.toNat - 48)
  else if 'a' ≤ c ∧ c ≤ 'f' then some (c.toNat - 87)
  else none

def UInt64.toHex16 (x : UInt64) : String := Id.run do
  let mut s := ""
  for i in [0:16] do
    let shift := (15 - i) * 4
    s := s.push (hexDigit ((x.toNat >>> shift) % 16))
  return s

def parseHex (s : String) : Option Nat :=
  s.toList.foldlM (fun acc c => (acc * 16 + ·) <$> hexValue c) 0

def ByteArray.toHex (b : ByteArray) : String :=
  b.foldl (fun s x => (s.push (hexDigit (x.toNat / 16))).push (hexDigit (x.toNat % 16))) ""

def parseHexBytes (s : String) : Option ByteArray := do
  let cs := s.toList
  if cs.length % 2 != 0 then failure
  let rec go : List Char → ByteArray → Option ByteArray
    | a :: b :: rest, acc => do
      let hi ← hexValue a
      let lo ← hexValue b
      go rest (acc.push (UInt8.ofNat (hi * 16 + lo)))
    | _, acc => some acc
  go cs ByteArray.empty

/-- The bits of the one NaN that travels. -/
def canonicalNaN : UInt64 := 0x7ff8000000000000

/-! ## JSON -/

partial def Value.toJson : Value → Json
  | .int i => Json.mkObj [("int", Json.str (toString i))]
  | .bool b => Json.mkObj [("bool", Json.bool b)]
  | .str s => Json.mkObj [("str", Json.str s)]
  | .float bits => Json.mkObj [("float", Json.str (UInt64.toHex16 bits))]
  | .bytes b => Json.mkObj [("bytes", Json.str (ByteArray.toHex b))]
  | .none => Json.mkObj [("none", Json.null)]
  | .list xs => Json.mkObj [("list", Json.arr (xs.map Value.toJson))]
  | .tuple xs => Json.mkObj [("tuple", Json.arr (xs.map Value.toJson))]
  | .dict kvs => Json.mkObj [("dict", Json.arr (kvs.map fun (k, v) => Json.arr #[k.toJson, v.toJson]))]

/-- The single key and value of a tagged object. -/
def singleField (j : Json) : Except String (String × Json) := do
  let obj ← j.getObj?
  match obj.toList with
  | [(k, v)] => pure (k, v)
  | _ => throw s!"expected an object with exactly one tag, got {j.compress}"

partial def Value.ofJson (j : Json) : Except String Value := do
  let (tag, v) ← singleField j
  match tag with
  | "int" =>
    let s ← v.getStr?
    match s.toInt? with
    | some i => pure (.int i)
    | _ => throw s!"not an integer: {s}"
  | "bool" => .bool <$> v.getBool?
  | "str" => .str <$> v.getStr?
  | "float" =>
    let s ← v.getStr?
    match parseHex s with
    | some n => if s.length == 16 then pure (.float (UInt64.ofNat n)) else throw s!"not 16 hex digits: {s}"
    | _ => throw s!"not 16 hex digits: {s}"
  | "bytes" =>
    let s ← v.getStr?
    match parseHexBytes s with
    | some b => pure (.bytes b)
    | _ => throw s!"not hex bytes: {s}"
  | "none" => pure .none
  | "list" => .list <$> (← v.getArr?).mapM Value.ofJson
  | "tuple" => .tuple <$> (← v.getArr?).mapM Value.ofJson
  | "dict" =>
    let kvs ← v.getArr?
    .dict <$> kvs.mapM fun kv => do
      let pair ← kv.getArr?
      if h : pair.size = 2 then
        pure (← Value.ofJson pair[0], ← Value.ofJson pair[1])
      else throw "a dict item is not a [key, value] pair"
  | other => throw s!"unknown tag {other}"

def Outcome.toJson : Outcome → Json
  | .ok v => Json.mkObj [("ok", v.toJson)]
  | .raise t m => Json.mkObj [("raise", Json.mkObj [("type", Json.str t), ("message", Json.str m)])]

def Outcome.ofJson (j : Json) : Except String Outcome := do
  match j.getObjVal? "ok" with
  | .ok v => .ok <$> Value.ofJson v
  | .error _ =>
    let r ← j.getObjVal? "raise"
    pure (.raise (← (← r.getObjVal? "type").getStr?) (← (← r.getObjVal? "message").getStr?))

/-! ## Lean types and values -/

/-- How a Lean value is sent to the original's side. -/
class ToWire (α : Type) where
  toWire : α → Value

/-- How a Lean value is read from the original's side. An error means the Lean type cannot hold
the value: the input is rejected, not compared. -/
class FromWire (α : Type) where
  fromWire : Value → Except String α

export ToWire (toWire)
export FromWire (fromWire)

def kindOf : Value → String
  | .int _ => "int" | .bool _ => "bool" | .str _ => "str" | .float _ => "float"
  | .bytes _ => "bytes" | .none => "None" | .list _ => "list" | .tuple _ => "tuple"
  | .dict _ => "dict"

def expected (what : String) (v : Value) : Except String α :=
  throw s!"expected {what}, got {kindOf v}"

instance : ToWire Int := ⟨.int⟩
instance : FromWire Int := ⟨fun | .int i => pure i | v => expected "int" v⟩

instance : ToWire Nat := ⟨fun n => .int n⟩
instance : FromWire Nat := ⟨fun
  | .int i => if i ≥ 0 then pure i.toNat else throw s!"negative int {i} for Nat"
  | v => expected "int" v⟩

/-- An integer the wire carries, if it fits in `lo ≤ i ≤ hi`: fixed-width integers refuse the rest. -/
def inRange (what : String) (lo hi : Int) (i : Int) : Except String Int :=
  if lo ≤ i ∧ i ≤ hi then pure i else throw s!"{i} does not fit in {what}"

instance : ToWire Int8 := ⟨fun x => .int x.toInt⟩
instance : FromWire Int8 := ⟨fun
  | .int i => Int8.ofInt <$> inRange "Int8" (-2^7) (2^7 - 1) i | v => expected "int" v⟩
instance : ToWire Int16 := ⟨fun x => .int x.toInt⟩
instance : FromWire Int16 := ⟨fun
  | .int i => Int16.ofInt <$> inRange "Int16" (-2^15) (2^15 - 1) i | v => expected "int" v⟩
instance : ToWire Int32 := ⟨fun x => .int x.toInt⟩
instance : FromWire Int32 := ⟨fun
  | .int i => Int32.ofInt <$> inRange "Int32" (-2^31) (2^31 - 1) i | v => expected "int" v⟩
instance : ToWire Int64 := ⟨fun x => .int x.toInt⟩
instance : FromWire Int64 := ⟨fun
  | .int i => Int64.ofInt <$> inRange "Int64" (-2^63) (2^63 - 1) i | v => expected "int" v⟩

instance : ToWire UInt8 := ⟨fun x => .int x.toNat⟩
instance : FromWire UInt8 := ⟨fun
  | .int i => (UInt8.ofNat ·.toNat) <$> inRange "UInt8" 0 (2^8 - 1) i | v => expected "int" v⟩
instance : ToWire UInt16 := ⟨fun x => .int x.toNat⟩
instance : FromWire UInt16 := ⟨fun
  | .int i => (UInt16.ofNat ·.toNat) <$> inRange "UInt16" 0 (2^16 - 1) i | v => expected "int" v⟩
instance : ToWire UInt32 := ⟨fun x => .int x.toNat⟩
instance : FromWire UInt32 := ⟨fun
  | .int i => (UInt32.ofNat ·.toNat) <$> inRange "UInt32" 0 (2^32 - 1) i | v => expected "int" v⟩
instance : ToWire UInt64 := ⟨fun x => .int x.toNat⟩
instance : FromWire UInt64 := ⟨fun
  | .int i => (UInt64.ofNat ·.toNat) <$> inRange "UInt64" 0 (2^64 - 1) i | v => expected "int" v⟩

instance : ToWire Bool := ⟨.bool⟩
instance : FromWire Bool := ⟨fun | .bool b => pure b | v => expected "bool" v⟩

instance : ToWire String := ⟨.str⟩
instance : FromWire String := ⟨fun | .str s => pure s | v => expected "str" v⟩

instance : ToWire Float := ⟨fun x => .float (if x.isNaN then canonicalNaN else x.toBits)⟩
instance : FromWire Float := ⟨fun | .float b => pure (Float.ofBits b) | v => expected "float" v⟩

instance : ToWire ByteArray := ⟨.bytes⟩
instance : FromWire ByteArray := ⟨fun | .bytes b => pure b | v => expected "bytes" v⟩

instance : ToWire Unit := ⟨fun _ => .none⟩
instance : FromWire Unit := ⟨fun | .none => pure () | v => expected "None" v⟩

instance [ToWire α] : ToWire (Option α) := ⟨fun | none => .none | some x => toWire x⟩
instance [FromWire α] : FromWire (Option α) := ⟨fun | .none => pure none | v => some <$> fromWire v⟩

instance [ToWire α] : ToWire (List α) := ⟨fun xs => .list (xs.map toWire).toArray⟩
instance [FromWire α] : FromWire (List α) := ⟨fun
  | .list xs => xs.toList.mapM fromWire
  | v => expected "list" v⟩

instance [ToWire α] : ToWire (Array α) := ⟨fun xs => .list (xs.map toWire)⟩
instance [FromWire α] : FromWire (Array α) := ⟨fun
  | .list xs => xs.mapM fromWire
  | v => expected "list" v⟩

instance [ToWire κ] [ToWire ν] : ToWire (PyDict κ ν) :=
  ⟨fun d => .dict (d.items.map fun (k, v) => (toWire k, toWire v)).toArray⟩
instance [FromWire κ] [FromWire ν] : FromWire (PyDict κ ν) := ⟨fun
  | .dict kvs => PyDict.mk <$> kvs.toList.mapM fun (k, v) => do pure (← fromWire k, ← fromWire v)
  | v => expected "dict" v⟩

/-- A Python tuple of n values is the Lean product `A × B × C`, nested to the right. -/
class TupleParts (α : Type) where
  parts : α → List Value
  ofParts : List Value → Except String α

instance (priority := low) [ToWire α] [FromWire α] : TupleParts α where
  parts x := [toWire x]
  ofParts
    | [v] => fromWire v
    | vs => throw s!"tuple has {vs.length} values too many or too few"

instance [ToWire α] [FromWire α] [TupleParts β] : TupleParts (α × β) where
  parts p := toWire p.1 :: TupleParts.parts p.2
  ofParts
    | v :: rest => do pure (← fromWire v, ← TupleParts.ofParts rest)
    | [] => throw "tuple has too few values"

instance [ToWire α] [FromWire α] [TupleParts β] : ToWire (α × β) :=
  ⟨fun p => .tuple (TupleParts.parts p).toArray⟩
instance [ToWire α] [FromWire α] [TupleParts β] : FromWire (α × β) := ⟨fun
  | .tuple xs => TupleParts.ofParts xs.toList
  | v => expected "tuple" v⟩

/-! ## Results -/

/-- How a port's result becomes an outcome: a plain value is returned, `Except PyExc α` may raise. -/
class ToOutcome (β : Type) where
  toOutcome : β → Outcome

instance (priority := low) [ToWire β] : ToOutcome β := ⟨fun b => .ok (toWire b)⟩
instance [ToWire β] : ToOutcome (Except PyExc β) := ⟨fun
  | .ok b => .ok (toWire b)
  | .error e => .raise e.type e.message⟩

/-- How the original's outcome is read as the port's result type, to check a property on it. -/
class FromOutcome (β : Type) where
  fromOutcome : Outcome → Except String β

instance (priority := low) [FromWire β] : FromOutcome β := ⟨fun
  | .ok v => fromWire v
  | .raise t _ => throw s!"the original raised {t}, which this result type cannot hold"⟩
instance [FromWire β] : FromOutcome (Except PyExc β) := ⟨fun
  | .ok v => (fun b => Except.ok b) <$> fromWire v
  | .raise t m => pure (.error { type := t, message := m })⟩

export ToOutcome (toOutcome)
export FromOutcome (fromOutcome)

end LeanAnything
