import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    n = 101
    return {"coords": rng.uniform(0, 1000, (n, 2)).tolist(),
            "demands": [0] + rng.integers(1, 10, n - 1).tolist(), "capacity": 50}
