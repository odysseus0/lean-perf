# Measuring performance

Set up the measurement before you make anything faster, in any language. Each link is the one source to read when the rule isn't
enough. For a full setup to copy, see [this benchmark's protocol](https://github.com/odysseus0/lean-model-checker-perf/blob/main/docs/protocol.md).

**In short:** time decides and counts explain. Time old and new in turns. Race a program against itself to find your noise.
Publish only times taken after you stopped changing things.

## 1. Before the first change

- **Ask who waits for this.** Profile the whole job. If this part took no time at all, what would the user gain?
- **Take the workload from real use,** rare heavy cases included. Set some inputs aside, never tune on them, and report the
  result on those. Agents' gains [shrink on inputs they haven't seen](https://arxiv.org/abs/2612.47603).
- **Make every version prove that it did the same work,** by a proof or by equal output and counts.
- **Protect the clock.** A correct program can still cheat it: one GPU kernel scored 4709× by
  [moving work outside the timed window](http://yasp.ai/blog/reward-hacking-gpu-kernel-optimization-4709x-speedup). Time all the work, change
  the input on each run so that nothing can be cached, record peak memory, and keep the timer out of the optimizer's reach.

## 2. What to measure

| Measure | Use it to | Steady on a busy machine? | It misses |
|---|---|---|---|
| **Time** | decide | no | why |
| **Your own work counts** (states, probes) | compare algorithms | yes | the cost of each step |
| **Instructions** | screen small changes | yes | waiting, and waits that overlap |
| **Cache misses** | explain waiting | mostly | waits that overlap |
| **Cycles** | split working from waiting | no | why |

**Never accept or reject on instructions alone.** Batching the lookups in a Lean model checker raised instructions by 15% and
[cut time by 19%](https://github.com/odysseus0/lean-model-checker-perf/blob/main/results/epyc-zen5-vm/batching-2026-12-19T025001+0000.json), because the waits then overlapped.

For a service, measure slow percentiles at a fixed request rate. A load generator that waits for each reply
[hides the worst delays](https://www.scylladb.com/2021/04/22/on-coordinated-omission).

## 3. Is it good enough?

1. **Race the program against itself,** on each machine. The gap is your noise, and you can't claim a smaller gain.
2. **Slow it down by the smallest gain you care about.** If the setup misses that, add rounds, lengthen the input or find a quieter machine.
3. **Repeat whatever varies most,** usually the whole session, and give [an interval for the ratio](https://kar.kent.ac.uk/33611/45/p63-kaliber.pdf).
   Ten runs in one session tell you about that session only. Fix the number of rounds first, since
   [stopping as soon as the new version wins](https://www.evanmiller.org/how-not-to-run-an-ab-test.html) lets luck pass.
4. **Check the cause where it would show.** If a change is said to save cache misses, they must drop. Otherwise report the speedup and leave the
   cause open.
5. **Before you claim a few percent, vary the link order and the environment's size.** Moving code or the stack in memory
   [can do that much by itself](https://users.cs.northwestern.edu/~robby/courses/322-2013-spring/mytkowicz-wrong-data.pdf).

## 4. On a noisy virtual machine

- **Take turns:** every version once a round, in [a new random order each round](https://research.spec.org/icpe_proceedings/2017/proceedings/p287.pdf).
- **Compare ratios of medians.** Shared noise partly cancels. Not all of it does, since a busy neighbour slows some programs more than others.
- **Don't trust steal time.** It can't show a neighbour filling the shared cache or memory bus.
- **Keep controls:** unchanged programs whose quiet times you know, at least one as sensitive to noise as yours. Accept a session only if all of
  them are within 5% of those times. Fix that rule first, and never let it look at the new program. Keep rejected sessions, with the reason.
- **If no session passes, rent a whole machine for an hour.** Repeating doesn't remove a disturbance that lasts.

## 5. What the hardware must offer

Try `perf stat -e instructions,cycles,cache-misses true`. `<not supported>` means that the counters are hidden.

| To learn | You need | Where |
|---|---|---|
| Instructions, misses | basic counters | many virtual machines. Cachegrind simulates them anywhere |
| [Where the cycles go](https://doi.org/10.1109/ISPASS.2014.6844459) | top-down counters: Intel, or AMD from Zen 4 | a virtual machine that passes them on |
| Which load waits | sampling: PEBS on Intel, IBS on AMD | a whole machine for AMD, since [KVM guests don't get IBS](https://docs.amd.com/api/khub/documents/nveV2jevKcum4LePBqpt3w/content) |
| Times to publish | no neighbours | a whole machine |

- **Ask for no more events at once than there are counters,** or `perf` estimates. Every event should be live 100% of the run.
- **Record the real chip.** Results hold for that kind only, and a virtual machine can report the wrong one.
- **On a Mac,** Instruments shows [where the cycles go](https://developer.apple.com/documentation/xcode/addressing-cpu-bottlenecks), but you can't pin a
  program to a core. Use it to find causes.

## 6. When an agent does the climbing

1. **Screen by counts,** and drop a change only when they also explain why it can't help.
2. **Accept by time,** in turns with the current best, when the gain beats your noise and its interval leaves out zero.
3. **Time the winner again in new sessions,** on the inputs set aside. The best of many tries looks better than it is, and
   [only runs taken after the search stops](https://arxiv.org/pdf/2612.36359) are free of that.
4. **Take each part out** and drop what doesn't pay. Parts can cover for each other, so also time the version without all the dropped ones.
5. **Never show the agent its scores on the inputs set aside.** Log what was rejected.
6. **Before you stop,** say where the remaining time goes, how far the program is from a lower bound you wrote, and which other design you
   ruled out and why. No tool can say that a program is as fast as it can be.
