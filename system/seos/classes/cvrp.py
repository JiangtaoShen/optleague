"""RT.CVRP - capacitated vehicle routing, unlimited fleet, Euclidean distances."""
import numpy as np

from .common import finite_array, is_int, require_fields, vrp_reference

CODE, NAME, KIND = "RT.CVRP", "Capacitated VRP", "solve"
STRUCTURE = "grouping under a capacity and a sequence within each group, cost of neighbouring pairs"
REFERENCE_USES_ALL_TIME = True
SCALE = ("a regret of 0.05 = routes 5 % longer than the best known. Savings without local search reach about 0.05, a good solver "
         "stays below 0.01, so 0.03 is far from solved.")
MAX_N = 1001

INTERFACE = """\
Problem side   generator.py : generate(seed: int) -> {"coords": [[x, y], ...], "demands": [...], "capacity": int}
               node 0 is the depot with demand 0; 5 <= n <= 1001 nodes; 0 <= x, y <= 1e6;
               customer demands are integers in [1, capacity]
Algorithm side algorithm.py : solve(instance: dict, budget_s: float, seed: int, report) -> list[list[int]]
               Return routes of customer indices without the depot; each customer exactly once; any number
               of routes. Call report(routes) whenever a better solution is found (only
               the best report before the time limit counts; report improvements only).
Score: regret = (distance - best known) / best known, the best of long PyVRP runs and of every algorithm's routes on
that instance.
Standard time limit: max(5, 0.04 n) s.
"""


def validate(inst):
    require_fields(inst, ["coords", "demands", "capacity"])
    c = finite_array(inst["coords"], (None, 2), "coords")
    d = finite_array(inst["demands"], (len(c),), "demands")
    cap = inst["capacity"]
    if not 5 <= len(c) <= MAX_N or c.min() < 0 or c.max() > 1e6 or len(np.unique(c, axis=0)) < 3:
        raise ValueError("coords out of range")
    if not is_int(cap) or not 1 <= cap <= 10**9:
        raise ValueError("capacity must be a positive integer")
    if d[0] != 0 or np.any(d != np.floor(d)) or d[1:].min() < 1 or d[1:].max() > cap:
        raise ValueError("demands must be integers in [1, capacity], depot 0")
    return {"coords": c.tolist(), "demands": d.astype(int).tolist(), "capacity": int(cap)}


def size(inst):
    return len(inst["coords"])


def budget(inst, factor):
    return max(5.0, 0.04 * size(inst)) * factor


def evaluate(inst, sol):
    c, d = np.asarray(inst["coords"], dtype=float), inst["demands"]
    if not isinstance(sol, list) or not all(isinstance(r, list) for r in sol):
        raise ValueError("solution must be a list of routes")
    seen = [v for r in sol for v in r]
    if not all(is_int(v) for v in seen) or sorted(seen) != list(range(1, len(c))):
        raise ValueError("every customer must be visited exactly once")
    total = 0.0
    for r in sol:
        if not r:
            continue
        if sum(d[int(v)] for v in r) > inst["capacity"]:
            raise ValueError("route exceeds capacity")
        p = c[[0] + [int(v) for v in r] + [0]]
        total += float(np.sqrt(((p[1:] - p[:-1]) ** 2).sum(1)).sum())
    return total


def reference_time(inst, factor, strength):
    return strength * budget(inst, factor)


def reference(inst, time_s):
    routes = vrp_reference(inst["coords"], inst["demands"], inst["capacity"], size(inst) - 1, time_s)
    return evaluate(inst, [[int(v) for v in r] for r in routes])


def sample(rng):
    n = 30
    return {"coords": rng.uniform(0, 1000, (n, 2)).tolist(),
            "demands": [0] + [int(x) for x in rng.integers(1, 10, n - 1)], "capacity": 40}
