"""Worker tests with trusted code and no sandbox (the sandbox itself is tested on the HPC)."""
import pathlib
import threading
import time

import pytest

from own_type import OWN
from seos import ids
from seos.classes import TIERS
from seos.modules import pack
from seos.worker import host, main

ROOT = pathlib.Path(__file__).parents[1] / "seeds"


def run(code, class_code, inst, tier, seed, spec=None):
    return host.play(code, host.type_of(class_code, spec), inst, TIERS[tier], seed)
PAIRS = [("PK.OBPP", "obpp_weibull", "obpp_bestfit"), ("RT.TSP", "tsp_uniform", "tsp_nn2opt"),
         ("RT.CVRP", "cvrp_uniform", "cvrp_savings")]


class Pool:
    """Does the work at once, in this process."""

    def apply_async(self, fn, args):
        answer = fn(*args)
        return type("Job", (), {"get": lambda self, timeout: answer})()


def test_ids():
    assert ids.make_id("PRB", "RT.TSP", 45) == "PRB-RT-TSP-000045-H"
    assert ids.make_id("ALG", "RT.TSP", 123) == "ALG-RT-TSP-000123-8" and ids.make_id("PRB", "RT.TSP", 54) != "PRB-RT-TSP-000054-H"


@pytest.mark.parametrize("cls,prob,alg", PAIRS)
def test_seed_pair(cls, prob, alg):
    gen = (ROOT / "problems" / prob / "generator.py").read_text()
    inst = host.generate(gen, cls, 7)
    ref = host.reference(cls, inst, "fast")
    r = run((ROOT / "algorithms" / alg / "algorithm.py").read_text(), cls, inst, "fast", 1)
    r |= host.gaps(r, ref)
    print(cls, r)
    assert -0.02 < r["gap"] < 1.0


def test_entries_run_with_their_own_modules():
    gen = (ROOT / "problems/tsp_uniform/generator.py").read_text()
    code = pack("from shapes import uniform\ndef generate(seed):\n    return uniform.generate(seed)\n", {"shapes/uniform.py": gen})
    assert host.generate(code, "RT.TSP", 3) == host.generate(gen, "RT.TSP", 3)
    assert host.unpack(pack("x = 1", {"../up.py": "y", "a/b.py": "z"})) == ("x = 1", {"a/b.py": "z"})


def test_bad_solution_and_crash():
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    for code in ("def solve(i, b, s, r): return [0] * 200", "def solve(i, b, s, r): 1 / 0"):
        with pytest.raises(host.RunError):
            run(code, "RT.TSP", inst, "fast", 1)


def test_timeout_keeps_reported_solution():
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    code = "def solve(i, b, s, report):\n    report(list(range(200)))\n    while True: pass"
    r = run(code, "RT.TSP", inst, "fast", 1)
    assert r["note"] == "stopped at time limit" and r["time_s"] < 1.0


def test_online_cannot_overfill():
    inst = {"capacity": 10, "items": [6, 6]}
    code = "class Packer:\n    def __init__(s, c, seed): pass\n    def place(s, i, r): return 0 if len(r) else -1"
    with pytest.raises(host.RunError):
        run(code, "PK.OBPP", inst, "fast", 1)


def test_runs_better_than_the_reference_have_gaps_below_zero(monkeypatch):
    monkeypatch.setattr(main, "END", 1e12)
    monkeypatch.setattr(main.host, "reference", lambda *a: 10.0**9)
    gen = (ROOT / "problems/tsp_uniform/generator.py").read_text()
    algs = {"A": {"code": (ROOT / "algorithms/tsp_nn2opt/algorithm.py").read_text()},
            "B": {"code": "def solve(i, b, s, r): return list(range(200))"}}
    rows, busy = main.match(Pool(), {"problems": {"P": {"class": "RT.TSP", "tier": "fast", "code": gen}}, "algorithms": algs,
                               "seeds": [1], "pairs": [["1", "P", "A"], ["1", "P", "B"]]})
    assert rows[0]["reference"] == 10.0**9 and rows[0]["gap"] < -0.99 and rows[1]["gap"] < -0.99


def test_late_messages_do_not_prolong_a_run(monkeypatch):
    """A flood of reports must neither extend the time limit nor leave a thread behind."""
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    evaluate = host.REGISTRY["RT.TSP"].evaluate
    monkeypatch.setattr(host.REGISTRY["RT.TSP"], "evaluate", lambda i, s: time.sleep(0.01) or evaluate(i, s))
    before, start = threading.active_count(), time.time()
    r = run("def solve(i, b, s, report):\n    while True: report(list(range(200)))", "RT.TSP", inst, "fast", 1)
    assert r["time_s"] <= 0.5 and time.time() - start < 5 and threading.active_count() == before


def test_frequent_reports_are_no_disadvantage():
    """Thousands of small improvements: the run goes on, and the last one counts even if it never returns."""
    inst = host.generate((ROOT / "problems/tsp_uniform/generator.py").read_text(), "RT.TSP", 1)
    code = ("def solve(i, b, s, report):\n    t = list(range(200))\n    c = i['coords']\n    best = sorted(t, key=lambda k: c[k])\n"
            "    for k in range(5000): report(t)\n    report(best)\n    while True: pass")
    r = run(code, "RT.TSP", inst, "standard", 1)
    tour = sorted(range(200), key=lambda k: inst["coords"][k])
    assert r["objective"] == host.REGISTRY["RT.TSP"].evaluate(inst, tour) and r["time_s"] == 5.0
    code = "def solve(i, b, s, report):\n    report(list(range(200)))\n    return None"
    assert run(code, "RT.TSP", inst, "fast", 1)["objective"] > 0     # a bad last answer does not undo a report


def test_instances_have_proper_types():
    """An instance written with text instead of numbers would break every algorithm."""
    good = {"coords": [[0, 0], [1, 0], [0, 1], [1, 1], [2, 2.0]], "demands": [0, 1.0, 2, 3, 4], "capacity": 5.0}
    validate = host.REGISTRY["RT.CVRP"].validate
    clean = validate(good)
    assert all(type(q) is int for q in [*clean["demands"], clean["capacity"]]) and type(clean["coords"][0][0]) is float
    for bad in ({"demands": ["0", "1", "2", "3", "4"]}, {"demands": [0, "1", 2, 3, 4]}, {"demands": [0, True, 2, 3, None]},
                {"capacity": "5"}, {"coords": [["0", "0"]] * 5}, {"demands": [0, 10**30, 1, 1, 1]}):
        with pytest.raises(ValueError):
            validate(good | bad)


def test_no_score_without_a_reference(monkeypatch):
    runs = {"status": "ok", "objective": 5.0, "objective10": None, "objective50": 5.0}

    class Pool:
        def apply_async(self, f, args):
            return type("Job", (), {"get": lambda self, timeout: {"wall_s": 0.0} | {
                main.make_instance: {"status": "ok", "instance": {}}, main.make_reference: {"status": "failed", "error": "slow"},
                main.run_match: dict(runs)}[args[0]]})()
    monkeypatch.setattr(main, "END", 1e12)
    rows, _ = main.match(Pool(), {"problems": {"P": {"class": "RT.TSP", "tier": "fast", "code": ""}}, "algorithms": {"A": {"code": ""}},
                                  "seeds": [1], "pairs": [["1", "P", "A"]]})
    assert [r["status"] for r in rows] == ["no_reference"] and "gap" not in rows[0]


def test_a_short_reference_is_refused():
    inst = host.generate((ROOT / "problems/cvrp_uniform/generator.py").read_text(), "RT.CVRP", 1)
    with pytest.raises(host.RunError):
        host.reference("RT.CVRP", inst, "standard", time_left=3)


def test_a_lost_worker_does_not_take_the_job_along(monkeypatch):

    class Lost:
        def get(self, timeout): raise main.mp.TimeoutError
    monkeypatch.setattr(main, "END", 0)
    assert main._result(Lost())["status"] == "system_error"


def test_algorithm_seed_says_nothing_about_the_instance():
    seeds = {main.algorithm_seed(5, a) for a in ("A", "B")}
    assert len(seeds) == 2 and 5 not in seeds and all(0 <= s < 2**31 for s in seeds)


def test_slow_reference_solver(monkeypatch):
    tsp = host.REGISTRY["RT.TSP"]
    monkeypatch.setattr(tsp, "LKH", "import time; time.sleep(60)")
    with pytest.raises(TimeoutError, match="LKH did not finish within 1 s"):
        tsp.reference({"coords": [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]}, 1)


OWN_TYPE = {"rules": OWN["rules.py"], "seconds": 5, "objective": "minimize"}


def test_own_type():
    inst = host.generate(OWN["generator.py"], "SC.WCT", 1, OWN_TYPE)
    r = run(OWN["solver.py"], "SC.WCT", inst, "fast", 1, OWN_TYPE)
    simple = run(OWN["simple.py"], "SC.WCT", inst, "fast", 1, OWN_TYPE)
    assert 0 < r["objective"] < simple["objective"] and r["objective"] == host.reference("SC.WCT", inst, "fast", 99, OWN_TYPE, OWN["solver.py"])
    largest = OWN_TYPE | {"objective": "maximize"}                       # then the larger value is the better one
    r = run(OWN["solver.py"], "SC.WCT", inst, "fast", 1, largest)
    assert r["objective"] < 0 and host.gaps(r, -simple["objective"])["gap"] > 0
    with pytest.raises(host.RunError, match="not an order of all jobs"):
        run("def solve(i, b, s, report):\n    return [0]", "SC.WCT", inst, "fast", 1, OWN_TYPE)
    with pytest.raises(host.RunError, match="must be positive"):
        host.generate("def generate(seed):\n    return {'jobs': [[0, 1]]}", "SC.WCT", 1, OWN_TYPE)


@pytest.mark.parametrize("rules,word", [
    ("import random\n" + OWN["rules.py"].replace("return cost", "return cost + random.random()"), "same value twice"),
    ("import time\n" + OWN["rules.py"].replace("    now = cost", "    time.sleep(0.7)\n    now = cost"), "needs 0.7"),
    (OWN["rules.py"].replace("return cost", "return -cost"), "not a number from 0 up"),
    (OWN["rules.py"].replace("return cost", "return 0"), "objective of your solver is 0"),
    (OWN["rules.py"].replace("def check_instance(instance):", "def check_instance(instance):\n    raise ValueError('never')"), "never")])
def test_rules_are_tested_before_they_count(rules, word):
    e = {"side": "problem", "class": "SC.WCT", "code": OWN["generator.py"], "type": OWN_TYPE | {"rules": rules}, "solver": OWN["solver.py"],
         "simple": OWN["simple.py"]}
    with pytest.raises((host.RunError, ValueError), match=word):
        main.check_entry(e, [1, 2])


def test_no_score_where_the_problem_side_fails_itself(monkeypatch):
    """An instance without a known solution says nothing about the algorithms."""
    monkeypatch.setattr(main, "END", time.time() + 99)
    bad = "def solve(i, b, s, report):\n    return []"
    prob = {"class": "SC.WCT", "tier": "fast", "code": OWN["generator.py"], "type": OWN_TYPE, "solver": bad}
    rows, _ = main.match(Pool(), {"problems": {"P": prob}, "algorithms": {"A": {"code": bad}, "B": {"code": OWN["simple.py"]}},
                                  "pairs": [["1", "P", "A"], ["1", "P", "B"]], "seeds": [1]})
    assert [r["status"] for r in rows] == ["no_reference"] * 2 and not any("gap" in r for r in rows)


def test_bench_returns_value_and_print():
    code = pack("import math\nfrom tools import twice\nprint('loaded')\ndef main():\n    print('x' * 9000)\n    return {'pi': twice.f(math.pi)}\n",
                {"tools/twice.py": "def f(x):\n    return 2 * x\n"})
    r = host.bench(code, 10)
    assert r["value"] == {"pi": 2 * 3.141592653589793} and r["note"] is None and r["cut"] and r["printed"].rstrip().endswith("x")
    stuck = host.bench("def main():\n    while True:\n        pass\n", 1)
    assert stuck["value"] is None and "time limit" in stuck["note"]
    broken = host.bench("def main():\n    return 1 / 0\n", 5)
    assert "ZeroDivisionError" in broken["note"]


def test_rules_that_fail_do_not_undo_a_report(monkeypatch):
    """The rules time out on the second report: the first, valid one stands, and the run is not the algorithm's failure."""
    monkeypatch.setattr(host, "RULES_S", 1.0)
    slow = OWN_TYPE | {"rules": OWN["rules.py"].replace("def evaluate(instance, solution):\n",
                                                        "def evaluate(instance, solution):\n    if solution[0] != 0:\n        import time; time.sleep(5)\n")}
    inst = host.generate(OWN["generator.py"], "SC.WCT", 1, slow)
    code = ("import time\ndef solve(i, b, s, report):\n    n = len(i['jobs'])\n    report(list(range(n)))\n    time.sleep(1)\n"
            "    report(list(range(n))[::-1])\n    return list(range(n))[::-1]")             # only the latest report is scored
    r = run(code, "SC.WCT", inst, "standard", 1, slow)
    assert r["objective"] == run(OWN["simple.py"], "SC.WCT", inst, "standard", 1, OWN_TYPE)["objective"]
    assert "the rules could not score a report" in r["note"]
