"""Trusted side: starts sandboxes, scores what comes out. Runs on a compute node."""
import json
import math
import os
import queue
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
MAX_MSG = 64 * 1024**2
MAX_REPORTS = 2000
SANDBOX = os.environ.get("SEOS_SANDBOX", "bwrap")      # "none" only for trusted code in local tests


class RunError(Exception):
    pass


def sandbox_command(workdir):
    py = sys.executable
    if SANDBOX == "none":
        return [py, "-I", os.path.join(workdir, "child.py"), os.path.join(workdir, "entry.py")]
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/bin", "/bin", "--ro-bind", os.environ["SEOS_ENV"], "/env",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", workdir, "/work",
           "--chdir", "/tmp", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin",
           "--setenv", "NUMBA_CACHE_DIR", "/tmp"]
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
        cmd += ["--setenv", v, "1"]
    return cmd + ["prlimit", f"--as={MEM_BYTES}", "--fsize=67108864", "--core=0",
                  "/env/bin/python3.12", "-I", "/work/child.py", "/work/entry.py"]


class Session:
    """One sandboxed process running one untrusted file."""

    def __init__(self, code):
        self.dir = tempfile.mkdtemp(prefix="seos_")
        shutil.copy(CHILD, os.path.join(self.dir, "child.py"))
        with open(os.path.join(self.dir, "entry.py"), "w", encoding="utf-8") as fh:
            fh.write(code)
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen(sandbox_command(self.dir), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.err)
        self.q = queue.Queue(maxsize=64)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while True:
                head = self.p.stdout.read(4)
                if len(head) < 4:
                    break
                n = struct.unpack(">I", head)[0]
                if n > MAX_MSG:
                    break
                self.q.put(json.loads(self.p.stdout.read(n)))
        except (ValueError, OSError):
            pass
        self.q.put({"type": "eof"})

    def send(self, msg):
        b = json.dumps(msg).encode()
        try:
            self.p.stdin.write(struct.pack(">I", len(b)) + b)
            self.p.stdin.flush()
        except OSError:
            raise RunError("process ended early: " + self.stderr_tail())

    def recv(self, deadline):
        """Next message, or None once the deadline has passed."""
        try:
            m = self.q.get(timeout=max(0.0, deadline - time.perf_counter()))
        except queue.Empty:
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
        self.p.kill()
        self.p.wait()
        for s in (self.p.stdin, self.p.stdout, self.err):
            try:
                s.close()
            except OSError:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


def open_session(code):
    s = Session(code)
    try:
        return s.__enter__(), s
    except RunError:
        s.__exit__()
        raise


def generate(code, class_code, seed):
    entered, s = open_session(code)
    try:
        s.send({"kind": "generate", "seed": seed})
        m = s.recv(time.perf_counter() + 30)
        if m is None:
            raise RunError("generate() did not finish within 30 s")
        inst = m.get("value")
    finally:
        s.__exit__()
    REGISTRY[class_code].validate(inst)
    return inst


def reference(class_code, inst, tier, time_left=math.inf):
    cls = REGISTRY[class_code]
    return cls.reference(inst, min(time_left, cls.reference_time(inst, TIERS[tier])))


def gaps(result, ref):
    """Black-box runs carry their score already; the others are measured against the reference."""
    if "gap" in result:
        return {}
    return {g: GAP_CAP if result[o] is None else relative_gap(result[o], ref)
            for g, o in (("gap", "objective"), ("gap10", "objective10"), ("gap50", "objective50"))}


def run(code, class_code, inst, tier, seed):
    """One run: objective after 10, 50 and 100 % of the budget, and the time used."""
    cls, factor = REGISTRY[class_code], TIERS[tier]
    entered, s = open_session(code)
    try:
        return {"solve": _solve, "online": _online, "blackbox": _blackbox}[cls.KIND](
            s, cls, inst, factor, seed)
    finally:
        s.__exit__()


def _solve(s, cls, inst, factor, seed):
    limit = cls.budget(inst, factor)
    s.send({"kind": "solve", "instance": inst, "budget_s": limit, "seed": seed})
    start = time.perf_counter()
    best, trace, bad, count, note = math.inf, [], None, 0, None
    while True:
        try:
            m = s.recv(start + limit)
        except RunError as e:            # a crash after a valid report keeps the reported solution
            note = str(e)
            break
        if m is None:
            note = "stopped at time limit"
            break
        if m["type"] == "done":
            break
        count += 1
        if count > MAX_REPORTS:
            note = f"more than {MAX_REPORTS} reports"
            break
        try:
            obj = cls.evaluate(inst, m.get("value"))
        except (ValueError, TypeError) as e:
            bad = str(e)
            continue
        if obj < best:
            best = obj
            trace.append((time.perf_counter() - start, obj))
    used = min(limit, time.perf_counter() - start)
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
        if m["type"] == "done":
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
