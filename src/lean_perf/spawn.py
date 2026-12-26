"""Start one command from a small process, and report its wall time, CPU time and peak memory.

Linux carries a process's peak memory over from whatever started it, and a
process that has loaded NumPy and SciPy is larger than most Lean programs. So
this file runs as a script of its own and imports only what it needs. It still
hides anything smaller than itself, so it reports its own peak as `floor`.
`measure` in execute.py is its caller.
"""

import json
import os
import resource
import signal
import sys
import time


def main() -> None:
    report, seconds, *argv = sys.argv[1:]
    out = int(report)
    os.set_inheritable(out, False)
    late = False
    pid = 0

    def stop(_signal: int, _frame: object) -> None:
        nonlocal late
        late = True
        if pid:
            os.kill(pid, signal.SIGKILL)

    signal.signal(signal.SIGALRM, stop)
    start = time.perf_counter_ns()
    try:
        pid = os.posix_spawnp(argv[0], argv, os.environ)
    except OSError as e:
        os.write(out, json.dumps({"error": e.strerror}).encode())
        return
    if float(seconds) > 0:
        signal.setitimer(signal.ITIMER_REAL, float(seconds))
    _, status, used = os.wait4(pid, 0)
    wall = time.perf_counter_ns() - start
    signal.setitimer(signal.ITIMER_REAL, 0)
    unit = 1 if sys.platform == "darwin" else 1024
    result = {
        "exitcode": os.waitstatus_to_exitcode(status),
        "late": late,
        "walltime": wall / 1e9,
        "cputime": used.ru_utime + used.ru_stime,
        "memory": used.ru_maxrss * unit,
        "floor": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit,
    }
    os.write(out, json.dumps(result).encode())


if __name__ == "__main__":
    main()
