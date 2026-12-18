import time

import numpy as np


def solve(instance, budget_s, seed, report):
    """Nearest neighbour followed by 2-opt, the best move for each city in turn."""
    end = time.perf_counter() + 0.95 * budget_s
    c = np.asarray(instance["coords"], dtype=float)
    n = len(c)
    d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1))
    tour, left = [0], np.ones(n, dtype=bool)
    left[0] = False
    for _ in range(n - 1):
        j = int(np.where(left, d[tour[-1]], np.inf).argmin())
        tour.append(j)
        left[j] = False
    t = np.array(tour)
    report(t)
    improved = True
    while improved and time.perf_counter() < end:
        improved = False
        for i in range(n - 2):
            a, b = t[i], t[i + 1]
            x, y = t[i + 2:], np.append(t[i + 3:], t[0])
            gain = d[a, b] + d[x, y] - d[a, x] - d[b, y]
            k = int(gain.argmax())
            if gain[k] > 1e-9:
                t[i + 1:i + 3 + k] = t[i + 1:i + 3 + k][::-1].copy()
                improved = True
            if time.perf_counter() > end:
                break
        report(t)
    return t
