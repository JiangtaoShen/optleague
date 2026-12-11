"""CN.BBOB - continuous black-box optimisation on affine combinations of the 24 BBOB functions."""
import math

import numpy as np

from .common import finite_array, is_int, require_fields

CODE, NAME, KIND = "CN.BBOB", "Black-box continuous optimisation (MA-BBOB)", "blackbox"
REFERENCE_USES_ALL_TIME = False
SCALE = ("0.5 = half of the 51 precision targets not reached. This is not a relative error: do not compare it with other classes.")
MAX_DIM = 40
TARGETS = np.logspace(2, -8, 51)

INTERFACE = """\
Problem side   generator.py : generate(seed: int) -> {"dim": int, "weights": [24 floats >= 0],
                   "instances": [24 ints in 1..100], "xopt": [dim floats in [-4, 4]]}
               The objective is the MA-BBOB affine combination of BBOB f1..f24; 2 <= dim <= 40.
Algorithm side algorithm.py : optimize(f, dim: int, lb: float, ub: float, budget: int, seed: int) -> None
               Minimise f over [lb, ub]^dim. f takes one point (dim,) -> float, or a batch (m, dim) -> array.
               Each point costs one evaluation; evaluations past the budget end the run.
Score: share of 51 log-spaced targets (1e2 .. 1e-8 above the optimum) not reached.
Standard budget: 1000 * dim evaluations. Wall-clock limit: max(20, 0.003 * evaluations) s, your own computing included;
the best point found by then counts.
"""


def validate(inst):
    require_fields(inst, ["dim", "weights", "instances", "xopt"])
    if not is_int(inst["dim"]) or not 2 <= inst["dim"] <= MAX_DIM:
        raise ValueError(f"dim must be in [2, {MAX_DIM}]")
    w = finite_array(inst["weights"], (24,), "weights")
    i = finite_array(inst["instances"], (24,), "instances")
    x = finite_array(inst["xopt"], (int(inst["dim"]),), "xopt")
    if w.min() < 0 or w.sum() <= 0:
        raise ValueError("weights must be non-negative with a positive sum")
    if np.any(i != np.floor(i)) or i.min() < 1 or i.max() > 100:
        raise ValueError("instances must be integers in [1, 100]")
    if np.abs(x).max() > 4:
        raise ValueError("xopt must lie in [-4, 4]")
    return {"dim": int(inst["dim"]), "weights": w.tolist(), "instances": i.astype(int).tolist(), "xopt": x.tolist()}


def size(inst):
    return int(inst["dim"])


def budget(inst, factor):
    """Number of evaluations."""
    return int(1000 * inst["dim"] * factor)


def wall_limit(inst, factor):
    return max(20.0, budget(inst, factor) * 0.003)


def build(inst):
    import ioh
    w = np.asarray(inst["weights"], dtype=float)
    p = ioh.problem.ManyAffine(list(map(float, inst["xopt"])), list(w / w.sum()),
                               [int(v) for v in inst["instances"]], int(inst["dim"]))
    return p, float(p.optimum.y)


def reference_time(inst, factor):
    return 0.0


def reference(inst, time_s):
    return build(inst)[1]


def score(best, optimum):
    if not math.isfinite(best):
        return 1.0
    return float(np.mean(TARGETS < best - optimum))


def sample(rng):
    w = [0.0] * 24
    w[0] = 1.0
    return {"dim": 3, "weights": w, "instances": [1] * 24, "xopt": rng.uniform(-3, 3, 3).tolist()}
