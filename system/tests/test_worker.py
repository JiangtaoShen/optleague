"""Worker tests with trusted code and no sandbox (the sandbox itself is tested on the HPC)."""
import json
import pathlib
import threading
import time

import pytest

from own_type import OWN
from seos import ids
from seos.modules import pack
from seos.worker import host, main

SEEDS = pathlib.Path(__file__).parents[1] / "seeds/types"
OWN_TYPE = {"rules": OWN["rules.py"], "seconds": 5, "objective": "minimize"}


def seed(name, seconds=1):
    """(type, {file: text}) of one of the league's first types, with a short time limit."""
    files = {p.name: p.read_text() for p in (SEEDS / name).iterdir()}
    assert "objective: minimize" in files["card.yaml"]                   # read as text: the environment of the cluster has no yaml
    return host.Type({"rules": files["rules.py"], "seconds": seconds, "objective": "minimize"}), files


def own(**about):
    return host.Type(OWN_TYPE | about)


class Pool:
    """Does the work at once, in this process."""

    def apply_async(self, fn, args):
        answer = fn(*args)
        return type("Job", (), {"get": lambda self, timeout: answer})()


@pytest.fixture(autouse=True)
def time_left(monkeypatch):
    monkeypatch.setattr(main, "END", time.time() + 999)


def test_ids():
    assert ids.make_id("PRB", "RT.TSP", 45) == "PRB-RT-TSP-000045-H"
    assert ids.make_id("ALG", "RT.TSP", 123) == "ALG-RT-TSP-000123-8" and ids.make_id("PRB", "RT.TSP", 54) != "PRB-RT-TSP-000054-H"


@pytest.mark.parametrize("name", ["tsp", "cvrp"])
def test_the_first_types(name):
    """Their solver beats their simple method, reports early, and gets better with time and another seed is another run."""
    typ, f = seed(name)
    inst = host.generate(f["generator.py"], 7, typ)
    simple = host.play(f["simple.py"], typ, inst, 5, 1)
    solver = host.play(f["solver.py"], typ, inst, 3, 1, solver=True)
    assert 0 < solver["objective"] < 0.99 * simple["objective"]
    assert solver["objective10"] >= solver["objective50"] >= solver["objective"]


def test_the_first_rules_refuse_what_the_statement_forbids():
    typ, _ = seed("cvrp")
    good = {"coords": [[0, 0], [1, 0], [0, 1], [1, 1], [2, 2.0]], "demands": [0, 1, 2, 3, 4], "capacity": 5}
    assert typ.validate(good)
    for bad in ({"demands": ["0", "1", "2", "3", "4"]}, {"demands": [0, True, 2, 3, None]}, {"capacity": "5"}, {"coords": [["0", "0"]] * 5},
                {"demands": [0, 10**30, 1, 1, 1]}, {"demands": [1, 1, 1, 1, 1]}, {"more": 1}, {"coords": [[0, 0]] * 5}):
        with pytest.raises((ValueError, host.RunError)):
            typ.validate(good | bad)
    with typ.referee(good, 60) as evaluate:
        assert evaluate([[1, 4], [2, 3]]) > 0
        for wrong in ([[1, 2, 3], [4]], [[1, 4], [2]], [[1, 4], [2, 3, 3]], [1, 2, 3, 4], None, [[1.0, 4], [2, 3]]):
            with pytest.raises((ValueError, host.RunError)):
                evaluate(wrong)
    typ, _ = seed("tsp")
    square = {"coords": [[0, 0], [2, 0], [2, 1], [0, 1], [1, 0]]}
    with typ.referee(square, 60) as evaluate:
        assert evaluate([0, 4, 1, 2, 3]) == 6
        for wrong in ([0, 1, 2, 3], [0, 0, 1, 2, 3], [0, 1, 2, 3, 4.0], "01234"):
            with pytest.raises((ValueError, host.RunError)):
                evaluate(wrong)


def test_entries_run_with_their_own_modules():
    typ, f = seed("tsp")
    code = pack("from shapes import uniform\ndef generate(seed):\n    return uniform.generate(seed)\n", {"shapes/uniform.py": f["generator.py"]})
    assert host.generate(code, 3, typ) == host.generate(f["generator.py"], 3, typ)
    assert host.unpack(pack("x = 1", {"../up.py": "y", "a/b.py": "z"})) == ("x = 1", {"a/b.py": "z"})


def test_bad_solution_and_crash():
    typ, f = seed("tsp")
    inst = host.generate(f["generator.py"], 1, typ)
    for code in ("def solve(i, b, s, r): return [0] * 200", "def solve(i, b, s, r): 1 / 0"):
        with pytest.raises(host.RunError):
            host.play(code, typ, inst, 1, 1)


def test_timeout_keeps_reported_solution():
    typ, f = seed("tsp")
    inst = host.generate(f["generator.py"], 1, typ)
    r = host.play("def solve(i, b, s, report):\n    report(list(range(200)))\n    while True: pass", typ, inst, 1, 1)
    assert r["note"] == "stopped at time limit" and r["time_s"] == 1


def test_what_numba_compiles_inside_a_run_is_measured():
    """Compiled at import it costs the run nothing; compiled in solve() it shows, also when the run is stopped at its limit."""
    typ, f = seed("tsp")
    inst = host.generate(f["generator.py"], 1, typ)
    code = ("import numba\n@numba.njit\ndef inner(n):\n    return n + 1\n@numba.njit\ndef f(n):\n    s = 0\n    for i in range(n): s += inner(i)\n    return s\n%s"
            "def solve(i, b, s, report):\n    f(9)\n    report(list(range(200)))\n    while True: pass")
    cold, warm = (host.play(code % x, typ, inst, 5, 1) for x in ("", "f(9)\n"))
    assert 0.01 < cold["compile_s"] < 5 and warm["compile_s"] == 0 and warm["time_s"] == 5


def test_late_messages_do_not_prolong_a_run():
    """A flood of reports must neither extend the time limit nor leave a thread behind."""
    typ, f = seed("tsp")
    inst = host.generate(f["generator.py"], 1, typ)
    before, start = threading.active_count(), time.time()
    r = host.play("def solve(i, b, s, report):\n    while True: report(list(range(200)))", typ, inst, 1, 1)
    assert r["time_s"] <= 1 and time.time() - start < 8 and threading.active_count() == before


def test_frequent_reports_are_no_disadvantage():
    """Thousands of small improvements: the run goes on, and the last one counts even if it never returns."""
    typ, f = seed("tsp")
    inst = host.generate(f["generator.py"], 1, typ)
    code = ("def solve(i, b, s, report):\n    t = list(range(200))\n    c = i['coords']\n    best = sorted(t, key=lambda k: c[k])\n"
            "    for k in range(5000): report(t)\n    report(best)\n    while True: pass")
    r = host.play(code, typ, inst, 5, 1)
    with typ.referee(inst, 60) as evaluate:
        assert r["objective"] == evaluate(sorted(range(200), key=lambda k: inst["coords"][k])) and r["time_s"] == 5
    code = "def solve(i, b, s, report):\n    report(list(range(200)))\n    return None"
    assert host.play(code, typ, inst, 1, 1)["objective"] > 0             # a bad last answer does not undo a report


def bundle(runs, **x):
    return {"problems": {"P": {"code": OWN["generator.py"], "type": OWN_TYPE}}, "instances": {"P": {"score/0": 5, "score/1": 6}},
            "algorithms": {"A": {"code": OWN["simple.py"]}, "S": {"code": OWN["solver.py"], "solver": True}},
            "runs": [{"problem": "P", "algorithm": a, "key": k} | r for a, k, r in runs]} | x


def test_one_kind_of_run_for_algorithms_and_solvers(monkeypatch):
    rows, busy = main.play(Pool(), bundle([("A", "score/0", {}), ("S", "score/0", {"seconds": 6, "seed": 1}), ("S", "score/1", {"seed": 0})]))
    assert [r["status"] for r in rows] == ["ok"] * 3 and busy > 0
    assert rows[0]["instance_hash"] == rows[1]["instance_hash"] != rows[2]["instance_hash"]
    assert rows[0]["objective"] > rows[1]["objective"]
    monkeypatch.setattr(main, "END", time.time() + 20)
    late = main.play(Pool(), bundle([("S", "score/0", {"seconds": 500}), ("A", "score/0", {})]))[0]
    assert [r["status"] for r in late] == ["not_run", "ok"]              # a run that does not fit is not started


def test_an_algorithm_may_say_beforehand_that_an_instance_is_not_for_it():
    code = "def applies(instance):\n    return %s\ndef solve(i, b, s, r):\n    return list(range(len(i['jobs'])))"
    algorithms = {"no": {"code": code % "len(instance['jobs']) > 99"}, "yes": {"code": code % "True"}, "odd": {"code": code % "'maybe'"},
                  "slow": {"code": code.replace("return %s", "\n    while True: pass")}}
    rows, _ = main.play(Pool(), bundle([(a, "score/0", {}) for a in algorithms], algorithms=algorithms))
    assert [r["status"] for r in rows] == ["na", "ok", "failed", "failed"] and "objective" not in rows[0]
    assert all("applies() must return True or False" in r["error"] for r in rows[2:])


def test_a_problem_that_fails_is_nobodys_failure():
    rows, _ = main.play(Pool(), bundle([("A", "score/0", {})], problems={"P": {"code": "def generate(seed): return {}", "type": OWN_TYPE}}))
    assert [r["status"] for r in rows] == ["problem_failed"]


def test_a_lost_worker_does_not_take_the_job_along(monkeypatch):
    class Lost:
        def get(self, timeout): raise main.mp.TimeoutError
    monkeypatch.setattr(main, "END", 0)
    assert main._result(Lost())["status"] == "system_error"


def test_algorithm_seed_says_nothing_about_the_instance():
    seeds = {main.algorithm_seed(5, a) for a in ("A", "B")}
    assert len(seeds) == 2 and 5 not in seeds and all(0 <= s < 2**31 for s in seeds)


def test_objectives_to_be_maximised_change_their_sign():
    inst = host.generate(OWN["generator.py"], 1, own())
    solver, simple = (host.play(OWN[f], own(), inst, 1, 1)["objective"] for f in ("solver.py", "simple.py"))
    assert 0 < solver < simple
    assert host.play(OWN["solver.py"], own(objective="maximize"), inst, 1, 1)["objective"] == -solver
    with pytest.raises(host.RunError, match="not an order of all jobs"):
        host.play("def solve(i, b, s, report):\n    return [0]", own(), inst, 1, 1)
    with pytest.raises(host.RunError, match="must be positive"):
        host.generate("def generate(seed):\n    return {'jobs': [[0, 1]]}", 1, own())


def entry(**x):
    return {"side": "problem", "code": OWN["generator.py"], "type": OWN_TYPE, "solver": OWN["solver.py"], "simple": OWN["simple.py"], "seeds": [1, 2, 3]} | x


def test_the_contract_test_makes_every_instance_the_problem_will_have():
    assert set(main.check_entry(entry())["info"]) == {"size", "solver_objectives", "simple_gaps"}
    third = OWN["generator.py"].replace("    return", "    if seed == 3: raise ValueError('no such instance')\n    return")
    with pytest.raises(host.RunError, match="no such instance"):
        main.check_entry(entry(code=third))
    with pytest.raises(host.RunError, match="identical"):
        main.check_entry(entry(code="def generate(seed):\n    return {'jobs': [[1 + seed // 2, 2], [3, 1]]}"))
    alg = {"side": "algorithm", "type": OWN_TYPE, "sample": OWN["generator.py"], "code": OWN["simple.py"], "seeds": [1, 2]}
    assert len(main.check_entry(alg)["info"]["sample_objectives"]) == 2


@pytest.mark.parametrize("rules,word", [
    ("import random\n" + OWN["rules.py"].replace("return cost", "return cost + random.random()"), "same value twice"),
    ("import time\n" + OWN["rules.py"].replace("    now = cost", "    time.sleep(0.7)\n    now = cost"), "needs 0.7"),
    (OWN["rules.py"].replace("return cost", "return -cost"), "not a number from 0 up"),
    (OWN["rules.py"].replace("return cost", "return 0"), "objective of your solver is 0"),
    (OWN["rules.py"].replace("def check_instance(instance):", "def check_instance(instance):\n    raise ValueError('never')"), "never")])
def test_rules_are_tested_before_they_count(rules, word):
    with pytest.raises((host.RunError, ValueError), match=word):
        main.check_entry(entry(type=OWN_TYPE | {"rules": rules}))


def test_bench_returns_value_and_print():
    code = pack("import math\nfrom tools import twice\nprint('loaded')\ndef main():\n    print('x' * 9000)\n    return {'pi': twice.f(math.pi)}\n",
                {"tools/twice.py": "def f(x):\n    return 2 * x\n"})
    r = host.bench(code, 10)
    assert r["value"] == {"pi": 2 * 3.141592653589793} and r["note"] is None and r["cut"] and r["printed"].rstrip().endswith("x")
    stuck = host.bench("def main():\n    while True:\n        pass\n", 1)
    assert stuck["value"] is None and "time limit" in stuck["note"]
    broken = host.bench("def main():\n    return 1 / 0\n", 5)
    assert "ZeroDivisionError" in broken["note"] and json.dumps(broken)


def test_rules_that_fail_do_not_undo_a_report(monkeypatch):
    """The rules time out on the second report: the first, valid one stands, and the run is not the algorithm's failure."""
    monkeypatch.setattr(host, "RULES_S", 1.0)
    slow = own(rules=OWN["rules.py"].replace("def evaluate(instance, solution):\n",
                                             "def evaluate(instance, solution):\n    if solution[0] != 0:\n        import time; time.sleep(5)\n"))
    inst = host.generate(OWN["generator.py"], 1, slow)
    code = ("import time\ndef solve(i, b, s, report):\n    n = len(i['jobs'])\n    report(list(range(n)))\n    time.sleep(1)\n"
            "    report(list(range(n))[::-1])\n    return list(range(n))[::-1]")             # only the latest report is scored
    r = host.play(code, slow, inst, 5, 1)
    assert r["objective"] == host.play(OWN["simple.py"], own(), inst, 5, 1)["objective"]
    assert "the rules could not score a report" in r["note"]
