/-! Draw `n` keys below `size`, count each one up to 255, and count how many different ones
came up. Two versions with the same output: `tallyEager` copies the whole table on every draw,
`tallyLate` never does. -/

structure Tally where
  counts : ByteArray
  distinct : Nat

@[inline] def key (i : UInt64) (size : USize) : USize :=
  ((i * 0x9E3779B97F4A7C15) >>> 32).toUSize % size

/-- The new table is ready before we know whether to use it. The last branch keeps the old
one, so both must exist and the update copies. -/
@[inline] def Tally.addEager (t : Tally) (k : Nat) : Tally :=
  let old := t.counts.get! k
  let counts := t.counts.set! k (old + 1)
  if old == 0 then { counts, distinct := t.distinct + 1 }
  else if old < 255 then { t with counts }
  else t

/-- The same test first. Past it nothing needs the old table, so the update is in place. -/
@[inline] def Tally.addLate (t : Tally) (k : Nat) : Tally :=
  let old := t.counts.get! k
  if old == 255 then t
  else
    let counts := t.counts.set! k (old + 1)
    if old == 0 then { counts, distinct := t.distinct + 1 } else { t with counts }

partial def tallyEager (t : Tally) (i n : UInt64) : Tally :=
  if i == n then t else tallyEager (t.addEager (key i t.counts.usize).toNat) (i + 1) n

partial def tallyLate (t : Tally) (i n : UInt64) : Tally :=
  if i == n then t else tallyLate (t.addLate (key i t.counts.usize).toNat) (i + 1) n

def main (args : List String) : IO UInt32 := do
  let [version, size, n] := args | do
    IO.eprintln "usage: tally eager|late <size> <n>"
    return 2
  let start : Tally := ⟨⟨Array.replicate size.toNat! 0⟩, 0⟩
  let n := n.toNat!.toUInt64
  let t0 ← IO.monoNanosNow
  let t := if version == "eager" then tallyEager start 0 n else tallyLate start 0 n
  let sum := t.counts.foldl (fun s c => s + c.toUInt64) 0
  let t1 ← IO.monoNanosNow
  IO.println s!"items={n} distinct={t.distinct} sum={sum} ns_per_item={(t1 - t0).toFloat / n.toNat.toFloat}"
  return 0
