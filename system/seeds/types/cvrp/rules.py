import math

import numpy as np

MAX_N = 1001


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
    if set(instance) != {"coords", "demands", "capacity"}:
        raise ValueError("an instance has the fields coords, demands and capacity and no other")
    points(instance["coords"], MAX_N)
    q, cap = instance["demands"], instance["capacity"]
    if type(cap) is not int or not 1 <= cap <= 10**9:
        raise ValueError("capacity must be an integer from 1 to 1e9")
    if not isinstance(q, list) or len(q) != len(instance["coords"]) or not all(type(v) is int for v in q):
        raise ValueError("demands: one integer for each node")
    if q[0] != 0 or min(q[1:]) < 1 or max(q[1:]) > cap:
        raise ValueError("demands must be from 1 to the capacity, and 0 for the depot")


def evaluate(instance, solution):
    q, n = instance["demands"], len(instance["coords"])
    if not isinstance(solution, list) or not all(isinstance(r, list) for r in solution):
        raise ValueError("a solution is a list of routes")
    seen = [v for r in solution for v in r]
    if not all(type(v) is int for v in seen) or sorted(seen) != list(range(1, n)):
        raise ValueError("every customer must be in exactly one route")
    c, total = np.asarray(instance["coords"], dtype=float), 0.0
    for r in solution:
        if not r:
            continue
        if sum(q[v] for v in r) > instance["capacity"]:
            raise ValueError("a route exceeds the capacity")
        p = c[[0, *r, 0]]
        total += float(np.sqrt(((p[1:] - p[:-1]) ** 2).sum(1)).sum())
    return total
