"""Fixed instances and strong references.

Every problem gets, when it is admitted, a fixed set of instances in three pools: score (the matches draw from it),
trial (the generators' trials) and holdout (never in any feedback; for the state of the type and for the evaluation).
Their seeds stay in world/system/, which no agent can read, and feedback names an instance only by pool and index.

The reference of an instance is what the problem's own solver reaches in a long run, several times over with other
solver seeds, on the cluster in the background while the rounds go on (a built-in type without a solver of the problem
side runs its outside solver). Runs still improving in their second half are run once more for longer. The problem's
solver is also run once with the algorithms' time (short), for the interval check:

  gain = mean over instances of (short - long) / |long|
  least_gain <= gain        the solver gains from more time: it searches, so the reference is more than a quick answer
  gain <= short_within      a short run comes close: the gap the algorithms leave is about method, not only about time

The known best of an instance is the lowest objective seen on it: the long runs, the short one and every algorithm's
run. Every objective is minimised inside the system. world/system/references/<problem>.json holds all of it.
"""
import json
import logging
import math
import pathlib
import secrets
import threading

from .files import write

log = logging.getLogger("seos")
POOLS = ("score", "trial", "holdout")
SEED_BELOW = 2**31


FAILED_TRIES = 2          # a run the solver failed this often (per seed) is not asked for again
LOST_TRIES = 3            # an instance whose runs were lost this often with their job (time out, node, memory) is given up


def key(pool, index):
    return f"{pool}/{index}"


def new_pools(sizes):
    """{pool: [seeds]}, all different."""
    rng, seen, out = secrets.SystemRandom(), set(), {}
    for pool in POOLS:
        out[pool] = []
        while len(out[pool]) < sizes[pool]:
            s = rng.randrange(SEED_BELOW)
            if s not in seen:
                seen.add(s)
                out[pool].append(s)
    return out


def improving(run, threshold):
    """Whether a long run was still finding better solutions in its second half."""
    half, end = run.get("objective50"), run["objective"]
    return half is not None and (half - end) / max(abs(end), 1e-12) > threshold


class Book:
    def __init__(self, root):
        self.root = pathlib.Path(root)
        self._cache = {}
        self.lock = threading.RLock()                        # trials of the two sides note runs at the same time

    def _path(self, p):
        return self.root / f"{p}.json"

    def get(self, p):
        if p not in self._cache:
            f = self._path(p)
            self._cache[p] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        return self._cache[p]

    def save(self, p):
        with self.lock:
            write(self._path(p), json.dumps(self._cache[p], indent=1, sort_keys=True))

    def problems(self):
        return sorted(f.stem for f in self.root.glob("*.json"))

    def add(self, p, t, sizes):
        """A newly admitted problem: its pools, fixed from now on."""
        if self.get(p) is None:
            self._cache[p] = {"problem": p, "round": t, "pools": new_pools(sizes), "short": {}, "long": {}, "best": {},
                              "hashes": {}, "jobs": [], "checks": {}}
            self.save(p)
        return self._cache[p]

    def instances(self, p, pools=POOLS):
        """[(key, seed)] of the problem's instances in these pools."""
        b = self.get(p)
        return [(key(pool, i), s) for pool in pools for i, s in enumerate(b["pools"][pool])]

    def seed(self, p, k):
        pool, i = k.split("/")
        return self.get(p)["pools"][pool][int(i)]

    # ---------- what is known ----------
    def _better(self, b, k, objective, source, t):
        found = b.setdefault("found", {}).setdefault(k, {})        # the best of each source, so that one can be taken back
        if source not in found or objective < found[source]["objective"]:
            found[source] = {"objective": objective, "round": t}
        old = b["best"].get(k)
        if old is None or objective < old["objective"]:
            b["best"][k] = {"objective": objective, "source": source, "round": t}
            return True
        return False

    def drop(self, sources):
        """Takes back the solutions of entries judged illegitimate: the best known of each instance is what remains.
        Returns the problems whose best known moved."""
        moved = set()
        for p in self.problems():
            b = self.get(p)
            for k, found in b.get("found", {}).items():
                if any(x in found for x in sources):
                    for x in sources:
                        found.pop(x, None)
                    rest = min(found.items(), key=lambda x: x[1]["objective"], default=None)
                    b["best"].pop(k, None)
                    if rest:
                        b["best"][k] = {"objective": rest[1]["objective"], "source": rest[0], "round": rest[1]["round"]}
                    moved.add(p)
            if p in moved:
                self.save(p)
        return moved

    def note_reference(self, job, rows, t):
        """The runs of a finished reference job, once. A run the solver failed counts towards FAILED_TRIES of its stage
        (short, long, extend); runs lost with their job count once per instance towards LOST_TRIES."""
        touched, lost = set(), set()
        for r in rows:
            b = self.get(r["problem"])
            if b is None or job in b["jobs"] or r.get("pool_key") not in dict(self.instances(r["problem"])) \
                    or r.get("seed", self.seed(r["problem"], r["pool_key"])) != self.seed(r["problem"], r["pool_key"]):   # a replay
                continue
            touched.add(r["problem"])
            k = r["pool_key"]
            if r.get("status") != "ok":
                f = b.setdefault("failed", {}).setdefault(k, {})
                if r.get("status") == "failed":           # the solver's or the generator's fault
                    stage = r.get("stage", r["kind"])
                    f[stage] = f.get(stage, 0) + 1
                elif (r["problem"], k) not in lost:
                    lost.add((r["problem"], k))
                    f["lost"] = f.get("lost", 0) + 1
                continue
            b["hashes"][k] = r["instance_hash"]
            if r.get("bound"):                           # a lower bound: shown, never the best known
                b.setdefault("bounds", {})[k] = r["objective"]
                b["long"].setdefault(k, {"objective": math.inf, "runs": []})
                b["long"][k]["runs"].append({"seconds": r["seconds"], "solver_seed": r["solver_seed"], "objective": None, "objective50": None})
                continue
            if r["kind"] == "short":
                b["short"][k] = r["objective"]
            else:
                b["long"].setdefault(k, {"objective": math.inf, "runs": []})
                b["long"][k]["runs"].append({x: r[x] for x in ("seconds", "solver_seed", "objective", "objective50")})
                b["long"][k]["objective"] = min(b["long"][k]["objective"], r["objective"])
            self._better(b, k, r["objective"], "reference" if r["kind"] == "long" else "short", t)
        for p in touched:
            self.get(p)["jobs"].append(job)
            self.save(p)
        return touched

    def note_runs(self, rows):
        """Runs of algorithms on pool instances (rows with problem, pool_key, status, objective, algorithm, round):
        better solutions raise the bar. Returns the problems whose best known moved."""
        with self.lock:
            return self._note_runs(rows)

    def _note_runs(self, rows):
        moved = set()
        for r in rows:
            b = self.get(r["problem"]) if r.get("pool_key") else None
            if b is not None and r.get("instance_hash") and b["hashes"].get(r["pool_key"], r["instance_hash"]) != r["instance_hash"]:
                log.warning("%s %s: the instance differs from the reference's; not taken as best", r["problem"], r["pool_key"])
                continue
            if b is not None and r["status"] == "ok" and self._better(b, r["pool_key"], r["objective"], r["algorithm"], r["round"]):
                moved.add(r["problem"])
        for p in moved:
            self.save(p)
        return moved

    def best(self, p, k):
        b = self.get(p)
        x = b and b["best"].get(k)
        return x["objective"] if x else None

    def best_by_hash(self):
        """{instance_hash: best known objective} over all problems, for the dashboard."""
        out = {}
        for p in self.problems():
            b = self.get(p)
            for k, h in b["hashes"].items():
                if k in b["best"]:
                    out[h] = min(out.get(h, math.inf), b["best"][k]["objective"])
        return out

    # ---------- what is still to run ----------
    def given_up(self, p, k, cfg, stage):
        """Whether the runs of a stage on an instance are no longer asked for."""
        f, c = self.get(p).get("failed", {}).get(k, {}), cfg["references"]
        most = {"short": FAILED_TRIES, "long": FAILED_TRIES * c["seeds"], "extend": FAILED_TRIES * c["extend_seeds"]}[stage]
        return f.get("lost", 0) >= LOST_TRIES or f.get(stage, 0) >= most

    def pending(self, p, cfg, has_solver):
        """The runs a problem still needs: the short run (where it has a solver of its own), the first long runs, and
        longer ones for instances whose runs were still improving."""
        b, c, tasks = self.get(p), cfg["references"], []
        for k, seed in self.instances(p):
            base = {"key": f"{p}|{k}", "problem": p, "pool_key": k, "seed": seed}
            if has_solver and k not in b["short"] and not self.given_up(p, k, cfg, "short"):
                tasks.append(base | {"kind": "short", "stage": "short", "seconds": None, "solver_seed": 0})
            runs = b["long"].get(k, {}).get("runs", [])
            if not runs:
                if not self.given_up(p, k, cfg, "long"):
                    tasks += [base | {"kind": "long", "stage": "long", "seconds": 60 * c["minutes"], "solver_seed": i} for i in range(c["seeds"])]
            elif max(r["seconds"] for r in runs) < 60 * c["extend_minutes"] and not self.given_up(p, k, cfg, "extend") \
                    and any(r["objective"] is not None and improving(r, c["improving"]) for r in runs):
                tasks += [base | {"kind": "long", "stage": "extend", "seconds": 60 * c["extend_minutes"], "solver_seed": 100 + i}
                          for i in range(c["extend_seeds"])]
        return tasks

    def complete(self, p):
        """Whether every instance has a long reference."""
        b = self.get(p)
        return all(k in b["long"] for k, _ in self.instances(p))

    # ---------- checks ----------
    def interval(self, p, cfg, has_solver=True):
        """The interval check, once every instance has its short run and a long run or has been given up; None until then
        and for a problem without a solver of its own. It needs both on at least half of the instances."""
        b, c = self.get(p), cfg["references"]
        if not has_solver:
            return None
        keys = [k for k, _ in self.instances(p)]
        done = [k for k in keys if k in b["short"] and isinstance(b["long"].get(k, {}).get("objective"), (int, float))
                and math.isfinite(b["long"][k]["objective"])]
        if any(k not in done and not (self.given_up(p, k, cfg, "short") if k not in b["short"] else self.given_up(p, k, cfg, "long"))
               for k in keys):
            return None
        if len(done) < len(keys) / 2:
            b["checks"]["interval"] = {"gain": None, "passed": False,
                                       "reason": f"your solver gave no result on {len(keys) - len(done)} of the {len(keys)} instances"}
            self.save(p)
            return b["checks"]["interval"]
        gain = sum((b["short"][k] - b["long"][k]["objective"]) / max(abs(b["long"][k]["objective"]), 1e-12) for k in done) / len(done)
        if gain < c["least_gain"]:
            verdict = f"the solver gains {gain:.2%} from {c['minutes']} minutes over the algorithms' time: it must gain at least {c['least_gain']:.1%}, or the reference is no more than a quick answer"
        elif gain > c["short_within"]:
            verdict = f"with the algorithms' time the solver stays {gain:.1%} behind its long runs: at most {c['short_within']:.0%}, or the gap is about time rather than method"
        else:
            verdict = ""
        b["checks"]["interval"] = {"gain": gain, "passed": not verdict, "reason": verdict}
        self.save(p)
        return b["checks"]["interval"]


class Background:
    """Runs reference jobs while the rounds go on. A job is submitted, its handle written to <run>/references/<job>.handle.json,
    and a thread waits for it; its rows go to <run>/references/<job>.json, a record outside world/ like the archive, and are
    taken into the book by collect() at the start of a stage. A later process waits for the jobs a former one left
    (resume()), so a job outlives the process that submitted it. A job lost as a whole gives rows of status "lost"."""
    waiting = set()                                          # jobs some thread of this process waits for

    def __init__(self, jobs, results, cfg):
        """jobs: submit(job, bundle, limit_s, cores) -> handle (JSON), wait(handle) -> the worker's result, raising on
        failure; both keep the ledger."""
        self.jobs, self.results, self.cfg = jobs, pathlib.Path(results), cfg
        self.running, self.lock, self.threads = set(), threading.Lock(), []

    def limit(self, tasks, cores):
        waves = -(-len(tasks) // cores)
        return waves * (max(t["seconds"] or 60 for t in tasks) + 60) + 300

    def submit(self, p, problem_bundle, tasks, job):
        """Starts a job for one problem unless one is running for it."""
        with self.lock:
            if not tasks or p in self.running:
                return False
            self.running.add(p)
        cores = min(self.cfg["references"]["cores"], len(tasks))
        limit = self.limit(tasks, cores)
        bundle = {"mode": "reference", "problems": {p: problem_bundle}, "tasks": tasks, "deadline_s": limit}

        def work():
            try:
                handle = self.jobs.submit(job, bundle, limit, cores)
            except Exception as e:                       # not submitted: the next stage asks for the same runs again
                log.warning("reference job %s not submitted: %s", job, e)
                with self.lock:
                    self.running.discard(p)
                return
            h = {"job": job, "problem": p, "tasks": tasks, "handle": handle}
            write(self.results / f"{job}.handle.json", json.dumps(h))
            self._wait(h)
        self._start(job, work)
        return True

    def resume(self):
        """Waits for the jobs a former process submitted and did not see end."""
        for f in sorted(self.results.glob("*.handle.json")):
            h = json.loads(f.read_text(encoding="utf-8"))
            with self.lock:
                if h["job"] in Background.waiting or (self.results / f"{h['job']}.json").exists():
                    continue
                self.running.add(h["problem"])
            self._start(h["job"], lambda h=h: self._wait(h))

    def _start(self, job, work):
        def run():
            try:
                work()
            finally:
                Background.waiting.discard(job)
        Background.waiting.add(job)
        th = threading.Thread(target=run, daemon=True, name=f"reference-{job}")
        self.threads.append(th)
        th.start()

    def _wait(self, h):
        try:
            rows = self.jobs.wait(h["handle"])["runs"]
        except Exception as e:                           # lost as a whole: counted, so that it is not asked for forever
            log.warning("reference job %s: %s", h["job"], e)
            rows = [t | {"status": "lost", "error": str(e)[-300:]} for t in h["tasks"]]
        write(self.results / f"{h['job']}.json", json.dumps(rows))
        (self.results / f"{h['job']}.handle.json").unlink(missing_ok=True)
        with self.lock:
            self.running.discard(h["problem"])

    def collect(self, book, t):
        """Takes every finished job into the book; returns the problems that got new runs."""
        touched = set()
        for f in sorted(self.results.glob("*.json")):
            if not f.name.endswith(".handle.json"):
                touched |= book.note_reference(f.stem, json.loads(f.read_text(encoding="utf-8")), t)
        return touched

    def wait(self, timeout=None):
        for th in self.threads:
            th.join(timeout)


def regret(objective, best, status="ok"):
    """clip((f - best) / |best|, 0, 1); a failed run, or one with no best known yet, counts as 1."""
    if status != "ok" or best is None or objective is None:
        return 1.0
    return min(1.0, max(0.0, (objective - best) / max(abs(best), 1e-12)))


def with_regret(book, rows):
    """Runs on pool instances, each with its regret against the best known of its instance."""
    return [r | {"regret": regret(r.get("objective"), book.best(r["problem"], r["pool_key"]), r["status"])
                 if r["status"] in ("ok", "failed") else None} for r in rows]


def headroom(book, p, rows, cfg):
    """The headroom check of a new problem: the strongest of the algorithms that ran on it before its admission (the older
    algorithms of its type, or the type's simple method) must stay at least `headroom` in mean regret from the best known.
    A necessary condition only: how hard a problem is shows in the regret of the first answer written for it. In a type
    whose reference is a lower bound (PK.OBPP) the room is measured to the bound, the only use of it."""
    bounds = (book.get(p) or {}).get("bounds", {})
    if bounds:                                               # a type whose reference is a lower bound: room is measured to it
        rows = [r | {"regret": regret(r.get("objective"), min(x for x in (book.best(p, r["pool_key"]), bounds.get(r["pool_key"]))
                                                               if x is not None), r["status"])}
                for r in rows if r["problem"] == p and r["status"] in ("ok", "failed") and r["pool_key"] in bounds]
    else:
        rows = [r for r in with_regret(book, rows) if r["problem"] == p and r["regret"] is not None]
    by_alg = {}
    for r in rows:
        by_alg.setdefault(r["algorithm"], []).append(r["regret"])
    if not by_alg:
        return None
    means = {a: sum(v) / len(v) for a, v in by_alg.items()}
    strongest = min(means, key=means.get)
    h = cfg["references"]["headroom"]
    out = {"strongest": strongest, "headroom": means[strongest], "passed": means[strongest] >= h,
           "reason": "" if means[strongest] >= h else
           f"{strongest} already comes within {means[strongest]:.2%} of the best known on average: a new problem must leave at least {h:.0%}"}
    b = book.get(p)
    b["checks"]["headroom"] = out
    book.save(p)
    return out
