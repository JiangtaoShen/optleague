"""Trusted side: starts sandboxes, scores what comes out. Runs on a compute node."""
import collections
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

from seos.classes import GAP_CAP, REGISTRY, TIERS, relative_gap

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "child.py")
STARTUP_S = 30.0
MEM_BYTES = 4 * 1024**3
MAX_MSG = {"blackbox": 64 * 1024**2}                   # batches of points are large; all other messages are not
HIDDEN = ("elkai", "_elkai", "pyvrp", "ioh")           # reference solvers and benchmark code, not for the entries
LOOKS = 200                                            # reports scored per run at most, evenly spread
SANDBOX = os.environ.get("SEOS_SANDBOX", "bwrap")      # "none" only for trusted code in local tests


class RunError(Exception):
    pass


def sandbox_command(workdir, rules=None):
    py = sys.executable
    if SANDBOX == "none":
        return [py, "-I", os.path.join(workdir, "child.py"), os.path.join(workdir, "entry.py")]
    cmd = ["bwrap", "--seccomp", str(rules), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/bin", "/bin", "--ro-bind", os.environ["SEOS_ENV"], "/env",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", workdir, "/work",
           "--chdir", "/tmp", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin",
           "--setenv", "NUMBA_CACHE_DIR", "/tmp"] + hide_packages()
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        cmd += ["--setenv", v, "1"]
    return cmd + ["prlimit", f"--as={MEM_BYTES}", "--fsize=67108864", "--core=0",
                  "/env/bin/python3.12", "-I", "/work/child.py", "/work/entry.py"]


def hide_packages():
    """Sandbox options that put something empty over the packages only the trusted side may use."""
    site, out = os.path.join(os.environ["SEOS_ENV"], "lib/python3.12/site-packages"), []
    for name in sorted(os.listdir(site)):
        if name.lower().startswith(HIDDEN):
            target = f"/env/lib/python3.12/site-packages/{name}"
            out += ["--tmpfs", target, "--remount-ro", target] if os.path.isdir(os.path.join(site, name)) \
                else ["--ro-bind", "/dev/null", target]
    return out


def syscall_filter():
    """BPF program for bwrap: an entry gets no second process and cannot leave its CPU core. Threads are allowed."""
    load, equal, at_least, any_bit, answer = 0x20, 0x15, 0x35, 0x45, 0x06
    lines = [(load, None, None, 4), (equal, None, "kill", 0xC000003E),                # x86-64 only
             (load, None, None, 0), (at_least, "kill", None, 0x40000000),             # number of the system call
             (equal, "refuse", None, 203), (equal, "refuse", None, 57), (equal, "refuse", None, 58),    # setaffinity, fork, vfork
             (equal, "unknown", None, 435), (equal, None, "allow", 56),               # clone3: glibc falls back to clone
             (load, None, None, 16), (any_bit, "allow", "refuse", 0x10000)]           # clone for a thread only
    ends = {"allow": 0x7FFF0000, "refuse": 0x50001, "unknown": 0x50026, "kill": 0x80000000}
    at = {name: len(lines) + i for i, name in enumerate(ends)}
    jump = lambda i, name: at[name] - i - 1 if name else 0
    return b"".join([struct.pack("<HBBI", op, jump(i, yes), jump(i, no), k) for i, (op, yes, no, k) in enumerate(lines)]
                    + [struct.pack("<HBBI", answer, 0, 0, k) for k in ends.values()])


class Session:
    """One sandboxed process running one untrusted file. It is killed after life_s, whatever the host waits for."""

    def __init__(self, code, life_s, max_msg=4 * 1024**2):
        self.max_msg, self.box, self.news, self.marks, self.at = max_msg, collections.deque(), threading.Condition(), (), 0.0
        self.dir = tempfile.mkdtemp(prefix="seos_")
        shutil.copy(CHILD, os.path.join(self.dir, "child.py"))
        with open(os.path.join(self.dir, "entry.py"), "w", encoding="utf-8") as fh:
            fh.write(code)
        self.err = tempfile.TemporaryFile()
        rules = []
        if SANDBOX != "none":
            end, start = os.pipe()
            os.write(start, syscall_filter())
            os.close(start)
            rules = [end]
        self.p = subprocess.Popen(sandbox_command(self.dir, *rules), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, pass_fds=rules)
        for fd in rules:
            os.close(fd)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.watchdog = threading.Timer(STARTUP_S + life_s + 30, self.p.kill)
        self.watchdog.daemon = True
        self.watchdog.start()

    def _read(self):
        try:
            while len(self.box) < 64:
                head = self.p.stdout.read(4)
                if len(head) < 4:
                    break
                n = struct.unpack(">I", head)[0]
                if n > self.max_msg:
                    break
                self._deliver(json.loads(self.p.stdout.read(n)))
        except (ValueError, OSError, RecursionError):
            pass
        self._deliver({"type": "eof"})

    def _deliver(self, m):
        """Stamps a message with its time. Of a burst of reports only the last one is kept, separately before and after
        each mark, so that an algorithm neither loses a good solution nor buys time by reporting often."""
        now, report = time.perf_counter(), isinstance(m, dict) and m.get("type") == "report"
        with self.news:
            phase = report and sum(now > x for x in self.marks)
            if report and self.marks and phase == len(self.marks):
                return                                           # after the time limit
            if report and self.box and self.box[-1][1] is not False and self.box[-1][1] == phase:
                self.box.pop()
            self.box.append((now, phase, m))
            self.news.notify()

    def send(self, msg):
        b = json.dumps(msg).encode()
        try:
            self.p.stdin.write(struct.pack(">I", len(b)) + b)
            self.p.stdin.flush()
        except OSError:
            raise RunError("process ended early: " + self.stderr_tail())

    def recv(self, deadline):
        """Next message that came before the deadline, or None. self.at is the time it came."""
        with self.news:
            while not self.box:
                left = deadline - time.perf_counter()
                if left <= 0:
                    return None
                self.news.wait(left)
            self.at, _, m = self.box.popleft()
        if self.at > deadline:
            return None
        if not isinstance(m, dict):
            raise RunError("malformed message")
        if m.get("type") == "error":
            raise RunError(str(m.get("value"))[-1500:])
        if m.get("type") == "eof":
            raise RunError("process ended early: " + self.stderr_tail())
        return m

    def stderr_tail(self):
        self.err.seek(0)
        return self.err.read()[-600:].decode(errors="replace")

    def __enter__(self):
        m = self.recv(time.perf_counter() + STARTUP_S)
        if m is None or m.get("type") != "ready":
            self.__exit__()
            raise RunError("import did not finish within 30 s")
        return self

    def __exit__(self, *_):
        self.watchdog.cancel()
        self.p.kill()
        self.p.wait()
        self.reader.join(5)
        for s in (self.p.stdin, self.p.stdout, self.err):
            try:
                s.close()
            except OSError:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


def open_session(code, life_s, **options):
    s = Session(code, life_s, **options)
    try:
        return s.__enter__(), s
    except RunError:
        s.__exit__()
        raise


def generate(code, class_code, seed):
    entered, s = open_session(code, 30)
    try:
        s.send({"kind": "generate", "seed": seed})
        m = s.recv(time.perf_counter() + 30)
        if m is None:
            raise RunError("generate() did not finish within 30 s")
        inst = m.get("value")
    finally:
        s.__exit__()
    return REGISTRY[class_code].validate(inst)


def reference(class_code, inst, tier, time_left=math.inf):
    """The reference objective. A reference that was cut short would make every gap look small, so there is none then."""
    cls = REGISTRY[class_code]
    needed = cls.reference_time(inst, TIERS[tier])
    if cls.REFERENCE_USES_ALL_TIME and time_left < needed:
        raise RunError("no time left for the reference")
    return cls.reference(inst, min(time_left, needed))


def gaps(result, ref):
    """Black-box runs carry their score already; the others are measured against the reference."""
    if "gap" in result:
        return {}
    return {g: GAP_CAP if result[o] is None else relative_gap(result[o], ref)
            for g, o in (("gap", "objective"), ("gap10", "objective10"), ("gap50", "objective50"))}


def run(code, class_code, inst, tier, seed):
    """One run: objective after 10, 50 and 100 % of the budget, and the time used."""
    cls, factor = REGISTRY[class_code], TIERS[tier]
    life = (cls.wall_limit if cls.KIND == "blackbox" else cls.budget)(inst, factor)
    entered, s = open_session(code, life, **({"max_msg": MAX_MSG[cls.KIND]} if cls.KIND in MAX_MSG else {}))
    try:
        return {"solve": _solve, "online": _online, "blackbox": _blackbox}[cls.KIND](
            s, cls, inst, factor, seed)
    finally:
        s.__exit__()


def _solve(s, cls, inst, factor, seed):
    limit = cls.budget(inst, factor)
    s.send({"kind": "solve", "instance": inst, "budget_s": limit, "seed": seed})
    start = time.perf_counter()
    end = start + limit
    s.marks = (start + 0.1 * limit, start + 0.5 * limit, end)
    best, trace, bad, note, used = math.inf, [], None, None, limit
    while True:
        try:
            m = s.recv(end)
        except RunError as e:            # a crash after a valid report keeps the reported solution
            note, used = str(e), min(limit, s.at - start)
            break
        if m is None:
            note = "stopped at time limit"
            break
        if m.get("type") == "done":
            used = s.at - start
            break
        try:
            obj = cls.evaluate(inst, m.get("value"))
        except (ValueError, TypeError, OverflowError) as e:
            bad, obj = str(e), math.inf
        if obj < best:
            best = obj
            trace.append((s.at - start, obj))
        time.sleep(max(0.0, min(limit / LOOKS, end - time.perf_counter())))      # the algorithm needs this core
    if not trace:
        raise RunError("no feasible solution: " + (bad or note or "nothing returned"))

    def at(frac):
        v = [o for t, o in trace if t <= frac * limit]
        return v[-1] if v else None
    return {"objective": best, "objective10": at(0.1), "objective50": at(0.5), "time_s": used, "note": note}


def _online(s, cls, inst, factor, seed):
    cap, limit = int(inst["capacity"]), cls.budget(inst, factor)
    s.send({"kind": "online", "capacity": cap, "seed": seed})
    start, bins = time.perf_counter(), []
    for item in map(int, inst["items"]):
        s.send({"item": item})
        m = s.recv(start + limit)
        if m is None:
            raise RunError("time limit reached before all items were placed")
        b = m.get("value")
        if not isinstance(b, int):
            raise RunError("place() must return an int")
        if b < 0:
            bins.append(cap - item)
        elif b >= len(bins) or bins[b] < item:
            raise RunError(f"item of size {item} does not fit in bin {b}")
        else:
            bins[b] -= item
    n = float(len(bins))
    return {"objective": n, "objective10": n, "objective50": n, "time_s": time.perf_counter() - start, "note": None}


def _blackbox(s, cls, inst, factor, seed):
    problem, optimum = cls.build(inst)
    total, dim = cls.budget(inst, factor), int(inst["dim"])
    s.send({"kind": "blackbox", "dim": dim, "lb": -5.0, "ub": 5.0, "budget": total, "seed": seed})
    start = time.perf_counter()
    deadline, best, used, marks, note = start + cls.wall_limit(inst, factor), math.inf, 0, {}, None
    while used < total:
        try:
            m = s.recv(deadline)
        except RunError as e:
            if not used:
                raise
            note = str(e)
            break
        if m is None:
            note = "stopped at wall-clock limit"
            break
        if m.get("type") == "done":
            break
        x = np.asarray(m.get("value"), dtype=float)
        if x.ndim != 2 or x.shape[1] != dim or not np.all(np.isfinite(x)):
            raise RunError("f() needs finite points of shape (dim,) or (m, dim)")
        x = x[:total - used]
        inside = np.all(np.abs(x) <= 5.0, axis=1)
        y = np.array([float(problem(list(p))) for p in x])
        for yi, ok in zip(y, inside):        # points outside the box are evaluated but do not score
            used += 1
            if ok:
                best = min(best, yi)
            for frac in (0.1, 0.5):
                if frac not in marks and used >= frac * total:
                    marks[frac] = best
        if used < total:
            s.send({"y": y.tolist()})
    if not used:
        raise RunError("f() was never called")
    return {"gap": cls.score(best, optimum), "gap10": cls.score(marks.get(0.1, best), optimum),
            "gap50": cls.score(marks.get(0.5, best), optimum), "objective": float(best),
            "time_s": time.perf_counter() - start, "note": note}
