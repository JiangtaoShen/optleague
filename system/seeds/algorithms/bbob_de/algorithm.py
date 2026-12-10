import numpy as np


def optimize(f, dim, lb, ub, budget, seed):
    """DE/rand/1/bin with a fixed population."""
    rng = np.random.default_rng(seed)
    m = max(10, 5 * dim)
    x = rng.uniform(lb, ub, (m, dim))
    y = f(x)
    for _ in range(budget // m - 1):
        a, b, c = (x[rng.permutation(m)] for _ in range(3))
        v = np.clip(a + 0.6 * (b - c), lb, ub)
        cross = rng.random((m, dim)) < 0.9
        cross[np.arange(m), rng.integers(0, dim, m)] = True
        u = np.where(cross, v, x)
        yu = f(u)
        better = yu <= y
        x[better], y[better] = u[better], yu[better]
