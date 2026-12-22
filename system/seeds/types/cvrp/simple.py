import numpy as np


def solve(instance, budget_s, seed, report):
    """Clarke-Wright parallel savings."""
    c = np.asarray(instance["coords"], dtype=float)
    q, cap, n = instance["demands"], instance["capacity"], len(c)
    d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1))
    route = {i: [i] for i in range(1, n)}
    load = {i: q[i] for i in range(1, n)}
    of = {i: i for i in range(1, n)}
    i, j = np.triu_indices(n, 1)
    keep = i > 0
    i, j = i[keep], j[keep]
    for k in np.argsort(-(d[0, i] + d[0, j] - d[i, j]), kind="stable"):
        a, b = int(i[k]), int(j[k])
        ra, rb = of[a], of[b]
        if ra == rb or load[ra] + load[rb] > cap:
            continue
        x, y = route[ra], route[rb]
        if x[0] == a:
            x = x[::-1]
        if y[-1] == b:
            y = y[::-1]
        if x[-1] != a or y[0] != b:
            continue
        route[ra] = x + y
        load[ra] += load.pop(rb)
        for v in route.pop(rb):
            of[v] = ra
    return list(route.values())
