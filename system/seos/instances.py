"""The fixed instances of every problem, and what its own solver reached on them.

When a problem is admitted it gets its instances for good, in two pools: score (every match) and trial (the algorithm side's
trials). Their seeds stay in world/system/, which no agent can read; feedback names an instance only by pool and index. No
instance is held out here: those of the final evaluation are made for it.

In the first match of the problem its solver.py runs for some minutes with several seeds on each instance, beside the
algorithms. The best of these runs is what gaps are measured from (metric.py). They are made once.

Every objective is minimised inside the system. world/system/instances/<problem>.json holds all of it.
"""
import json
import pathlib
import secrets

from .files import write

POOLS = ("score", "trial")
SEED_BELOW = 2**31
SOLVER = "solver.py"      # the name under which a problem's solver runs
TRIES = 3                 # a run of a solver that gave no result this often is not asked for again


def new_seeds(n):
    """n different seeds for generate()."""
    rng, out = secrets.SystemRandom(), []
    while len(out) < n:
        s = rng.randrange(SEED_BELOW)
        if s not in out:
            out.append(s)
    return out


class Book:
    def __init__(self, root):
        self.root = pathlib.Path(root)
        self._cache = {}

    def _path(self, p):
        return self.root / f"{p}.json"

    def get(self, p):
        if p not in self._cache:
            f = self._path(p)
            self._cache[p] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        return self._cache[p]

    def save(self, p):
        write(self._path(p), json.dumps(self._cache[p], indent=1, sort_keys=True))

    def add(self, p, t, c, seeds=None):
        """A newly admitted problem: its instances, fixed from now on, and the runs its solver is to make. c: the settings under
        instances; seeds: those of the contract test, which made them all."""
        if self.get(p) is None:
            seeds, n = list(seeds or new_seeds(sum(c["pools"][x] for x in POOLS))), c["pools"]["score"]
            self._cache[p] = {"problem": p, "round": t, "pools": {"score": seeds[:n], "trial": seeds[n:]}, "runs": {}, "tries": {},
                              "solver": {"seconds": 60 * c["minutes"], "seeds": c["seeds"]}}
            self.save(p)
        return self._cache[p]

    def instances(self, p, pools=POOLS):
        """{key: seed} of the problem's instances in these pools."""
        return {f"{pool}/{i}": s for pool in pools for i, s in enumerate(self.get(p)["pools"][pool])}

    def pending(self, p):
        """The runs its solver still has to make."""
        b = self.get(p)
        return [{"problem": p, "algorithm": SOLVER, "key": k, "seconds": b["solver"]["seconds"], "seed": i}
                for k in self.instances(p) for i in range(b["solver"]["seeds"])
                if f"{k}#{i}" not in b["runs"] and b["tries"].get(f"{k}#{i}", 0) < TRIES]

    def note(self, rows):
        """Runs of the problems' solvers, as pending() asked for them. One the time did not reach stays to be made."""
        for r in rows:
            b, run = self.get(r["problem"]), f"{r['key']}#{r['seed']}"
            if r["status"] == "not_run" or run in b["runs"]:
                continue
            b["tries"][run] = b["tries"].get(run, 0) + 1
            if r["status"] == "ok":
                b["runs"][run] = r["objective"]
        for p in {r["problem"] for r in rows}:
            self.save(p)

    def solver(self, p, k):
        """The best objective its solver reached on an instance, or None."""
        b = self.get(p)
        return min((v for run, v in b["runs"].items() if run.split("#")[0] == k), default=None)
