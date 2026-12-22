"""Fixed instances and strong references.

Every problem gets, when it is admitted, a fixed set of instances in two pools: score (every match) and trial (the algorithm
side's trials). Their seeds stay in world/system/, which no agent can read; feedback names an instance only by pool and
index. No instance is held out here: those of the final evaluation are made for it.

The reference of an instance is the best its problem's solver.py finds in several long runs with different seeds, all in one job
on the cluster while the rounds go on. These runs also tell what the solver had at the algorithms' own time limit
(short): how much of the gap is about time rather than method.

The best known of an instance is the lowest objective seen on it: the long runs and every algorithm's run. Every objective
is minimised inside the system. world/system/references/<problem>.json holds all of it, and the metrics the league has
set for the problem (table.py).
"""
import json
import logging
import pathlib
import secrets
import threading

from .files import write

log = logging.getLogger("seos")
POOLS = ("score", "trial")
SEED_BELOW = 2**31
SOLVER = "solver.py"      # the name under which a problem's solver runs, and the source of a best known it found
TRIES = 3                 # a long run that gave no result this often is not asked for again


def new_seeds(n):
    """n different seeds for generate()."""
    rng, out = secrets.SystemRandom(), []
    while len(out) < n:
        s = rng.randrange(SEED_BELOW)
        if s not in out:
            out.append(s)
    return out


def regret(objective, best, status="ok"):
    """clip((f - best) / |best|, 0, 1); a failed run, or one without a solution or a best known, counts as 1."""
    if status != "ok" or best is None or not isinstance(objective, (int, float)):
        return 1.0
    return min(1.0, max(0.0, (objective - best) / max(abs(best), 1e-12)))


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

    def add(self, p, t, c, seeds=None):
        """A newly admitted problem: its instances, fixed from now on, and the long runs it is to get. c: the settings under
        references; seeds: those of the contract test, which made them all."""
        if self.get(p) is None:
            seeds = list(seeds or new_seeds(sum(c["pools"][x] for x in POOLS)))
            pools = {"score": seeds[:c["pools"]["score"]], "trial": seeds[c["pools"]["score"]:]}
            self._cache[p] = {"problem": p, "round": t, "pools": pools, "short": {}, "best": {}, "found": {}, "hashes": {}, "runs": {},
                              "tries": {}, "jobs": [], "metrics": [], "long": {"seconds": 60 * c["minutes"], "seeds": c["seeds"]}}
            self.save(p)
        return self._cache[p]

    def instances(self, p, pools=POOLS):
        """{key: seed} of the problem's instances in these pools."""
        return {f"{pool}/{i}": s for pool in pools for i, s in enumerate(self.get(p)["pools"][pool])}

    # ---------- what is known ----------
    def _better(self, b, k, objective, source, t):
        found = b["found"].setdefault(k, {})                       # the best of each source, so that one can be taken back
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
            for k, found in b["found"].items():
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
        """The rows of a finished reference job, once: each is a long run on an instance with a solver seed."""
        touched = set()
        for r in rows:
            b, k = self.get(r["problem"]), r["key"]
            if b is None or job in b["jobs"] or k not in self.instances(r["problem"]):
                continue
            touched.add(r["problem"])
            run = f"{k}#{r['seed']}"
            b["tries"][run] = b["tries"].get(run, 0) + 1
            if r.get("status") != "ok":
                continue
            b["runs"][run], b["hashes"][k] = r["objective"], r["instance_hash"]
            if r.get("objective_short") is not None:
                b["short"].setdefault(k, {})[str(r["seed"])] = r["objective_short"]
            self._better(b, k, r["objective"], SOLVER, t)
        for p in touched:
            self.get(p)["jobs"].append(job)
            self.save(p)
        return touched

    def note_runs(self, rows):
        """Runs of algorithms (rows with problem, key, status, objective, algorithm, round): better solutions raise the bar.
        Returns the problems whose best known moved."""
        moved = set()
        with self.lock:
            for r in rows:
                b = self.get(r["problem"])
                if b is None or r["status"] != "ok":
                    continue
                if b["hashes"].setdefault(r["key"], r["instance_hash"]) != r["instance_hash"]:
                    log.warning("%s %s: the instance differs from the one known; not taken as best", r["problem"], r["key"])
                elif self._better(b, r["key"], r["objective"], r["algorithm"], r["round"]):
                    moved.add(r["problem"])
            for p in moved:
                self.save(p)
        return moved

    def best(self, p, k):
        x = (self.get(p) or {"best": {}})["best"].get(k)
        return x["objective"] if x else None

    def solver_short(self, p):
        """The mean regret, on the score instances, of the problem's own solver at the algorithms' time limit; None until known."""
        b = self.get(p)
        got = [regret(x, self.best(p, k)) for k, runs in b["short"].items() if k.startswith("score/") for x in runs.values()]
        return sum(got) / len(got) if got else None

    # ---------- what is still to run ----------
    def pending(self, p):
        """The long runs a problem still needs."""
        b = self.get(p)
        return [{"problem": p, "algorithm": SOLVER, "key": k, "seconds": b["long"]["seconds"], "seed": i}
                for k in self.instances(p) for i in range(b["long"]["seeds"])
                if f"{k}#{i}" not in b["runs"] and b["tries"].get(f"{k}#{i}", 0) < TRIES]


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
        return waves * (max(t["seconds"] for t in tasks) + 60) + 300

    def submit(self, p, problem, tasks, seeds, job):
        """Starts a job for one problem unless one is running for it. problem: its bundle, with its solver; seeds: {key: seed}
        of its instances."""
        with self.lock:
            if not tasks or p in self.running:
                return False
            self.running.add(p)
        cores = min(self.cfg["references"]["cores"], len(tasks))
        limit = self.limit(tasks, cores)
        bundle = {"mode": "play", "problems": {p: {k: problem[k] for k in ("code", "type")}}, "runs": tasks, "deadline_s": limit,
                  "algorithms": {SOLVER: {"code": problem["solver"], "solver": True}}, "instances": {p: seeds}}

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
