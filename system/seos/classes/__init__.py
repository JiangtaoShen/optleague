"""Trusted problem-class definitions: instance schema, checker, objective, reference."""
from . import obpp, tsp, cvrp, bbob

REGISTRY = {m.CODE: m for m in (obpp, tsp, cvrp, bbob)}
GAP_CAP = 1.0
TIERS = {"fast": 0.1, "standard": 1.0, "extended": 10.0}


class Infeasible(ValueError):
    pass


def relative_gap(obj: float, ref: float) -> float:
    return min(GAP_CAP, (obj - ref) / max(abs(ref), 1e-12))
