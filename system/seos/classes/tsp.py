"""RT.TSP - symmetric Euclidean travelling salesman."""
import json
import subprocess
import sys

import numpy as np

from .common import distances, finite_array, is_int, require_fields

CODE, NAME, KIND = "RT.TSP", "Euclidean TSP", "solve"
STRUCTURE = "one cyclic sequence, cost of neighbouring pairs, no side constraint"
REFERENCE_USES_ALL_TIME = False
SCALE = ("a regret of 0.05 = a tour 5 % longer than the best known. Simple local search reaches about 0.05, a good solver stays "
         "below 0.01, so 0.03 is far from solved.")
MAX_N = 2000

INTERFACE = """\
Problem side   generator.py : generate(seed: int) -> {"coords": [[x, y], ...]}
               5 <= n <= 2000, 0 <= x, y <= 1e6, at least 3 distinct points
Algorithm side algorithm.py : solve(instance: dict, budget_s: float, seed: int, report) -> list[int]
               Return a permutation of 0..n-1. Call report(tour) whenever a better tour is found:
               at the time limit the process is killed and the best reported tour counts. Report
               improvements only: of several reports in quick succession just the last one is looked at.
Score: regret = (length - best known) / best known, the best of long LKH runs and of every algorithm's tour on that
instance. Standard time limit: max(5, 0.02 n) s.
"""


def validate(inst):
    """Returns the instance with every number in its proper type, here and in the other classes."""
    require_fields(inst, ["coords"])
    c = finite_array(inst["coords"], (None, 2), "coords")
    if not 5 <= len(c) <= MAX_N:
        raise ValueError(f"n must be in [5, {MAX_N}]")
    if c.min() < 0 or c.max() > 1e6 or len(np.unique(c, axis=0)) < 3:
        raise ValueError("coords must lie in [0, 1e6] with at least 3 distinct points")
    return {"coords": c.tolist()}


def size(inst):
    return len(inst["coords"])


def budget(inst, factor):
    return max(5.0, 0.02 * size(inst)) * factor


def evaluate(inst, sol):
    n = size(inst)
    if not isinstance(sol, list) or len(sol) != n or not all(is_int(v) for v in sol):
        raise ValueError("tour must be a list of n integers")
    t = np.asarray(sol, dtype=np.int64)
    if not np.array_equal(np.sort(t), np.arange(n)):
        raise ValueError("tour is not a permutation of 0..n-1")
    c = np.asarray(inst["coords"], dtype=float)[t]
    return float(np.sqrt(((c - np.roll(c, -1, axis=0)) ** 2).sum(1)).sum())


LKH = ("import elkai, json, sys; m = json.load(sys.stdin); "
       "json.dump([int(v) for v in elkai.DistanceMatrix(m).solve_tsp(1)][:-1], sys.stdout)")


def reference_time(inst, factor, strength):
    return 240.0


def reference(inst, time_s):
    """One LKH run. It has no time limit of its own, hence the separate process."""
    d = distances(inst["coords"])
    m = np.rint(d * (1e6 / d.max())).astype(int).tolist()
    try:
        r = subprocess.run([sys.executable, "-c", LKH], input=json.dumps(m), capture_output=True, text=True,
                           timeout=time_s, check=True)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"LKH did not finish within {time_s:.0f} s")
    return evaluate(inst, json.loads(r.stdout))


def sample(rng):
    return {"coords": rng.uniform(0, 1000, (40, 2)).tolist()}
