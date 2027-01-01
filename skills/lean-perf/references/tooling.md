# Seeing each stage, from Lean to assembly

A cost shows first at some stage and gets harder to read in every stage below
it. The IR is usually the one to read: it still has Lean's names, and boxing,
allocation and reference counts are already explicit. Commands checked on
Lean 4.37.1 and 4.38.0-rc2; run them in the Lake project.

| Stage | What becomes visible | Command |
|---|---|---|
| Types | Erased fields, scalars and pointers of a type, bytes per value | [`#layout`](#how-a-type-is-stored) |
| Compiler passes (LCNF) | What was inlined, specialised and lifted out | `lake lean Foo.lean -- -Dtrace.Compiler.specialize=true` (or `.saveMono`, `.resetReuse`, `.explicitBoxing`, `.explicitRc`) |
| IR | Boxes, allocations, `inc` and `dec`, borrowed parameters `@&` | `lake lean Foo.lean -- -Dtrace.compiler.ir.result=true` |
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

## How a type is stored

[`Layout.lean`](Layout.lean) defines the command `#layout`. For a type in module `Foo`,
with the path to this folder in `$REF`:

```sh
lake build Foo
{ echo 'import Foo'; cat "$REF/Layout.lean"; echo '#layout Array Tally'; } > /tmp/Layout.lean
lake lean /tmp/Layout.lean
```

```
Array Tally: pointer to 24 bytes + 8 per slot of capacity
  [i]  Tally  pointer to 24 bytes, tag 0
    counts    ByteArray  at 8: pointer to 24 bytes + 1 per byte of capacity
    distinct  Nat        at 16: boxed scalar below 2^63, else pointer to a big integer
```

- Offsets count from the start of the object, whose first 8 bytes are its header.
- `Fin 3 = Nat` means that one field is left at run time and is stored in place
  of the structure.
- *at least* means that the rest depends on the value: the capacity of an
  array, the length of a string, a number too big for a word, the constructor
  that was used, or pointers it did not follow. `#layout (depth := 4) T` follows four.
- The totals assume that nothing is shared.

## Where the time goes

Most of Lean's runtime is inlined into your functions, so a profile by function
charges it to them. Its source lines tell it apart: they are in `lean.h`.
Set `moreLeancArgs = ["-g"]` on the `lean_exe`, which adds names and changes no
instruction. Then, on Linux:

```sh
perf record -o /tmp/app.data .lake/build/bin/app large.txt
perf report -i /tmp/app.data --stdio -s srcfile       # how much is lean.h
perf report -i /tmp/app.data --stdio -s sym,srcline   # which line, in which function
sed -n 1850,1858p "$(lean --print-prefix)/include/lean/lean.h"
```

```
36.12%  l_warm1   lean.h:1858
```

Line 1858 is in `lean_usize_to_nat`, so a third of that program's time went to
turning indices into `Nat`. The name of the runtime
function says which of the [costs](lean-costs.md) it is.

- For which line copies or allocates, and why: `leanprof run app -- args`, then
  `leanprof explain`. `leanprof explain --static` finds likely copies without
  running anything. An exact count slows the program, so use a small input.
- For time lost to memory or to wrong guesses at branches: `perf stat --topdown`,
  or `perf record -e branch-misses`. Many cloud machines hide the counters they
  need. There, `valgrind --tool=callgrind --branch-sim=yes --cache-sim=yes` simulates both.
- Where `perf` is not installed, `valgrind --tool=callgrind` and then
  `callgrind_annotate` count instructions by function and line. It runs tens of
  times slower, so use a small input. If it stops on an instruction it doesn't
  know, build without `-march=native`.
- Freeing counts too. Lean frees a value after its last use, so a function that
  uses its input last also pays for freeing it. With a million small arrays
  that made a 4 ms loop take 19. To leave it out, use the input again
  after you stop the clock.
- A bare `leanc` needs `-O3 -DNDEBUG`. Without them Lean's assertions run, and
  no number means much.

## Whether a change helped

Keep the old binary, then time the two in alternation:

```sh
leanprof measure-pair --base /tmp/app-old --candidate .lake/build/bin/app -- large.txt
```

It fails when the outputs differ. If the program prints its own time, skip that
line with `--ignore-lines`, or strip it with a wrapper script when a result is on the same
line. If it says *inconclusive*, use an input that runs longer. Compare peak memory too, with
`leanprof stat`: a table made larger in advance can buy its speed there.

## Proofs

A proof that a rewrite is correct is only as good as its axioms:
`#print axioms thm` should list nothing beyond `propext`, `Classical.choice`
and `Quot.sound`.
