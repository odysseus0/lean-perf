/-! Pairs of loops, one with a cost and one without. `Costs.ir` is their compiler IR. -/

structure Tally where
  counts : ByteArray
  distinct : Nat

@[inline] def early (t : Tally) (k : Nat) : Tally :=
  let old := t.counts.get! k
  let counts := t.counts.set! k (old + 1)
  if old == 0 then { counts, distinct := t.distinct + 1 }
  else if old < 255 then { t with counts }
  else t

@[inline] def late (t : Tally) (k : Nat) : Tally :=
  let old := t.counts.get! k
  if old == 255 then t
  else
    let counts := t.counts.set! k (old + 1)
    if old == 0 then { counts, distinct := t.distinct + 1 } else { t with counts }

partial def copies (t : Tally) (i n : USize) : Tally :=
  if i == n then t else copies (early t i.toNat) (i + 1) n

partial def inPlace (t : Tally) (i n : USize) : Tally :=
  if i == n then t else inPlace (late t i.toNat) (i + 1) n

partial def boxes (a : Array UInt64) (i n : UInt64) : Array UInt64 :=
  if i == n then a else boxes (a.push i) (i + 1) n

partial def unboxed (a : ByteArray) (i n : UInt64) : ByteArray :=
  if i == n then a else unboxed (a.push i.toUInt8) (i + 1) n

partial def indirect (f : UInt64 → UInt64) (acc i n : UInt64) : UInt64 :=
  if i == n then acc else indirect f (f acc) (i + 1) n

partial def direct (acc i n : UInt64) : UInt64 :=
  if i == n then acc else direct (acc * 31) (i + 1) n

partial def tuples (p : UInt64 × UInt64) (i n : UInt64) : UInt64 × UInt64 :=
  if i == n then p else tuples (p.2, p.1 + p.2) (i + 1) n

partial def bigNumbers (acc i n : Nat) : Nat :=
  if i == n then acc else bigNumbers (acc + i) (i + 1) n

@[noinline, export costs_read_owned] def readOwned (t : ByteArray) (i : USize) : UInt64 :=
  if h : i.toNat < t.size then (t.uget i h).toUInt64 else 0

@[noinline] def readBorrowed (t : @& ByteArray) (i : USize) : UInt64 :=
  if h : i.toNat < t.size then (t.uget i h).toUInt64 else 0

partial def counted (t : ByteArray) (acc : UInt64) (i n : USize) : UInt64 :=
  if i == n then acc else counted t (acc + readOwned t i) (i + 1) n

partial def uncounted (t : @& ByteArray) (acc : UInt64) (i n : USize) : UInt64 :=
  if i == n then acc else uncounted t (acc + readBorrowed t i) (i + 1) n
