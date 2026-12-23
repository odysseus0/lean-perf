"""The runexec worker: one RunExecutor, fed JSON lines on stdin.

Imports only BenchExec and the parsers, so the process has no threads when
RunExecutor clones its child.
"""

import json
import os
import sys
from dataclasses import asdict

from benchexec import container
from benchexec.runexecutor import RunExecutor

from lean_perf.execute import runexec_once


def main() -> None:
    executor = RunExecutor(
        use_namespaces=True,
        dir_modes={
            "/": container.DIR_READ_ONLY,
            "/home": container.DIR_HIDDEN,
            "/run": container.DIR_HIDDEN,
            "/tmp": container.DIR_HIDDEN,
            os.getcwd(): container.DIR_READ_ONLY,
        },
        container_system_config=True,
        container_tmpfs=True,
    )
    for line in sys.stdin:
        r = json.loads(line)
        out = runexec_once(executor, r["argv"], r["cores"], r["env"], r["events"])
        print(json.dumps(asdict(out)), flush=True)


if __name__ == "__main__":
    main()
