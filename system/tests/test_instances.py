"""Fixed instances and the runs of the problems' own solvers on them."""
import pathlib

import yaml

from seos import instances as I

CFG = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config" / "default.yaml").read_text())["instances"]


def solved(k, objective, seed=0):
    return {"problem": "P", "key": k, "seed": seed, "status": "ok", "objective": objective}


def test_instances_are_fixed_and_every_run_of_the_solver_is_asked_for_once(tmp_path):
    book, c = I.Book(tmp_path), CFG | {"pools": {"score": 3, "trial": 2}, "seeds": 2}
    pools = book.add("P", 4, c)["pools"]
    assert [len(pools[x]) for x in I.POOLS] == [3, 2] and len({s for v in pools.values() for s in v}) == 5
    assert I.Book(tmp_path).add("P", 9, c)["pools"] == pools                                  # fixed once made
    assert book.add("Q", 1, c, seeds=[5, 6, 7, 8, 9])["pools"] == {"score": [5, 6, 7], "trial": [8, 9]}      # as the check made them
    first = book.pending("P")
    assert len(first) == 10 and {t["seconds"] for t in first} == {180} and {t["seed"] for t in first} == {0, 1}
    book.note([solved(t["key"], 100.0 + t["seed"], t["seed"]) for t in first[:-1]] + [first[-1] | {"status": "not_run"}])
    assert book.pending("P") == first[-1:] and "trial/1#1" not in book.get("P")["tries"]            # the time did not reach it
    assert book.solver("P", "score/0") == 100.0                                                     # the best of its runs
    book.note([solved("score/0", 1.0)])
    assert I.Book(tmp_path).solver("P", "score/0") == 100.0 and I.Book(tmp_path).pending("P") == first[-1:]      # made once, for good


def test_runs_that_keep_failing_are_not_asked_for_forever(tmp_path):
    book = I.Book(tmp_path)
    book.add("P", 0, CFG | {"pools": {"score": 2, "trial": 0}, "seeds": 2})
    for _ in range(I.TRIES):
        assert len(book.pending("P")) == 4
        book.note([t | {"status": "failed"} for t in book.pending("P")])
    assert book.pending("P") == [] and book.solver("P", "score/0") is None
