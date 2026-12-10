import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    w = np.zeros(24)
    w[rng.choice(24, 2, replace=False)] = rng.uniform(0.2, 1.0, 2)
    return {"dim": 5, "weights": w.tolist(), "instances": rng.integers(1, 101, 24).tolist(),
            "xopt": rng.uniform(-4, 4, 5).tolist()}
