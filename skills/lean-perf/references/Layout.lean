import Lean

/-!
`#layout T` prints how compiled code stores a value of type `T`. It follows two pointers from the
value; `#layout (depth := 4) T` follows four. Checked on Lean 4.37.1.

Field order, offsets, tags and erasure come from the compiler (`getCtorLayout`, `toImpureType`,
`hasTrivialImpureStructure?`). The sizes of headers, boxes and built-in types come from `lean.h`.
`tests/lean/Layouts.lean`, in the repository, compares both with a running program.
-/

open Lean Meta Elab Command Compiler LCNF

namespace LeanPerf.Layout

/-- The heap objects of a value that shares none of them. Not `exact` means at least these. -/
structure Heap where
  objects : Nat := 0
  bytes : Nat := 0
  exact : Bool := true
  deriving Inhabited

def Heap.add (a b : Heap) : Heap :=
  ⟨a.objects + b.objects, a.bytes + b.bytes, a.exact && b.exact⟩

/-- How one value is stored: in words, in lines about what it points to, and its heap objects. -/
structure View where
  text : String
  below : Array String := #[]
  heap : Heap := {}
  deriving Inhabited

/-- The types already printed: how many pointers were followed from each, and its heap objects. -/
abbrev LayoutM := StateRefT (Std.HashMap Expr (Nat × Heap)) MetaM

/-- `lean_object` is 8 bytes, and `lean_alloc_ctor` rounds up to 8. -/
def objectBytes (pointers scalarBytes : Nat) : Nat :=
  (8 + pointers * usizeSize + scalarBytes + 7) / 8 * 8

def count (n : Nat) (thing : String) : String := s!"{n} {thing}{if n == 1 then "" else "s"}"

def Heap.text (h : Heap) : String :=
  s!"{if h.exact then "" else "at least "}{count h.objects "object"}, {count h.bytes "byte"}"

/-- Aligned lines of name, type and storage, each followed by the lines below it. -/
def table (rows : Array (String × String × View)) : Array String := Id.run do
  let width (cell : String × String × View → String) :=
    rows.foldl (fun n row => max n (cell row).length) 0
  let pad (s : String) (n : Nat) := if n == 0 then "" else s.pushn ' ' (n + 2 - s.length)
  let mut lines := #[]
  for (name, type, view) in rows do
    lines := lines.push (pad name (width (·.1)) ++ pad type (width (·.2.1)) ++ view.text)
    lines := lines ++ view.below.map ("  " ++ ·)
  return lines

def representation (type : Expr) : MetaM Expr := do
  toImpureType (← toMonoType (← toLCNFType type))

/-- `type` reduced as the compiler reduces it. A structure left with one field becomes that field,
and a quotient the type it is of. -/
partial def reduce (type : Expr) : MetaM Expr := do
  let type ← withTransparency .all (whnf type)
  if type.isAppOfArity ``Quot 2 then return ← reduce type.appFn!.appArg!
  let .const name levels := type.getAppFn | return type
  let some info ← hasTrivialImpureStructure? name | return type
  let ctor := mkAppN (.const info.ctorName levels) type.getAppArgs[*...info.numParams]
  let (fields, _, _) ← forallMetaTelescopeReducing (← inferType ctor)
  reduce (← inferType fields[info.fieldIdx]!)

def pretty (type : Expr) : MetaM String :=
  return (← ppExpr type).pretty (width := 1000000)

/-- The type, and the one stored in its place if there is one: `Fin 3 = Nat`. -/
def label (type : Expr) : MetaM String := do
  let reduced ← reduce type
  if reduced == (← withTransparency .all (whnf type)) then return ← pretty type
  return s!"{← pretty type} = {← pretty reduced}"

def scalarBytes? : Expr → Option Nat
  | ImpureType.uint8 => some 1
  | ImpureType.uint16 => some 2
  | ImpureType.uint32 | ImpureType.float32 => some 4
  | ImpureType.uint64 | ImpureType.float => some 8
  | ImpureType.usize => some usizeSize
  | _ => none

/-- A scalar where a pointer is needed. The compiler's `boxed` leaves `UInt32` and `USize` open. -/
def box (type : Expr) (size : Nat) : View :=
  let inWord := ImpureType.Lean.Expr.boxed type == ImpureType.tagged ||
    type == ImpureType.uint32 && usizeSize == 8
  if inWord then { text := "boxed scalar" }
  else
    let size := objectBytes 0 size
    { text := s!"pointer to a box of {count size "byte"}", heap := { objects := 1, bytes := size } }

/-- The sizes of the spill objects of a constructor with more fields than one object can hold. -/
def spills (layout : CtorLayout) : Array Nat := Id.run do
  let mut pointers := #[]
  for field in layout.fieldInfo do
    if let .spilled depth i _ := field then
      pointers := pointers.rightpad depth 0 |>.set! (depth - 1) (i + 1)
  let last := pointers.size - 1
  return pointers.mapIdx fun i n => objectBytes (if i == last then n else n + 1) 0

mutual

/-- A value of `type` where a pointer is needed: a constructor's field or an array's element. -/
partial def word (type : Expr) (depth : Nat) (top := false) : LayoutM View := do
  let type ← reduce type
  let rep ← representation type
  if let some size := scalarBytes? rep then return box rep size
  if rep matches ImpureType.erased | ImpureType.void | ImpureType.tagged then
    return { text := "boxed scalar" }
  let kind := if rep == ImpureType.object then "pointer" else "pointer or boxed scalar"
  let builtin (words : Nat) (rest : String) (child : Option (String × Expr) := none) := do
    let rows ← if depth == 0 then pure #[] else child.toArray.mapM fun (name, child) =>
      return (name, ← label child, ← word child (depth - 1))
    let size := 8 + words * usizeSize
    return { text := s!"pointer to {count size "byte"}{rest}", below := table rows
             heap := { objects := 1, bytes := size, exact := false } }
  let bits := if usizeSize == 8 then 63 else 31
  match type.getAppFn, type.getAppArgs with
  | .const ``Nat _, _ =>
    return { text := s!"boxed scalar below 2^{bits}, else pointer to a big integer"
             heap := { exact := false } }
  | .const ``Int _, _ =>
    return { text := s!"boxed scalar if it fits {min bits 32} bits, else pointer to a big integer"
             heap := { exact := false } }
  | .const ``String _, _ => builtin 3 " + 1 per byte of capacity"
  | .const ``ByteArray _, _ => builtin 2 " + 1 per byte of capacity"
  | .const ``FloatArray _, _ => builtin 2 " + 8 per slot of capacity"
  | .const ``Array _, #[item] => builtin 2 s!" + {usizeSize} per slot of capacity" ("[i]", item)
  | .const ``Thunk _, #[value] => builtin 2 ", a thunk" ("value", value)
  | .const ``Task _, #[value] => builtin 2 ", a task" ("value", value)
  | .forallE .., _ => builtin 2 s!" + {usizeSize} per captured value, a closure"
  | .const name levels, args =>
    let .inductInfo info ← getConstInfo name
      | return { text := s!"{kind}, known only at run time", heap := { exact := false } }
    -- The indices of a family such as `Vec α n` do not change how it is stored.
    let params := args[*...info.numParams].toArray
    let family := mkAppN type.getAppFn params
    if let some (depth', heap) := (← get)[family]? then
      if depth ≤ depth' then return { text := s!"{kind}, {← pretty type} as above", heap }
    modify (·.insert family (depth, { exact := false }))
    let views ← info.ctors.toArray.mapM (constructor · levels params depth)
    let heap := views.foldl (init := views[0]!.heap) fun least { heap, .. } =>
      ⟨min least.objects heap.objects, min least.bytes heap.bytes, heap.exact && views.size == 1⟩
    modify (·.insert family (depth, heap))
    if views.size == 1 && !top then
      return { views[0]! with text := s!"pointer to {views[0]!.text}" }
    let rows := info.ctors.toArray.zip views |>.map fun (ctor, view) =>
      let total := if top && view.heap.objects > 0
        then s!"; with all it points to, {view.heap.text}" else ""
      (ctor.getString!, "", { view with text := view.text ++ total })
    return { text := kind, below := table rows, heap }
  | _, _ => return { text := s!"{kind}, known only at run time", heap := { exact := false } }

/-- One constructor's object and its fields, in the order they are declared. -/
partial def constructor (ctor : Name) (levels : List Level) (params : Array Expr) (depth : Nat) :
    LayoutM View := do
  -- With computed fields, the object is that of the hidden `_impl` constructor.
  let ctor := if (← getEnv).contains (ctor ++ `_impl) then ctor ++ `_impl else ctor
  let layout ← getCtorLayout ctor
  let info := layout.ctorInfo
  if info.isScalar then return { text := s!"boxed scalar {info.cidx}" }
  let size := objectBytes info.size (info.usize * usizeSize + info.ssize)
  let spills := spills layout
  let own : Heap := { objects := 1 + spills.size, bytes := spills.foldl (· + ·) size }
  let spilled := String.join (spills.toList.map fun n => s!" + a spill object of {n}")
  let text := s!"{count size "byte"}{spilled}, tag {info.cidx}"
  if depth == 0 then return { text := text ++ ", ...", heap := { own with exact := false } }
  forallTelescopeReducing (← inferType (mkAppN (.const ctor levels) params)) fun fields _ => do
    let mut heap := own
    let mut rows := #[]
    let slot (i : Nat) := 8 + i * usizeSize
    for field in fields, place in layout.fieldInfo do
      let type := (← inferType field).cleanupAnnotations
      let view ← match place with
        | .erased | .void => pure { text := "erased" }
        | .usize i => pure { text := s!"at {slot i}: {count usizeSize "byte"}" }
        | .scalar size offset _ =>
          pure { text := s!"at {slot (info.size + info.usize) + offset}: {count size "byte"}" }
        | .object i _ =>
          let view ← word type (depth - 1)
          pure { view with text := s!"at {slot i}: {view.text}" }
        | .spilled n i _ =>
          let view ← word type (depth - 1)
          pure { view with text := s!"at {slot i} of spill object {n}: {view.text}" }
      heap := heap.add view.heap
      let name := (← field.fvarId!.getUserName).eraseMacroScopes
      rows := rows.push (toString name, ← label type, view)
    return { text, below := table rows, heap }

end

/-- What `#layout` prints. -/
def describe (type : Expr) (depth : Nat) : MetaM String := do
  let rep ← representation type
  let view ← match scalarBytes? rep with
    | some size =>
      let boxed := s!"where a pointer is needed, {(box rep size).text}"
      pure { text := s!"{count size "byte"}, not on the heap; {boxed}" }
    | none =>
      if rep matches ImpureType.erased | ImpureType.void then pure { text := "erased" }
      else (word type (depth + 1) (top := true)).run' {}
  return "\n".intercalate (s!"{← label type}: {view.text}" :: (view.below.map ("  " ++ ·)).toList)

syntax "#layout " atomic("(" &"depth" " := " num ") ")? term : command

elab_rules : command
  | `(#layout $[(depth := $depth)]? $type) => runTermElabM fun _ => do
    let type ← instantiateMVars (← Term.withSynthesize (Term.elabType type))
    unless type.hasSorry do logInfo (← describe type ((depth.map (·.getNat)).getD 2))

end LeanPerf.Layout
