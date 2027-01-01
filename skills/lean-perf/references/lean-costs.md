# Where compiled Lean is slow today

Lean's compiler hides some costs that C, C++ or Rust would show in the types.
These are the general ones, checked on `nightly-2026-12-15`. Each says what
Lean does, which programs it touches, how to see it, and what gets around it.
[tooling.md](tooling.md#where-the-time-goes) shows what they take in your program.

They describe the current compiler and will age. The Lean team
[plans](https://lean-lang.org/fro/roadmap/y4-1) stack-allocated objects,
uniqueness annotations and better array code, with work starting in 2027.
When this page and the generated code disagree, believe the generated code.

## Data lives behind pointers

Lean has no compound value types. A structure or constructor with two or more
runtime fields is an object on the heap. Generic containers such as `Array`
have one layout for every element type, so they hold pointers or small tagged
values, and a wide scalar such as `UInt64` or `Float` gets
[a box of its own](https://lean-lang.org/doc/reference/latest/Run-Time-Code/Boxing/).

- **Touches:** programs that keep many small records, numeric arrays, or keys
  in hash tables. They pay in allocation and in cache misses.
- **See it:** [`#layout`](tooling.md#how-a-type-is-stored) for the pointers
  and bytes of one type; `lean_alloc_ctor` and `lean_box_uint64` in the generated C;
  cache misses that grow with the data.
- **Watch for:** a record rebuilt to change one counter, which can allocate on
  every step. Keep the counter as an argument of the loop.
- **Gets around it:** scalars and one-field structures, which stay unboxed;
  several small fields packed into one word; `ByteArray` or `FloatArray` for
  bulk data, read a word at a time where the release has it
  (`ByteArray.ugetUInt64LE`, not in 4.37); one array per field.
- **Misses that are left:** compute a batch of addresses first and read them in
  one short pass, so the misses overlap instead of waiting for each other.

## Whether an update copies is invisible

Values are immutable, and the runtime updates one in place only when nothing
else refers to it. Otherwise it
[copies the whole object](https://lean-lang.org/doc/reference/latest/Run-Time-Code/Reference-Counting/).
Neither the types nor a warning tells you which will happen. One leftover
reference, such as a record still holding the array you took from it, can turn
a constant-time update into a linear one with the same output.

The compiler often lets go of the outer record by itself, so holding it in the
source proves nothing. It can't when some path after the update still returns
the old record, or reads from it.

- **Touches:** any loop that updates an array, table or string, above all one
  stored inside another structure.
- **See it:** `dbgTraceIfShared`;
  `Array.markLinear` or `ByteArray.markLinear`, which turn a later copy into a
  panic when `LEAN_ABORT_ON_NONLINEAR` is set; an `inc` on the object before the write in
  the compiler's IR; [`leanprof`](https://github.com/lambdaclass/leanprof),
  which counts copies; time that grows faster than the work.
- **Gets around it:** let go of the outer value before the update, by taking
  the record apart or swapping the field out; decide whether to update before
  updating.

## Abstractions cost whatever the compiler fails to remove

Higher-order functions, type classes, `do` blocks and collections passed
between functions are free only when the compiler inlines or specialises them
away. When it does not, a function argument becomes an indirect call, a list
or array made to be looped over once is really built, and a `for` loop with
several mutable variables may allocate a tuple for them on each iteration.
A local function that uses variables around it can become a closure on the heap.
A decimal literal such as `0.001` is a call to `Float.ofScientific`, made again
on every turn of the loop it stands in.

- **Touches:** hot loops written in idiomatic style, and generic library code
  called from them.
- **See it:** `lean_apply_*`, `lean_array_push` or `lean_alloc_ctor` inside a
  loop in the generated C; `trace.Compiler.specialize`.
- **Gets around it:** `@[inline]` and `@[specialize]`; a `ForIn` instance that
  produces elements as the loop asks for them; a tail-recursive function with
  the loop state as arguments; a `Float` constant passed in as an argument.

## The default number type is not a machine integer

`Nat` and `Int` have no upper limit. Small values avoid the heap, but
arithmetic must check for the large case and may call the runtime. `Nat` is
also what indices and sizes use, so it enters loops that never mention it.

- **Touches:** index arithmetic, counters and bounds checks in tight loops.
- **See it:** `lean_nat_*` calls in the generated C.
- **Gets around it:** `USize` or fixed-width integers in the loop; a bound
  passed as a proof, which is erased, in place of a check at run time.

## Some constants are looked up on each use

A literal of type `Int8` to `Int64` is not compiled to a number. It becomes a
global that is filled in on first use, and every use checks whether that has
happened. The C compiler can't see the value either, so `x * 128` stays a
multiplication. In a loop of one multiplication, one addition and one
subtraction, this took 309 ms in place of 61. Named constants such as
`Int32.minValue` are looked up too. `UInt64` and `USize` literals are fine.

- **Touches:** signed arithmetic in tight loops, such as decoding or sums that
  start from 0.
- **See it:** a name ending in `_closed_0` in the IR, `lean_uint64_once` in the C.
- **Gets around it:** `(128 : UInt64).toInt64`, which compiles to the number
  and equals the literal by `rfl`; or the constant passed in as an argument.

## Array data starts 24 bytes in

The header of a `ByteArray` or `FloatArray` takes 24 bytes. If you store
16- or 32-byte groups from offset 0, some 16-byte reads and writes cross a
64-byte cache line, and those are slower.

- **Touches:** vectorised loops over a `ByteArray`. Reads of 8 bytes at multiples of 8 never cross.
- **See it:** no compiler stage shows it. Move the data by 8 bytes and time the loop again. Two loops over 32-byte
  groups went from 19.1 to 13.4 ms and from 11.2 to 8.0.
- **Gets around it:** leave the first 8 bytes unused, inside the array type, so
  that its users don't see it.

## A new array is filled before you fill it

Lean can't hand out memory that holds nothing, so an array made to be
filled is first written with a default value.

- **Touches:** loops that make a large array on every turn.
- **See it:** `replicate` in the source, followed by a write to every slot.
- **Gets around it:** start from zeros and write only the part in use; or keep
  one array and use it again.

## Threads write to data they only read

Taking and dropping a reference changes the object's count. Once an object is
reachable from several threads those changes are atomic, so threads that only
read it still contend. Such an object also stays marked as shared: later
updates copy it, even with one reference left.

- **Touches:** tasks that read a common table, and data handed from task to
  task and then updated.
- **See it:** `inc` and `dec` on the shared object inside the loop, in the IR;
  time per operation that rises with the thread count.
- **Gets around it:** borrowed parameters (`@&`), so the loop leaves the count
  alone; data created, updated and kept inside one task.

## What this rests on

The [model checker](https://github.com/odysseus0/lean-perf/blob/main/docs/lean-model-checker.md#what-each-lean-cost-came-to)
ran into five of them; its page has the size of each and the compiler output. The
sections on constants, the 24 bytes and filling come from a second program, a
check of a matrix certificate, on the same nightly. The
copying and the loop allocations also turned up in
[LambdaClass's compiler](https://blog.lambdaclass.com/leanprof-profiling-lean-4-programs-and-proofs).
How much each costs depends on the program, so measure it in yours.
