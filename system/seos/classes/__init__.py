"""The problem types the system starts with: instance schema, checker, objective and an outside reference solver.

Types the problem side defines later are in catalogue.py; the worker plays them as host.OwnType.
"""
from . import obpp, tsp, cvrp

REGISTRY = {m.CODE: m for m in (obpp, tsp, cvrp)}
GAP_CAP = 1.0
TIERS = {"fast": 0.1, "standard": 1.0, "extended": 10.0}


def relative_gap(obj: float, ref: float) -> float:
    """Below 0: better than the reference."""
    return max(-GAP_CAP, min(GAP_CAP, (obj - ref) / max(abs(ref), 1e-12)))
