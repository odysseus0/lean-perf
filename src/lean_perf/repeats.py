"""Runs inside gdb: how many different arguments do a function's calls get?

For each function it lets half of the calls pass, or SKIP of them, then reads
the arguments of the next CALLS, where it is called and not where it starts: a loop may jump back
to the start with its arguments in other places. An object counts by its content; one
larger than LIMIT bytes counts by its address and start, so two calls that
differ only deep inside it look the same, and the function is marked `partly`.
"""

import hashlib
import json
import os
import signal
import struct
import threading
import time

import gdb  # ty: ignore[import-not-found]

CALLS = 2000
SKIP = 20000
SECONDS = 20
LIMIT = 4096
CLOSURE, ARRAY, SCALARS, STRING, BIGNUM = 245, 246, 248, 249, 250


def content(address, budget, seen):
    """The bytes that tell a Lean object from another; `seen` notes what was cut short."""
    if address & 1 or address == 0:
        return struct.pack("<Q", address)

    def memory(at, size):
        return bytes(gdb.selected_inferior().read_memory(at, size)) if size > 0 else b""

    if budget[0] <= 0:
        seen["partly"] = True
        return struct.pack("<Q", address)
    _, size, other, tag = struct.unpack("<iHBB", memory(address, 8))
    out = bytes([tag, other])
    if tag < CLOSURE:
        budget[0] -= size or 8
        fields = struct.unpack(f"<{other}Q", memory(address + 8, 8 * other))
        scalars = memory(address + 8 + 8 * other, max(size - 8 - 8 * other, 0))
        return out + scalars + b"".join(content(f, budget, seen) for f in fields)
    if tag == ARRAY:
        (n,) = struct.unpack("<Q", memory(address + 8, 8))
        read = min(n, LIMIT // 8)
        cells = struct.unpack(f"<{read}Q", memory(address + 24, 8 * read))
        budget[0] -= 8 * read
        out += struct.pack("<Q", n) + b"".join(content(c, budget, seen) for c in cells)
        if read == n:
            return out
    if tag in (SCALARS, STRING):
        (n,) = struct.unpack("<Q", memory(address + 8, 8))
        n *= max(other, 1)
        read = min(n, LIMIT)
        budget[0] -= read
        out += struct.pack("<Q", n) + memory(address + (24 if tag == SCALARS else 32), read)
        if read == n:
            return out
    seen["partly"] = True
    return out + struct.pack("<Q", address)


def arguments(frame, types, jump):
    """What a call is about to pass, by the C calling convention.

    Debug information often says that an argument is lost when it isn't. Before
    a jump into the function, the stack holds the return address already.
    """
    arm = "aarch64" in frame.architecture().name()
    whole = [f"x{i}" for i in range(8)] if arm else ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]
    float_register = "d{}" if arm else "xmm{}"
    stack = int(frame.read_register("sp")) + (8 if jump and not arm else 0)
    floats = 0
    for kind in types:
        pointer = kind.code == gdb.TYPE_CODE_PTR
        if kind.code == gdb.TYPE_CODE_FLT and floats < 8:
            register = frame.read_register(float_register.format(floats))
            floats += 1
            value = int(register["u"] if arm else register["v2_int64"][0])
        elif whole:
            value = int(frame.read_register(whole.pop(0)))
        else:
            (value,) = struct.unpack("<Q", bytes(gdb.selected_inferior().read_memory(stack, 8)))
            stack += 8
        size = 8 if pointer else min(kind.sizeof, 8)
        yield pointer, value & ((1 << (8 * size)) - 1)


class Function:
    def __init__(self, name):
        signature = gdb.parse_and_eval(f"'{name}'").type.strip_typedefs()
        self.types = [f.type.strip_typedefs() for f in signature.fields()]
        self.seen = {"calls": 0, "different": 0, "partly": False}
        self.inputs = set()


class Site(gdb.Breakpoint):
    def __init__(self, function, address, calls):
        super().__init__(f"*{address}", internal=True)
        self.silent = True
        self.function = function
        self.ignore_count = min(calls // 2, SKIP)
        text = gdb.selected_inferior().architecture().disassemble(address)[0]["asm"]
        self.jump = text.startswith(("j", "b "))

    def stop(self):
        f = self.function
        if f.seen["calls"] >= CALLS:
            self.enabled = False
            return False
        digest = hashlib.blake2b(digest_size=16)
        for pointer, value in arguments(gdb.newest_frame(), f.types, self.jump):
            digest.update(content(value, [LIMIT], f.seen) if pointer else struct.pack("<Q", value))
            digest.update(b"|")
        f.inputs.add(digest.digest())
        f.seen["calls"] += 1
        f.seen["different"] = len(f.inputs)
        return False


def interrupt_after(seconds, number):
    def send():
        time.sleep(seconds)
        pid = gdb.selected_inferior().pid
        if pid:
            os.kill(pid, number)

    threading.Thread(target=send, daemon=True).start()


def main():
    ask = json.loads(os.environ["LEAN_PERF_ASK"])
    for setting in ("pagination off", "confirm off", "breakpoint pending off"):
        gdb.execute(f"set {setting}")
    gdb.execute("handle SIGINT stop nopass", to_string=True)
    gdb.execute("tbreak main", to_string=True)
    gdb.execute(f"run {gdb.parameter('args')} > /dev/null", to_string=True)
    moved = int(gdb.parse_and_eval("(unsigned long)&main")) - ask["main"]
    watched = {}
    if gdb.selected_inferior().pid:
        for name, sites in ask["functions"].items():
            watched[name] = Function(name)
            for address, calls in sites:
                Site(watched[name], address + moved, calls)
        interrupt_after(SECONDS, signal.SIGINT)
        said = gdb.execute("continue", to_string=True)
        if "Python Exception" in said:
            raise SystemExit(said)
        if gdb.selected_inferior().pid:
            gdb.execute("kill", to_string=True)
    with open(ask["out"], "w") as f:
        json.dump({name: f.seen for name, f in watched.items()}, f)


main()
