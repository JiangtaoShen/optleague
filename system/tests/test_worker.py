"""Worker tests with trusted code and no sandbox (the sandbox itself is tested on the HPC)."""
import pathlib

import pytest

from seos import ids
from seos.worker import host

ROOT = pathlib.Path(__file__).parents[1] / "seeds"
PAIRS = [("PK.OBPP", "obpp_weibull", "obpp_bestfit"), ("RT.TSP", "tsp_uniform", "tsp_nn2opt"),
         ("RT.CVRP", "cvrp_uniform", "cvrp_savings"), ("CN.BBOB", "bbob_mixed", "bbob_de")]


def test_ids():
    assert ids.make_id("PRB", "RT.TSP", 45) == "PRB-RT-TSP-000045-H"
    assert ids.is_valid("ALG-RT-TSP-000123-8") and not ids.is_valid("PRB-RT-TSP-000054-H")


@pytest.mark.parametrize("cls,prob,alg", PAIRS)
def test_seed_pair(cls, prob, alg):
    gen = (ROOT / "problems" / prob / "generator.py").read_text()
    inst = host.generate(gen, cls, 7)
    ref = host.reference(cls, inst, "fast")
    r = host.run((ROOT / "algorithms" / alg / "algorithm.py").read_text(), cls, inst, "fast", 1)
    r |= host.gaps(r, ref)
    print(cls, r)
    assert -0.02 < r["gap"] < 1.0


def test_bad_solution_and_crash():
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    for code in ("def solve(i, b, s, r): return [0] * 200", "def solve(i, b, s, r): 1 / 0"):
        with pytest.raises(host.RunError):
            host.run(code, "RT.TSP", inst, "fast", 1)


def test_timeout_keeps_reported_solution():
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    code = "def solve(i, b, s, report):\n    report(list(range(200)))\n    while True: pass"
    r = host.run(code, "RT.TSP", inst, "fast", 1)
    assert r["note"] == "stopped at time limit" and r["time_s"] < 1.0


def test_online_cannot_overfill():
    inst = {"capacity": 10, "items": [6, 6]}
    code = "class Packer:\n    def __init__(s, c, seed): pass\n    def place(s, i, r): return 0 if len(r) else -1"
    with pytest.raises(host.RunError):
        host.run(code, "PK.OBPP", inst, "fast", 1)


def test_reference_never_worse_than_best_run(monkeypatch):
    from seos.worker import main

    class Now:
        def __init__(self, v): self.v = v
        def get(self): return self.v

    class Pool:
        def apply_async(self, f, args): return Now(f(*args))
    monkeypatch.setattr(main, "END", 1e12)
    monkeypatch.setattr(main.host, "reference", lambda *a: 10.0**9)
    gen = (ROOT / "problems/tsp_uniform/generator.py").read_text()
    algs = {"A": {"code": (ROOT / "algorithms/tsp_nn2opt/algorithm.py").read_text()},
            "B": {"code": "def solve(i, b, s, r): return list(range(200))"}}
    rows, busy = main.match(Pool(), {"problems": {"P": {"class": "RT.TSP", "tier": "fast", "code": gen}}, "algorithms": algs,
                               "seeds": [1], "pairs": [["1", "P", "A"], ["1", "P", "B"]]})
    assert [r["reference_source"] for r in rows] == ["best_found"] * 2 and rows[0]["gap"] == 0 and rows[1]["gap"] == 1
