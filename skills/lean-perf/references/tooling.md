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

## Where the time goes

Most of Lean's runtime is inlined into your functions, so a profile by function
charges it to them. Its source lines tell it apart: they are in `lean.h`.
Set `moreLeancArgs = ["-g"]` on the `lean_exe`, which adds names and changes no
instruction. Then, on Linux:

```sh
perf record -o /tmp/app.data .lake/build/bin/app large.txt
perf report -i /tmp/app.data --stdio -s srcfile       # how much is lean.h
perf report -i /tmp/app.data --stdio -s sym,srcline   # which line, in which function
sed -n 1858p "$(lean --print-prefix)/include/lean/lean.h"
```

```
36.12%  l_warm1   lean.h:1858     static inline lean_obj_res lean_usize_to_nat(size_t n) {
```

So a third of that program converted indices to `Nat`. The name of the runtime
function says which of the [costs](lean-costs.md) it is.

- For which line copies or allocates, and why: `leanprof run` and `leanprof explain`.
- For time lost to memory or to wrong guesses at branches: `perf stat --topdown`,
  or `perf record -e branch-misses`. Most cloud machines hide the counters they
  need. There, `valgrind --tool=callgrind --branch-sim=yes --cache-sim=yes` simulates both.
- A bare `leanc` needs `-O3 -DNDEBUG`. Without them Lean's assertions run, and
  no number means much.

A proof that a rewrite is correct is only as good as its axioms:
`#print axioms thm` should list nothing beyond `propext`, `Classical.choice`
and `Quot.sound`.
