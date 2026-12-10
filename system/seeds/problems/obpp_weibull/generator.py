import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    items = np.clip(45 * rng.weibull(3.0, 1000), 1, 100).astype(int)
    return {"capacity": 100, "items": items.tolist()}
