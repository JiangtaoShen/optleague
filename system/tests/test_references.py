"""Fixed instances, the long references of the problems, and what is known of each instance."""
import pathlib

import pytest
import yaml

from own_type import OWN
from seos import references as R

OWN_TYPE = {"rules": OWN["rules.py"], "seconds": 5, "objective": "minimize"}
CFG = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config" / "default.yaml").read_text())
PROB = {"code": OWN["generator.py"], "type": OWN_TYPE, "solver": OWN["solver.py"]}


def cfg(**refs):
    return CFG | {"references": CFG["references"] | refs}


def book_of(tmp_path, score=1, trial=0, seeds=1, p="P"):
    book = R.Book(tmp_path)
    book.add(p, 0, cfg(pools={"score": score, "trial": trial}, seeds=seeds)["references"])
    return book


def long_run(k, objective, seed=0, **x):
    return {"problem": "P", "algorithm": R.SOLVER, "key": k, "seed": seed, "seconds": 1200, "status": "ok", "objective": objective,
            "instance_hash": f"P-{k}"} | x


def alg_run(a, k, objective, **x):
    return {"problem": "P", "algorithm": a, "key": k, "round": 2, "status": "ok", "objective": objective, "instance_hash": f"P-{k}"} | x


def test_instances_are_fixed_and_every_long_run_is_asked_for_once(tmp_path):
    book, c = R.Book(tmp_path), cfg(pools={"score": 3, "trial": 2}, seeds=2)["references"]
    pools = book.add("P", 4, c)["pools"]
    assert [len(pools[x]) for x in R.POOLS] == [3, 2] and len({s for v in pools.values() for s in v}) == 5
    assert R.Book(tmp_path).add("P", 9, c)["pools"] == pools                                  # fixed once made
    assert book.add("Q", 1, c, seeds=[5, 6, 7, 8, 9])["pools"] == {"score": [5, 6, 7], "trial": [8, 9]}      # as the check made them
    first = book.pending("P")
    assert len(first) == 10 and {t["seconds"] for t in first} == {1200} and {t["seed"] for t in first} == {0, 1}
    book.note_reference("j", [t | long_run(t["key"], 100.0 + t["seed"], t["seed"], objective_short=110.0) for t in first[:-1]], 5)
    assert book.pending("P") == first[-1:]
    again = [long_run("score/0", 1.0)]
    assert book.note_reference("j", again, 5) == set() and book.best("P", "score/0") == 100.0       # a job counts once
    assert book.get("P")["best"]["score/0"]["source"] == R.SOLVER and book.solver_short("P") == pytest.approx(0.1)
    assert R.Book(tmp_path).pending("P") == first[-1:]


def test_runs_that_keep_failing_are_not_asked_for_forever(tmp_path):
    book = book_of(tmp_path, score=2, seeds=2)
    for n in range(R.TRIES):
        tasks = book.pending("P")
        assert len(tasks) == 4
        book.note_reference(f"job{n}", [t | {"status": ["failed", "lost"][n % 2]} for t in tasks], 1)
    assert book.pending("P") == [] and book.best("P", "score/0") is None and book.solver_short("P") is None


def test_algorithms_that_beat_the_reference_raise_the_bar(tmp_path):
    book = book_of(tmp_path)
    book.note_reference("j", [long_run("score/0", 100.0)], 1)
    assert R.regret(110.0, book.best("P", "score/0")) == pytest.approx(0.1)
    assert book.note_runs([alg_run("A", "score/0", 90.0)]) == {"P"} and R.Book(tmp_path).best("P", "score/0") == 90.0
    assert R.regret(None, 90.0, "failed") == R.regret(None, 90.0) == R.regret(1000.0, 90.0) == 1.0 and R.regret(80.0, 90.0) == 0.0
    assert R.regret(-90.0, -100.0) == pytest.approx(0.1)                                      # a type to be maximised


def test_an_illegitimate_algorithm_no_longer_sets_the_bar(tmp_path):
    book = book_of(tmp_path)
    book.note_reference("j", [long_run("score/0", 100.0)], 1)
    book.note_runs([alg_run("A", "score/0", 95.0), alg_run("CHEAT", "score/0", 1.0)])
    assert book.best("P", "score/0") == 1.0
    assert book.drop({"CHEAT"}) == {"P"} and book.best("P", "score/0") == 95.0
    assert book.note_runs([alg_run("B", "score/0", 90.0, instance_hash="other")]) == set()    # another instance


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")   # the process "ends" in a thread
def test_reference_jobs_run_in_the_background_and_are_collected(tmp_path):
    """A job outlives the process that submitted it: a later one waits for it. A job lost as a whole is counted."""
    book = book_of(tmp_path / "book")
    asked, held = [], []

    class Jobs:
        def submit(self, job, bundle, limit, cores):
            asked.append((job, cores, limit))
            if job == "away":
                raise RuntimeError("cluster away")
            assert bundle["algorithms"] == {R.SOLVER: {"code": PROB["solver"], "solver": True}} and bundle["instances"] == {"P": seeds}
            return {"job": job, "tasks": bundle["runs"]}

        def wait(self, h):
            if h["job"] == "lost":
                raise RuntimeError("node failed")
            if h["job"] == "held":
                held.append(h)
                raise SystemExit                       # the process ends while it waits
            return {"runs": [long_run(t["key"], 100.0, t["seed"]) for t in h["tasks"]]}
    bg = R.Background(Jobs(), tmp_path / "results", cfg(cores=64))
    tasks, seeds = book.pending("P"), book.instances("P")
    assert bg.submit("P", PROB, tasks, seeds, "away")
    bg.wait()
    assert not list((tmp_path / "results").glob("*")) and bg.collect(book, 1) == set()      # not submitted: nothing left
    assert bg.submit("P", PROB, tasks, seeds, "lost")
    bg.wait()
    assert bg.collect(book, 1) == {"P"} and book.get("P")["tries"] == {"score/0#0": 1}
    assert bg.submit("P", PROB, tasks, seeds, "held")
    bg.wait()
    assert (tmp_path / "results" / "held.handle.json").exists() and held
    later = R.Background(Jobs(), tmp_path / "results", cfg(cores=64))                    # a new process
    Jobs.wait = lambda self, h: {"runs": [long_run(t["key"], 100.0, t["seed"]) for t in h["tasks"]]}
    later.resume()
    later.wait()
    assert not (tmp_path / "results" / "held.handle.json").exists()
    assert later.collect(book, 2) == {"P"} and book.pending("P") == [] and asked[0][1] == len(tasks)
