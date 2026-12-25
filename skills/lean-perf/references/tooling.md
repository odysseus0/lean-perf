# Seeing each stage, from Lean to assembly

A cost shows first at some stage and gets harder to read in every stage below
it. The IR is usually the one to read: it still has Lean's names, and boxing,
allocation and reference counts are already explicit. Commands checked on
Lean 4.37.1 and 4.38.0-rc2; run them in the Lake project.

| Stage | What becomes visible | Command |
|---|---|---|
| Types | Erased fields, scalars and pointers of a type, bytes per value | `lean-perf layout Foo "Array UInt64"` |
| Compiler passes (LCNF) | What was inlined, specialised and lifted out | `lake lean Foo.lean -- -Dtrace.Compiler.specialize=true` (or `.saveMono`, `.resetReuse`, `.explicitBoxing`, `.explicitRc`) |
| IR | Boxes, allocations, `inc` and `dec`, borrowed parameters `@&` | `lean-perf costs Foo f`, or `lake lean Foo.lean -- -Dtrace.compiler.ir.result=true` |
| C | Calls into the runtime: `lean_alloc_ctor`, `lean_apply_1`, `lean_nat_add` | `cat "$(lake query +Foo:c)"` |
| Assembly | Bounds checks, vector instructions, spills | `objdump -d .lake/build/bin/app` |
| Run time | Where the time goes, cache misses, copies that happened | `perf record -g`, `perf stat`, `samply`, [`leanprof`](https://github.com/lambdaclass/leanprof), `dbgTraceIfShared` |

In the IR:

- An update of `x` copies if something still holds `x`: an `inc x` before it
  with no matching `dec`, or a record holding `x` that is used later.
- `isShared x` picks between reusing `x`'s memory and allocating. The branch
  for `true` runs only when something else holds `x`.
- `f._boxed` is the version of `f` called through a closure, with every
  argument boxed.
- A function that isn't there was inlined into its callers.

A proof that a rewrite is correct is only as good as its axioms:
`#print axioms thm` should list nothing beyond `propext`, `Classical.choice`
and `Quot.sound`.
