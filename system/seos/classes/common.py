import math

import numpy as np


def require_fields(inst, fields):
    if not isinstance(inst, dict) or set(inst) != set(fields):
        raise ValueError(f"instance must have exactly the fields {sorted(fields)}")


def finite_array(value, shape, name):
    a = np.asarray(value)
    if a.dtype.kind not in "iuf":                  # numbers written as text would pass here and break the algorithms
        raise ValueError(f"{name}: must contain numbers only")
    a = a.astype(float)
    if a.ndim != len(shape) or any(s is not None and s != d for s, d in zip(shape, a.shape)):
        raise ValueError(f"{name}: wrong shape {a.shape}")
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name}: not finite")
    return a


def distances(coords):
    c = np.asarray(coords, dtype=float)
    return np.sqrt(((c[:, None, :] - c[None, :, :]) ** 2).sum(-1))


def vrp_reference(coords, demands, capacity, vehicles, time_s, seed=0):
    """Best route set found by PyVRP, as lists of client indices (depot = node 0)."""
    import pyvrp
    from pyvrp.stop import MaxRuntime

    d = distances(coords)
    scale = 1e5 / max(d.max(), 1e-9)          # integer distances; the result is re-scored in floats
    di = np.rint(d * scale).astype(np.int64)
    locations = [pyvrp.Location(float(x), float(y)) for x, y in coords]
    clients = [pyvrp.Client(location=i, delivery=[int(q)]) for i, q in enumerate(demands) if i > 0]
    types = [pyvrp.VehicleType(num_available=vehicles, capacity=[int(capacity)])]
    data = pyvrp.ProblemData(locations, clients, [pyvrp.Depot(location=0)], types, [di], [np.zeros_like(di)])
    res = pyvrp.solve(data, stop=MaxRuntime(time_s), seed=seed, display=False)
    if not res.best.is_feasible():
        raise RuntimeError("reference solver found no feasible solution")
    return [[a.idx + 1 for a in r.schedule() if a.is_client()] for r in res.best.routes()]


def is_int(x):
    return isinstance(x, (int, np.integer)) or (isinstance(x, float) and math.isfinite(x) and x == int(x))
