/-! Known answers for `lean-perf audit`: ordinary loops from ordinary programs. Each has one
planted waste, named after the check that must catch it, and a twin with the same output
that must pass. `waste <case> <n>` prints how many items it handled, and a sum. -/

/-- Stands for the proof that an index is in range, which costs nothing when the program runs. -/
axiom inRange (p : Prop) : p

@[inline] def next (x : UInt64) : UInt64 := x * 0x5851F42D4C957F2D + 1

/-- `n` zeros, for a power of two. -/
def zeros (n : Nat) : ByteArray := Id.run do
  let mut a := ByteArray.empty.push 0
  while a.size < n do a := a ++ a
  return a

/-! Text: count how often each word comes, up to 255. The new counts are ready before the test
that may keep the old ones, so both must exist. -/
@[noinline] partial def wordsCopied (n i x : UInt64) (counts : ByteArray) (words : UInt64) : UInt64 :=
  if i < n then
    let j := ((x >>> 40) &&& 0xFFFF).toUSize
    let old := counts.uget j (inRange _)
    let more := counts.uset j (old + 1) (inRange _)
    if old == 0 then wordsCopied n (i + 1) (next x) more (words + 1)
    else if old < 255 then wordsCopied n (i + 1) (next x) more (words + 1)
    else wordsCopied n (i + 1) (next x) counts words
  else words + (counts.get! 7).toUInt64

@[noinline] partial def wordsInPlace (n i x : UInt64) (counts : ByteArray) (words : UInt64) : UInt64 :=
  if i < n then
    let j := ((x >>> 40) &&& 0xFFFF).toUSize
    let old := counts.uget j (inRange _)
    if old < 255 then wordsInPlace n (i + 1) (next x) (counts.uset j (old + 1) (inRange _)) (words + 1)
    else wordsInPlace n (i + 1) (next x) counts words
  else words + (counts.get! 7).toUInt64

/-! Physics: move a particle. A pair of floats is three objects for every step. -/
@[noinline] def push (place speed : Float) : Float × Float :=
  let speed := speed - 0.001 * place
  (place + 0.001 * speed, speed)

@[noinline] partial def moveBoxed (n i : UInt64) (place speed all : Float) : Float :=
  if i < n then
    let (place', speed') := push place speed
    moveBoxed n (i + 1) place' speed' (all + place * speed')
  else all

@[noinline] partial def moveFlat (dt : Float) (n i : UInt64) (place speed all : Float) : Float :=
  if i < n then
    let speed' := speed - dt * place
    moveFlat dt n (i + 1) (place + dt * speed') speed' (all + place * speed')
  else all

/-- The same with the time step written in the loop. Lean 4.37 works a decimal literal out each time. -/
@[noinline] partial def moveLiteral (n i : UInt64) (place speed all : Float) : Float :=
  if i < n then
    let speed' := speed - 0.001 * place
    moveLiteral n (i + 1) (place + 0.001 * speed') speed' (all + place * speed')
  else all

/-! Numbers: a sum of remainders, on `Nat` and on machine words. -/
@[noinline] partial def remaindersNat (n i sum : Nat) : Nat :=
  if i < n then remaindersNat n (i + 1) ((sum * 31 + i) % 1000003) else sum

@[noinline] partial def remaindersWord (n i sum : UInt64) : UInt64 :=
  if i < n then remaindersWord n (i + 1) ((sum * 31 + i) % 1000003) else sum

/-! Queries: keep and add up. Through a list, through a function that stays unknown, and directly. -/
@[noinline] def sumList (n : UInt64) : UInt64 :=
  (((List.range 1000).map fun i => i.toUInt64 * n).filter (· &&& 1 == 0)).foldl (· + ·) 0

@[noinline] partial def lists (n i sum : UInt64) : UInt64 :=
  if i < n then lists n (i + 1000) (sum + sumList i) else sum

@[noinline] partial def foldUnknown (f : UInt64 → UInt64 → UInt64) (n i sum : UInt64) : UInt64 :=
  if i < n then foldUnknown f n (i + 1) (f sum i) else sum

@[noinline] partial def foldKnown (n i sum : UInt64) : UInt64 :=
  if i < n then foldKnown n (i + 1) (next (sum ^^^ i)) else sum

/-! Scoring: the same expensive score is computed twice for each item. -/
@[noinline] partial def score (x left : UInt64) : UInt64 :=
  if left == 0 then x else score (next (x ^^^ (x >>> 29))) (left - 1)

@[noinline] def isGood (x : UInt64) : Bool := score x 40 &&& 1 == 0

@[noinline] partial def scoreTwice (n i sum : UInt64) : UInt64 :=
  if i < n then scoreTwice n (i + 1) (sum + if isGood i then score i 40 else 1) else sum

@[noinline] partial def scoreOnce (n i sum : UInt64) : UInt64 :=
  if i < n then
    let s := score i 40
    scoreOnce n (i + 1) (sum + if s &&& 1 == 0 then s else 1)
  else sum

/-! Deduplication: look for each key among all items before it, or in a table. -/
@[inline] def key (i : UInt64) : UInt64 := (next i >>> 20) &&& 0xFFFF

@[noinline] partial def among (x i j : UInt64) : Bool :=
  if j < i then (if key j == x then true else among x i (j + 1)) else false

@[noinline] partial def dedupSearch (n i found : UInt64) : UInt64 :=
  if i < n then dedupSearch n (i + 1) (if among (key i) i 0 then found else found + 1) else found

@[noinline] partial def dedupTable (n i : UInt64) (seen : ByteArray) (found : UInt64) : UInt64 :=
  if i < n then
    let j := (key i).toUSize
    if seen.uget j (inRange _) == 0 then dedupTable n (i + 1) (seen.uset j 1 (inRange _)) (found + 1)
    else dedupTable n (i + 1) seen found
  else found

/-! Joins: read a large table at random places. Each place depends on the last read, or none does. -/

@[noinline] partial def readChained (table : @& ByteArray) (mask : USize) (n i x sum : UInt64) : UInt64 :=
  if i < n then
    let j := (x >>> 20).toUSize &&& mask
    let v := (table.uget j (inRange _)).toUInt64
    readChained table mask n (i + 1) (next x + v) (sum + v)
  else sum

@[noinline] partial def readTogether (table : @& ByteArray) (mask : USize) (n i x sum : UInt64) : UInt64 :=
  if i < n then
    let j := (x >>> 20).toUSize &&& mask
    readTogether table mask n (i + 1) (next x) (sum + (table.uget j (inRange _)).toUInt64)
  else sum

/-! Filter: write down the numbers that pass a test. Whether one passes can't be guessed; the twin
always writes, and moves on only past a number that passed. -/
@[noinline] partial def keepIf (n i x : UInt64) (out : ByteArray) (at_ sum : UInt64) : UInt64 :=
  if i < n then
    if (x >>> 40) &&& 1 == 0 then
      keepIf n (i + 1) (next x) (out.uset (at_ &&& 0xFFFF).toUSize (x >>> 32).toUInt8 (inRange _)) (at_ + 1) (sum ^^^ x)
    else keepIf n (i + 1) (next x) out at_ sum
  else at_ + sum + (out.get! 7).toUInt64

@[noinline] partial def keepAlways (n i x : UInt64) (out : ByteArray) (at_ sum : UInt64) : UInt64 :=
  if i < n then
    let keep := ((x >>> 40) &&& 1) ^^^ 1
    keepAlways n (i + 1) (next x) (out.uset (at_ &&& 0xFFFF).toUSize (x >>> 32).toUInt8 (inRange _)) (at_ + keep)
      (sum ^^^ (x &&& (0 - keep)))
  else at_ + sum + (out.get! 7).toUInt64

/-! Tasks: four of them read one table. Each read counts a reference to it, or borrows it. -/
@[noinline, export waste_read_owned] def readOwned (table : ByteArray) (i : UInt64) : UInt64 :=
  (table.uget (i &&& 0xFF).toUSize (inRange _)).toUInt64

@[noinline] partial def readsOwned (table : ByteArray) (left sum : UInt64) : UInt64 :=
  if left == 0 then sum else readsOwned table (left - 1) (next (sum + readOwned table left))

@[noinline] partial def readsBorrowed (table : @& ByteArray) (left sum : UInt64) : UInt64 :=
  if left == 0 then sum
  else readsBorrowed table (left - 1) (next (sum + (table.uget (left &&& 0xFF).toUSize (inRange _)).toUInt64))

def inTasks (f : UInt64 → UInt64) : UInt64 :=
  let tasks := (List.range 4).map fun i => Task.spawn (prio := .dedicated) fun _ => f i.toUInt64
  (tasks.map Task.get).foldl (· + ·) 0

def main (args : List String) : IO UInt32 := do
  let [case, n] := args | return 1
  let count := n.toNat!
  let n := count.toUInt64
  let sum : String ← match case with
    | "copies" => pure s!"{wordsCopied n 0 1 (zeros 65536) 0}"
    | "copies-clean" => pure s!"{wordsInPlace n 0 1 (zeros 65536) 0}"
    | "data" => pure s!"{moveBoxed n 0 1 0 0}"
    | "literal" => pure s!"{moveLiteral n 0 1 0 0}"
    | "data-clean" => pure s!"{moveFlat 0.001 n 0 1 0 0}"
    | "nat" => pure s!"{remaindersNat count 0 0}"
    | "nat-clean" => pure s!"{remaindersWord n 0 0}"
    | "abstractions" => pure s!"{foldUnknown (if args.length == 9 then (· + ·) else fun s i => next (s ^^^ i)) n 0 0}"
    | "abstractions-clean" => pure s!"{foldKnown n 0 0}"
    | "lists" => pure s!"{lists n 0 0}"
    | "repeats" => pure s!"{scoreTwice n 0 0}"
    | "repeats-clean" => pure s!"{scoreOnce n 0 0}"
    | "scaling" => pure s!"{dedupSearch n 0 0}"
    | "scaling-clean" => pure s!"{dedupTable n 0 (zeros 65536) 0}"
    | "waiting" => pure s!"{readChained (zeros 67108864) 0x3FFFFFF n 0 1 0}"
    | "waiting-clean" => pure s!"{readTogether (zeros 67108864) 0x3FFFFFF n 0 1 0}"
    | "guesses" => pure s!"{keepIf n 0 1 (zeros 65536) 0 0}"
    | "guesses-clean" => pure s!"{keepAlways n 0 1 (zeros 65536) 0 0}"
    | "threads" => let table := zeros (min count 256); pure s!"{inTasks fun i => readsOwned table (n / 4) i}"
    | "threads-clean" => let table := zeros (min count 256); pure s!"{inTasks fun i => readsBorrowed table (n / 4) i}"
    | _ => return 1
  IO.println s!"items={count} sum={sum}"
  return 0
