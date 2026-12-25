/-! Types for `#layout`, and a program that reads values of them back through the C runtime.
`Layouts.txt` is what the command prints for them, and `Layouts.jsonl` what the program prints. -/

inductive Color where
  | red | green | blue

structure Point where
  x : Float
  y : Float

structure Meters where
  val : Float

abbrev Positive := { n : Nat // n > 0 }

structure Mixed where
  a : UInt8
  name : String
  b : UInt64
  c : UInt16
  count : Nat
  d : USize
  e : Float
  f : UInt32
  g : Float32
  flag : Bool
  color : Color
  letter : Char
  index : Fin 10
  height : Meters
  positive : count > 0
  h : USize

structure Nested where
  origin : Point
  pair : UInt64 × UInt8
  none : Option Point
  some : Option Point
  unit : Unit

/-- The first has fewer bytes, and the second fewer objects. -/
inductive Side where
  | nested (point : Point)
  | flat (a b c d e : UInt64)

inductive Shape where
  | empty
  | circle (radius : Float)
  | square (side : Nat) (filled : Bool)
  | named (name : String) (shape : Shape)
  | unknown

/-- Its objects also hold `size`, which the source does not show in the constructors. -/
inductive Tree where
  | leaf (value : UInt32)
  | node (left right : Tree)
with
  @[computed_field] size : Tree → UInt64
    | .leaf _ => 1
    | .node l r => l.size + r.size

open Lean in
/-- More pointers than one object can hold. -/
macro "wide_structure" : command => do
  let names := (Array.range 510).map fun i => mkIdent (.mkSimple s!"f{i}")
  `(structure $(mkIdent `Wide) where
      ($names* : Nat)
      ($(mkIdent `last) : UInt16))
set_option maxRecDepth 10000 in
wide_structure

open Lean in
macro "wide " last:term:max start:term:max : term => do
  let args ← (Array.range 510).mapM fun i => `($start + $(quote i))
  `($(mkIdent `Wide.mk) $args* $last)

/-- Any value, in the form a constructor's field or an array's element holds it. -/
abbrev Object := NonScalar

@[noinline] unsafe def object {α : Type} (value : α) : Object := unsafeCast value

namespace Object

@[extern c inline "lean_is_scalar(#1)"] opaque isScalar (x : @& Object) : Bool
@[extern c inline "lean_unbox(#1)"] opaque unbox (x : @& Object) : USize
@[extern c inline "lean_ptr_tag(#1)"] opaque tag (x : @& Object) : UInt8
@[extern c inline "lean_object_byte_size(#1)"] opaque byteSize (x : @& Object) : USize
@[extern c inline "lean_ctor_num_objs(#1)"] opaque numObjs (x : @& Object) : USize
@[extern c inline "((uint8_t*)#1)[#2]"] opaque byte (x : @& Object) (i : USize) : UInt8
@[extern c inline "(lean_inc(((lean_object**)#1)[#2]), ((lean_object**)#1)[#2])"]
opaque pointer (x : @& Object) (word : USize) : Object
@[extern c inline "lean_array_size(#1)"] opaque arraySize (x : @& Object) : USize
@[extern c inline "lean_array_capacity(#1)"] opaque arrayCapacity (x : @& Object) : USize
@[extern c inline "lean_sarray_capacity(#1)"] opaque sarrayCapacity (x : @& Object) : USize
@[extern c inline "lean_string_capacity(#1)"] opaque stringCapacity (x : @& Object) : USize
@[extern c inline "lean_closure_num_fixed(#1)"] opaque captured (x : @& Object) : USize

/-- A boxed scalar as its number, and an object as its tag, size and contents. -/
partial def json (x : Object) : String :=
  if x.isScalar then toString x.unbox
  else
    let pointers (first count : USize) :=
      ", ".intercalate <| (List.range count.toNat).map fun (i : Nat) =>
        (x.pointer (first + i.toUSize)).json
    let kind := match x.tag.toNat with
      | 245 => s!"\"capacity\": {x.captured}"
      | 246 => s!"\"capacity\": {x.arrayCapacity}, \"pointers\": [{pointers 3 x.arraySize}]"
      | 248 => s!"\"capacity\": {x.sarrayCapacity}"
      | 249 => s!"\"capacity\": {x.stringCapacity}"
      | 250 => "\"integer\": true"
      | 251 | 252 => s!"\"pointers\": [{pointers 1 1}]"
      | _ =>
        let start := 8 + 8 * x.numObjs
        let scalars := (List.range (x.byteSize - start).toNat).map fun (i : Nat) =>
          toString (x.byte (start + i.toUSize))
        s!"\"pointers\": [{pointers 1 x.numObjs}], \"scalars\": [{", ".intercalate scalars}]"
    s!"\{\"tag\": {x.tag}, \"bytes\": {x.byteSize}, {kind}}"

end Object

/-- One value: its type as `#layout` is asked for it, and the numbers the source reads from it. -/
@[noinline] unsafe def report {α : Type} (type : String) (value : α)
    (fields : List (String × Nat) := []) : IO Unit :=
  let fields := ", ".intercalate <| fields.map fun (name, n) => s!"\"{name}\": {n}"
  IO.println s!"\{\"type\": \"{type}\", \"fields\": \{{fields}}, \"value\": {(object value).json}}"

set_option maxRecDepth 10000
-- Constants would be laid out by the C compiler and not by the allocator.
set_option compiler.extract_closed false

/-- `n` is 1, and unknown to the compiler. -/
@[noinline] unsafe def reports (n : Nat) (h : n > 0) : IO Unit := do
  let float := n.toFloat
  report "Bool" (n == 1)
  report "Color" (if n == 1 then Color.blue else .red)
  report "Unit" (if n == 1 then () else ())
  report "UInt8" (n + 6).toUInt8
  report "UInt16" (n + 300).toUInt16
  report "UInt32" (n + 70000).toUInt32
  report "UInt64" (n + 70000).toUInt64
  report "USize" (n + 70000).toUSize
  report "Float" (float + 0.5)
  report "Float32" (float + 0.5).toFloat32
  report "Char" (Char.ofNat (n + 64))
  report "Meters" (Meters.mk (float + 0.5))
  let mixed : Mixed := {
    a := (n + 0xa0).toUInt8, name := "mixed".pushn '!' n, b := (n + 0x1122334455667788).toUInt64
    c := (n + 0xb1b2).toUInt16, count := n, d := (n + 0x99aabbccddeeff).toUSize, e := float + 0.25
    f := (n + 0xc1c2c3c4).toUInt32, g := (float + 0.75).toFloat32, flag := n == 1
    color := if n == 1 then .blue else .red, letter := Char.ofNat (n + 0x3b0), index := Fin.ofNat 10 (n + 6)
    height := ⟨float + 1.5⟩, positive := h, h := (n + 0x5152535455).toUSize }
  report "Mixed" mixed [("a", mixed.a.toNat), ("b", mixed.b.toNat), ("c", mixed.c.toNat),
    ("d", mixed.d.toNat), ("e", mixed.e.toBits.toNat), ("f", mixed.f.toNat),
    ("g", mixed.g.toBits.toNat), ("flag", mixed.flag.toNat), ("color", 2),
    ("letter", mixed.letter.toNat), ("height", mixed.height.val.toBits.toNat), ("h", mixed.h.toNat),
    ("count", mixed.count), ("index", mixed.index)]
  let point : Point := ⟨float + 0.25, float + 0.75⟩
  let xy := [("x", point.x.toBits.toNat), ("y", point.y.toBits.toNat)]
  report "Point" point xy
  report "Nested" { origin := ⟨float, float⟩, pair := (n.toUInt64, n.toUInt8), none := none
                    some := some ⟨float, float⟩, unit := () : Nested } [("none", 0), ("unit", 0)]
  report "Option Nat" (if n == 1 then none else some n)
  report "Option Nat" (some n)
  let u := n.toUInt64
  report "Option Side" (if n == 1 then none else some (Side.nested point))
  report "Option Side" (some (Side.nested point))
  report "Option Side" (some (Side.flat u u u u u))
  report "Nat × UInt64" (n, n.toUInt64)
  report "Float × UInt32" (float, n.toUInt32)
  report "Positive" (⟨n, h⟩ : Positive)
  report "Fin 10" (Fin.ofNat 10 n)
  report "Shape" (if n == 1 then Shape.empty else .unknown)
  report "Shape" (if n == 1 then Shape.unknown else .empty)
  report "Shape" (Shape.circle (float + 0.5)) [("radius", (float + 0.5).toBits.toNat)]
  report "Shape" (Shape.square n (n == 1)) [("filled", 1)]
  report "Shape" (Shape.named ("s".pushn 's' n) (if n == 1 then .empty else .unknown))
  report "Tree" (Tree.leaf (n + 41).toUInt32) [("size", 1), ("value", n + 41)]
  report "Tree" (Tree.node (.leaf n.toUInt32) (.leaf n.toUInt32)) [("size", 2)]
  report "Wide" (wide (n + 0xd1d2).toUInt16 n)
    (("last", n + 0xd1d2) :: (List.range 510).map fun i => (s!"f{i}", n + i))
  report "Nat" n
  report "Nat" (2 ^ 63 - n)
  report "Nat" (2 ^ 63 - 1 + n)
  report "Nat" (2 ^ 1000 * n)
  report "Int" (-(n : Int))
  report "Int" (2 ^ 31 - (n : Int))
  report "Int" (2 ^ 31 - 1 + (n : Int))
  report "String" ("αβγ".pushn 'δ' n)
  report "ByteArray" ((ByteArray.emptyWithCapacity (n + 9)).push n.toUInt8)
  report "FloatArray" ((FloatArray.emptyWithCapacity (n + 9)).push float)
  report "Array UInt64" (((Array.emptyWithCapacity (n + 4)).push n.toUInt64).push (n + 1).toUInt64)
  report "Array UInt8" ((Array.emptyWithCapacity (n + 4)).push n.toUInt8)
  report "List UInt64" (if n == 1 then [] else [n.toUInt64])
  report "List UInt64" [n.toUInt64, (n + 1).toUInt64]
  report "Nat → Nat" (fun m => m + n)
  report "Thunk Nat" (Thunk.pure n)
  report "Task Nat" (Task.pure n)
  report "Squash UInt64" (Squash.mk n.toUInt64)

unsafe def main (args : List String) : IO Unit :=
  reports (args.length + 1) (Nat.succ_pos _)
