"""LKH (elkai), run after run until the time is over or many runs in a row found nothing better."""
import time

import elkai
import numpy as np

PATIENCE = 100          # runs in a row without a better tour


def solve(instance, budget_s, seed, report):
    end = time.perf_counter() + budget_s
    c, rng = np.asarray(instance["coords"], dtype=float), np.random.default_rng(seed)
    n = len(c)
    d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1))
    m = np.rint(d * (1e6 / d.max())).astype(int)              # LKH wants integers; tours are compared by their true length
    tour, left = [0], np.ones(n, dtype=bool)
    left[0] = False
    for _ in range(n - 1):                                    # nearest neighbour: something to report at once
        tour.append(int(np.where(left, d[tour[-1]], np.inf).argmin()))
        left[tour[-1]] = False
    best, length, idle = tour, sum(d[a, b] for a, b in zip(tour, tour[1:] + tour[:1])), 0
    report(best)
    while time.perf_counter() < end and idle < PATIENCE:
        p = rng.permutation(n)                                # LKH takes no seed: another numbering of the cities is one
        t = [int(p[i]) for i in elkai.DistanceMatrix(m[np.ix_(p, p)].tolist()).solve_tsp(1)[:-1]]
        x, idle = sum(d[a, b] for a, b in zip(t, t[1:] + t[:1])), idle + 1
        if x < length - 1e-9:
            best, length, idle = t, x, 0
            report(best)
    return best
