import math

import numpy as np

MAX_N = 2000


def points(coords, most):
    if not isinstance(coords, list) or not 5 <= len(coords) <= most:
        raise ValueError(f"coords: from 5 to {most} points")
    for p in coords:
        if not isinstance(p, list) or len(p) != 2 or not all(type(v) in (int, float) and math.isfinite(v) for v in p):
            raise ValueError("coords: every point is a pair of numbers")
    c = np.asarray(coords, dtype=float)
    if c.min() < 0 or c.max() > 1e6 or len(np.unique(c, axis=0)) < 3:
        raise ValueError("coords must lie in [0, 1e6], with at least 3 distinct points")


def check_instance(instance):
    if set(instance) != {"coords"}:
        raise ValueError("an instance has the field coords and no other")
    points(instance["coords"], MAX_N)


def evaluate(instance, solution):
    n = len(instance["coords"])
    if not isinstance(solution, list) or not all(type(v) is int for v in solution) or sorted(solution) != list(range(n)):
        raise ValueError(f"the tour must be a list with every number from 0 to {n - 1} once")
    c = np.asarray(instance["coords"], dtype=float)[solution]
    return float(np.sqrt(((c - np.roll(c, -1, axis=0)) ** 2).sum(1)).sum())
