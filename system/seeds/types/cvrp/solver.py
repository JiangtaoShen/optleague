"""PyVRP in slices of growing length, each from the best routes so far, so that they can be reported on the way."""
import time

import numpy as np
import pyvrp
from pyvrp.stop import MaxRuntime

LONGEST = 120.0         # seconds of one slice


def solve(instance, budget_s, seed, report):
    end = time.perf_counter() + budget_s
    c, q = np.asarray(instance["coords"], dtype=float), instance["demands"]
    n = len(c)
    d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1))
    m = np.rint(d * (1e5 / d.max())).astype(np.int64)         # PyVRP wants integers; routes are compared by their true length
    data = pyvrp.ProblemData([pyvrp.Location(float(x), float(y)) for x, y in c],
                             [pyvrp.Client(location=i, delivery=[int(q[i])]) for i in range(1, n)], [pyvrp.Depot(location=0)],
                             [pyvrp.VehicleType(num_available=n - 1, capacity=[int(instance["capacity"])])], [m], [np.zeros_like(m)])
    best, length, start, k, slice_s = [[i] for i in range(1, n)], 2 * float(d[0].sum()), None, 0, 1.0
    report(best)
    while (left := end - time.perf_counter()) > 0.05:
        found = pyvrp.solve(data, stop=MaxRuntime(min(left, slice_s)), seed=seed * 1000 + k, display=False, initial_solution=start).best
        if found.is_feasible():
            routes, start = [[a.idx + 1 for a in r.schedule() if a.is_client()] for r in found.routes()], found
            x = sum(d[a, b] for r in routes for a, b in zip([0, *r], [*r, 0]))
            if x < length - 1e-9:
                best, length = routes, x
                report(best)
        k, slice_s = k + 1, min(LONGEST, 2 * slice_s)
    return best
