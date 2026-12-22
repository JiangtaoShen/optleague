import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    return {"coords": rng.uniform(0, 1000, (200, 2)).tolist()}
