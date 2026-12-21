"""PK.OBPP - online one-dimensional bin packing."""
import numpy as np

from .common import finite_array, is_int, require_fields

CODE, NAME, KIND = "PK.OBPP", "Online bin packing", "online"
STRUCTURE = "grouping under one capacity, decided item by item without knowing the future"
REFERENCE_USES_ALL_TIME = False
REFERENCE_IS_BOUND = True        # a lower bound no packing may reach: information, never the best known
SCALE = ("a regret of 0.05 = 5 % more bins than the best any algorithm used on the same stream. A lower bound that knows all "
         "items in advance is shown beside it, but is never the best known: no online algorithm can reach it on every stream.")
MAX_ITEMS = 10000

INTERFACE = """\
Items arrive one at a time; each must be placed before the next is revealed. Minimise bins used.

Problem side   generator.py : generate(seed: int) -> {"capacity": int, "items": list[int]}
               1 <= item <= capacity, 1 <= len(items) <= 10000
Algorithm side algorithm.py : class Packer:
                   __init__(self, capacity: int, seed: int)
                   place(self, item: int, residuals: np.ndarray) -> int
               residuals[i] is the free space of open bin i. Return a bin index, or -1 for a new bin.
Score: regret = (bins - best known) / best known, the fewest bins any algorithm used on that stream; the L2 lower bound
is shown beside it. Standard time limit: max(5, 0.005 n) s.
"""


def validate(inst):
    require_fields(inst, ["capacity", "items"])
    cap = inst["capacity"]
    if not is_int(cap) or not 1 <= cap <= 10**9:
        raise ValueError("capacity must be an integer in [1, 1e9]")
    items = finite_array(inst["items"], (None,), "items")
    if not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError(f"number of items must be in [1, {MAX_ITEMS}]")
    if np.any(items != np.floor(items)) or items.min() < 1 or items.max() > cap:
        raise ValueError("items must be integers in [1, capacity]")
    return {"capacity": int(cap), "items": items.astype(int).tolist()}


def size(inst):
    return len(inst["items"])


def budget(inst, factor):
    return max(5.0, 0.005 * size(inst)) * factor


def reference_time(inst, factor, strength):
    return 0.0


def reference(inst, time_s):
    """Martello-Toth L2 lower bound."""
    c = int(inst["capacity"])
    w = np.sort(np.asarray(inst["items"], dtype=np.int64))
    prefix = np.concatenate([[0], np.cumsum(w)])
    best = -(-int(prefix[-1]) // c)
    for k in np.unique(np.concatenate([[0], w[w <= c // 2]])):
        n1 = len(w) - np.searchsorted(w, c - k, side="right")
        lo2 = np.searchsorted(w, c // 2, side="right")
        hi2 = np.searchsorted(w, c - k, side="right")
        n2 = hi2 - lo2
        lo3 = np.searchsorted(w, k, side="left")
        s2, s3 = int(prefix[hi2] - prefix[lo2]), int(prefix[lo2] - prefix[min(lo3, lo2)])
        best = max(best, int(n1 + n2 + max(0, -(-(s3 - (n2 * c - s2)) // c))))
    return float(best)


def sample(rng):
    return {"capacity": 100, "items": [int(x) for x in rng.integers(10, 70, 80)]}
