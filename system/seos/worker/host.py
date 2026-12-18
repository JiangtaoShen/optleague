"""Trusted side: starts sandboxes, scores what comes out. Runs on a compute node."""
import collections
import contextlib
import functools
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

from seos.classes import GAP_CAP, REGISTRY, TIERS, relative_gap

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "child.py")
STARTUP_S = 30.0
MEM_BYTES = 4 * 1024**3
MAX_MSG = 4 * 1024**2
HIDDEN = ("elkai", "_elkai", "pyvrp")                  # reference solvers, not for the entries
LOOKS = 200                                            # reports scored per run at most, evenly spread
MAX_INSTANCE = 2 * 1024**2                             # characters, for types defined by an agent
RULES_S = 10.0                                         # for one evaluation, while the algorithm uses the same core
RULES_ALONE_S = 0.5                                    # the same in the contract test
NONSENSE = ([], {}, 0, "", [0], [[]], [-1], [[0]])
SANDBOX = os.environ.get("SEOS_SANDBOX", "bwrap")      # "none" only for trusted code in local tests
PACKED = "#seos-packed-v1\n"                           # code with modules of its own: this line, then JSON {entry, modules}
MODULE_PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*){0,3}\.py")


class RunError(Exception):
    pass


def unpack(code):
    """(entry code, {path: module text}). Only well-formed paths are kept: the modules come from an agent."""
    if not code.startswith(PACKED):
        return code, {}
    try:
        d = json.loads(code[len(PACKED):])
        return str(d["entry"]), {p: str(t) for p, t in dict(d["modules"]).items() if isinstance(p, str) and MODULE_PATH.fullmatch(p)}
    except (ValueError, KeyError, TypeError) as e:
        raise RunError(f"packed code cannot be read: {e}")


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

    def __init__(self, code, life_s):
        self.box, self.news, self.marks, self.at = collections.deque(), threading.Condition(), (), 0.0
        self.dir = tempfile.mkdtemp(prefix="seos_")
        shutil.copy(CHILD, os.path.join(self.dir, "child.py"))
        code, modules = unpack(code)
        with open(os.path.join(self.dir, "entry.py"), "w", encoding="utf-8") as fh:
            fh.write(code)
        for rel, text in modules.items():                # importable by the entry from /work/modules
            path = os.path.join(self.dir, "modules", *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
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
                if n > MAX_MSG:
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

    def printed(self, limit=8000):
        """What the file printed: (the last `limit` characters, whether there was more)."""
        self.err.seek(0)
        text = self.err.read().decode(errors="replace")
        return text[-limit:], len(text) > limit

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


class OwnType:
    """A problem type that the problem side defined. Its rules are no more trusted than any other entry, so they run in
    a sandbox of their own. Inside the system every objective is minimised: one to be maximised changes its sign."""
    KIND = "solve"

    def __init__(self, spec, strict=False):
        self.rules, self.seconds, self.sign = spec["rules"], spec["seconds"], -1 if spec["objective"] == "maximize" else 1
        self.strict = strict                           # contract test: rules must be quick and repeatable

    def validate(self, inst):
        if not isinstance(inst, dict) or not inst:
            raise ValueError("generate() must return a dict")
        if len(json.dumps(inst, allow_nan=False)) > MAX_INSTANCE:
            raise ValueError(f"the instance is longer than {MAX_INSTANCE} characters")
        with self.referee(inst, 30):
            return inst

    def size(self, inst):
        return len(json.dumps(inst))

    def budget(self, inst, factor):
        return self.seconds * factor

    @contextlib.contextmanager
    def referee(self, inst, life_s):
        _, s = open_session(self.rules, life_s)
        try:
            s.send({"kind": "rules", "instance": inst})
            if s.recv(time.perf_counter() + 30) is None:
                raise RunError("check_instance() did not finish within 30 s")
            yield functools.partial(self._evaluate, s)
        finally:
            s.__exit__()

    def _evaluate(self, s, solution):
        answers = []
        for _ in range(2 if self.strict else 1):
            start = time.perf_counter()
            s.send({"solution": solution})
            m = s.recv(start + RULES_S)
            if m is None:
                raise RunError("evaluate() did not answer within 10 s")
            if self.strict and s.at - start > RULES_ALONE_S:
                raise RunError(f"evaluate() needs {s.at - start:.2f} s for one solution; {RULES_ALONE_S} s is the limit")
            answers.append(m)
        if answers[0] != answers[-1]:
            raise RunError("evaluate() does not give the same value twice")
        v = m.get("value")
        if m["type"] == "invalid":
            raise ValueError(v)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < math.inf:
            raise ValueError(f"evaluate() returned {str(v)[:40]}, not a number from 0 up")
        return self.sign * float(v)


def type_of(class_code, spec=None, strict=False):
    return OwnType(spec, strict) if spec else REGISTRY[class_code]


def referee(cls, inst, life_s):
    """Gives a function that returns the objective of a solution, or raises ValueError if it breaks a rule."""
    return cls.referee(inst, life_s) if isinstance(cls, OwnType) else contextlib.nullcontext(functools.partial(cls.evaluate, inst))


def open_session(code, life_s):
    s = Session(code, life_s)
    try:
        return s.__enter__(), s
    except RunError:
        s.__exit__()
        raise


def generate(code, class_code, seed, spec=None):
    _, s = open_session(code, 30)
    try:
        s.send({"kind": "generate", "seed": seed})
        m = s.recv(time.perf_counter() + 30)
        if m is None:
            raise RunError("generate() did not finish within 30 s")
        inst = m.get("value")
    finally:
        s.__exit__()
    return type_of(class_code, spec).validate(inst)


def reference(class_code, inst, tier, time_left=math.inf, spec=None, solver=None, strength=2.0):
    """The reference objective. A reference that was cut short would make every gap look small, so there is none then.
    In a type of its own the problem side must show what can be reached: its solver runs under the same rules, with
    `strength` times the algorithms' time, as the league set it for the type; so does a built-in solver that uses all its time."""
    cls = type_of(class_code, spec)
    if spec:
        factor = strength * TIERS[tier]
        if time_left < cls.budget(inst, factor):
            raise RunError("no time left for the reference")
        return play(solver, cls, inst, factor, 0)["objective"]
    needed = cls.reference_time(inst, TIERS[tier], strength)
    if cls.REFERENCE_USES_ALL_TIME and time_left < needed:
        raise RunError("no time left for the reference")
    return cls.reference(inst, min(time_left, needed))


def gaps(result, ref):
    return {g: GAP_CAP if result[o] is None else relative_gap(result[o], ref)
            for g, o in (("gap", "objective"), ("gap10", "objective10"), ("gap50", "objective50"))}


def bench(code, seconds):
    """A script an agent runs for itself: what main() returns and what it prints, within `seconds`."""
    _, s = open_session(code, seconds)
    start, value, note = time.perf_counter(), None, None
    try:
        s.send({"kind": "bench"})
        try:
            m = s.recv(start + seconds)
            if m is None:
                note = f"stopped at the time limit of {seconds:.0f} s"
            else:
                value = m.get("value")
        except RunError as e:
            note = str(e)
        used = time.perf_counter() - start
        printed, cut = s.printed()
    finally:
        s.__exit__()
    return {"value": value, "printed": printed, "cut": cut, "note": note, "time_s": used}


def play(code, cls, inst, factor, seed):
    """One run: objective after 10, 50 and 100 % of the budget, and the time used."""
    life = cls.budget(inst, factor)
    if cls.KIND == "online":
        _, s = open_session(code, life)
        try:
            return _online(s, cls, inst, factor, seed)
        finally:
            s.__exit__()
    with referee(cls, inst, life + 2 * STARTUP_S) as evaluate:
        _, s = open_session(code, life)
        try:
            return _solve(s, evaluate, cls, inst, factor, seed)
        finally:
            s.__exit__()


def _solve(s, evaluate, cls, inst, factor, seed):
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
        looked = time.perf_counter()
        try:
            obj = evaluate(m.get("value"))
        except (ValueError, TypeError, OverflowError) as e:
            bad, obj = str(e), math.inf
        except RunError as e:            # the rules failed, not the algorithm: what was scored before stands
            note, used = f"the rules could not score a report: {e}", min(limit, s.at - start)
            break
        if obj < best:
            best = obj
            trace.append((s.at - start, obj))
        now = time.perf_counter()                                # the algorithm needs this core: take a tenth of it at most
        time.sleep(max(0.0, min(max(limit / LOOKS, 9 * (now - looked)), end - now)))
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
