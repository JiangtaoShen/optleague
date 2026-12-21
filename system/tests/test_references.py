"""Fixed instances, long references, the checks of a new problem, and the checks of a plan."""
import json
import pathlib
import time

import pytest
import yaml

from own_type import OWN
from seos import dashboard, governance
from seos import references as R
from seos.worker import main

OWN_TYPE = {"rules": OWN["rules.py"], "seconds": 5, "objective": "minimize"}
CFG = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config" / "default.yaml").read_text())
PROB = {"class": "SC.WCT", "tier": "fast", "code": OWN["generator.py"], "type": OWN_TYPE, "solver": OWN["solver.py"]}


class Pool:
    def apply_async(self, fn, args):
        answer = fn(*args)
        return type("Job", (), {"get": lambda self, timeout: answer})()


def cfg(**refs):
    return CFG | {"references": CFG["references"] | refs}


def test_the_worker_runs_a_problems_solver_short_and_long(monkeypatch):
    monkeypatch.setattr(main, "END", time.time() + 99)
    tasks = [{"key": "P|score/0", "problem": "P", "pool_key": "score/0", "seed": 5, "kind": "short", "seconds": None, "solver_seed": 0},
             {"key": "P|score/0", "problem": "P", "pool_key": "score/0", "seed": 5, "kind": "long", "seconds": 1, "solver_seed": 1},
             {"key": "P|score/1", "problem": "P", "pool_key": "score/1", "seed": 6, "kind": "long", "seconds": 1, "solver_seed": 1}]
    rows, busy = main.references(Pool(), {"problems": {"P": PROB}, "tasks": tasks})
    assert [r["status"] for r in rows] == ["ok"] * 3 and busy > 0
    assert rows[0]["instance_hash"] == rows[1]["instance_hash"] != rows[2]["instance_hash"]
    assert rows[0]["objective"] == rows[1]["objective"] > 0 and rows[1]["seconds"] == 1     # the solver is exact on this type
    late = [t | {"seconds": 500} for t in tasks[1:2]]
    assert main.references(Pool(), {"problems": {"P": PROB}, "tasks": late})[0][0]["status"] == "not_run"


def runs(p, k, kind, objective, half=None, seconds=600, seed=0, **x):
    return {"problem": p, "pool_key": k, "kind": kind, "status": "ok", "objective": objective, "objective50": half,
            "seconds": seconds, "solver_seed": seed, "instance_hash": f"{p}-{k}"} | x


def test_pools_and_what_still_has_to_run(tmp_path):
    book, c = R.Book(tmp_path), cfg(pools={"score": 3, "trial": 2, "holdout": 1}, seeds=2, extend_seeds=4)
    b = book.add("P", 4, c["references"]["pools"])
    seeds = [s for v in b["pools"].values() for s in v]
    assert [len(b["pools"][x]) for x in R.POOLS] == [3, 2, 1] and len(set(seeds)) == 6
    assert R.Book(tmp_path).add("P", 9, c["references"]["pools"])["pools"] == b["pools"]       # fixed once made
    first = book.pending("P", c, has_solver=True)
    assert sum(t["kind"] == "short" for t in first) == 6 and sum(t["kind"] == "long" for t in first) == 12
    assert {t["seconds"] for t in first if t["kind"] == "long"} == {600}
    rows = [runs("P", k, "long", 100.0, half=100.0) for k, _ in book.instances("P")]
    rows[0] = runs("P", "score/0", "long", 100.0, half=110.0)                                 # still improving at the end
    rows += [runs("P", k, "short", 105.0, seconds=1) for k, _ in book.instances("P")]
    book.note_reference("job1", rows, 5)
    book.note_reference("job1", rows, 5)                                                     # a job counts once
    assert len(book.get("P")["long"]["score/0"]["runs"]) == 1
    later = book.pending("P", c, has_solver=True)
    assert [(t["pool_key"], t["seconds"]) for t in later] == [("score/0", 1800)] * 4 and book.complete("P")
    assert book.best("P", "score/1") == 100.0 and book.get("P")["best"]["score/1"]["source"] == "reference"


def test_runs_that_keep_failing_are_not_asked_for_forever(tmp_path):
    book, c = R.Book(tmp_path), cfg(pools={"score": 2, "trial": 0, "holdout": 0}, seeds=2)
    book.add("P", 1, c["references"]["pools"])
    for n in range(R.FAILED_TRIES):
        rows = [t | {"status": "failed", "objective": None} for t in book.pending("P", c, has_solver=True) if t["pool_key"] == "score/0"]
        book.note_reference(f"job{n}", rows, 1)
    left = book.pending("P", c, has_solver=True)
    assert {t["pool_key"] for t in left} == {"score/1"} and not book.complete("P")


def test_algorithms_that_beat_the_reference_raise_the_bar_and_regret_follows(tmp_path):
    book = R.Book(tmp_path)
    book.add("P", 0, {"score": 1, "trial": 0, "holdout": 0})
    book.note_reference("j", [runs("P", "score/0", "long", 100.0)], 1)
    alg = {"problem": "P", "pool_key": "score/0", "status": "ok", "algorithm": "A", "round": 2}
    assert R.with_regret(book, [alg | {"objective": 110.0}])[0]["regret"] == pytest.approx(0.1)
    assert book.note_runs([alg | {"objective": 90.0}]) == {"P"}
    assert R.Book(tmp_path).best("P", "score/0") == 90.0
    assert R.with_regret(book, [alg | {"objective": 110.0}, alg | {"status": "failed", "objective": None}])[1]["regret"] == 1.0
    assert book.best_by_hash() == {"P-score/0": 90.0}
    known = dashboard.known_best([], {}, book.best_by_hash())
    assert known == {"P-score/0": 90.0}


def test_a_lower_bound_is_shown_but_never_the_best_known(tmp_path):
    book, c = R.Book(tmp_path), cfg()
    book.add("P", 0, {"score": 1, "trial": 0, "holdout": 0})
    book.note_reference("j", [runs("P", "score/0", "long", 40.0, half=None, bound=True)], 1)
    assert book.best("P", "score/0") is None and book.get("P")["bounds"] == {"score/0": 40.0}
    assert book.pending("P", c, has_solver=False) == [] and book.complete("P")


def test_interval_check(tmp_path):
    c = cfg(least_gain=0.002, short_within=0.10)
    for short, passed, word in ((100.05, False, "at least"), (130.0, False, "at most"), (104.0, True, "")):
        book = R.Book(tmp_path / str(short))
        book.add("P", 0, {"score": 2, "trial": 0, "holdout": 0})
        assert book.interval("P", c) is None                                                # not all runs in yet
        book.note_reference("j", [runs("P", k, kind, o) for k in ("score/0", "score/1") for kind, o in (("long", 100.0), ("short", short))], 1)
        out = book.interval("P", c)
        assert out["passed"] is passed and word in out["reason"]


def test_headroom_check(tmp_path):
    book, c = R.Book(tmp_path), cfg(headroom=0.05)
    book.add("P", 0, {"score": 2, "trial": 0, "holdout": 0})
    book.note_reference("j", [runs("P", k, "long", 100.0) for k in ("score/0", "score/1")], 1)
    r = lambda a, k, o: {"problem": "P", "pool_key": k, "algorithm": a, "status": "ok", "objective": o, "round": 1}
    out = R.headroom(book, "P", [r("A", "score/0", 101.0), r("A", "score/1", 103.0), r("B", "score/0", 150.0), r("B", "score/1", 150.0)], c)
    assert out["strongest"] == "A" and not out["passed"] and "5%" in out["reason"]
    assert R.headroom(book, "P", [r("B", "score/0", 110.0), r("B", "score/1", 110.0)], c)["passed"]
    assert R.headroom(book, "Q", [], c) is None


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")   # the process "ends" in a thread
def test_reference_jobs_run_in_the_background_and_are_collected(tmp_path):
    """A job outlives the process that submitted it: a later one waits for it. A job lost as a whole is counted."""
    book = R.Book(tmp_path / "book")
    book.add("P", 0, {"score": 1, "trial": 0, "holdout": 0})
    asked, held = [], []

    class Jobs:
        def submit(self, job, bundle, limit, cores):
            asked.append((job, cores, limit))
            if job == "away":
                raise RuntimeError("cluster away")
            return {"job": job, "tasks": bundle["tasks"]}

        def wait(self, h):
            if h["job"] == "lost":
                raise RuntimeError("node failed")
            if h["job"] == "held":
                held.append(h)
                raise SystemExit                       # the process ends while it waits
            return {"runs": [runs("P", t["pool_key"], t["kind"], 100.0, seconds=t["seconds"], seed=t["solver_seed"],
                                  stage=t["stage"]) for t in h["tasks"]]}
    bg = R.Background(Jobs(), tmp_path / "results", cfg(cores=64))
    tasks = book.pending("P", CFG, has_solver=False)
    assert bg.submit("P", PROB, tasks, "away")
    bg.wait()
    assert not list((tmp_path / "results").glob("*")) and bg.collect(book, 1) == set()      # not submitted: nothing left
    assert bg.submit("P", PROB, tasks, "lost")
    bg.wait()
    assert bg.collect(book, 1) == {"P"} and book.get("P")["failed"]["score/0"] == {"lost": 1}
    assert bg.submit("P", PROB, tasks, "held")
    bg.wait()
    assert (tmp_path / "results" / "held.handle.json").exists() and held
    later = R.Background(Jobs(), tmp_path / "results", cfg(cores=64))                    # a new process
    Jobs.wait = lambda self, h: {"runs": [runs("P", t["pool_key"], t["kind"], 100.0, seconds=t["seconds"]) for t in h["tasks"]]}
    later.resume()
    later.wait()
    assert not (tmp_path / "results" / "held.handle.json").exists()
    assert later.collect(book, 2) == {"P"} and book.complete("P") and asked[0][1] == len(tasks)


def test_lost_jobs_and_failed_extensions_are_given_up_in_time(tmp_path):
    book, c = R.Book(tmp_path), cfg(pools={"score": 1, "trial": 0, "holdout": 0}, seeds=2, extend_seeds=4)
    book.add("P", 1, c["references"]["pools"])
    book.note_reference("j0", [runs("P", "score/0", "long", 100.0, half=120.0)], 1)              # still improving: extend
    for n in range(R.FAILED_TRIES):
        rows = [t | {"status": "failed", "objective": None} for t in book.pending("P", c, has_solver=False)]
        assert rows and all(t["stage"] == "extend" for t in rows)
        book.note_reference(f"e{n}", rows, 1)
    assert book.pending("P", c, has_solver=False) == [] and book.complete("P")                # the first long run stays
    other = R.Book(tmp_path / "b")
    other.add("P", 1, c["references"]["pools"])
    for n in range(R.LOST_TRIES):
        other.note_reference(f"l{n}", [t | {"status": "lost"} for t in other.pending("P", c, has_solver=True)], 1)
    assert other.pending("P", c, has_solver=True) == []
    assert other.interval("P", c)["passed"] is False                                         # given up on every instance


def test_an_illegitimate_algorithm_no_longer_sets_the_bar(tmp_path):
    book = R.Book(tmp_path)
    book.add("P", 0, {"score": 1, "trial": 0, "holdout": 0})
    book.note_reference("j", [runs("P", "score/0", "long", 100.0)], 1)
    alg = {"problem": "P", "pool_key": "score/0", "status": "ok", "round": 2, "instance_hash": "P-score/0"}
    book.note_runs([alg | {"algorithm": "A", "objective": 95.0}, alg | {"algorithm": "CHEAT", "objective": 1.0}])
    assert book.best("P", "score/0") == 1.0
    assert book.drop({"CHEAT"}) == {"P"} and book.best("P", "score/0") == 95.0
    assert book.note_runs([alg | {"algorithm": "B", "objective": 90.0, "instance_hash": "other"}]) == set()   # another instance


def plan_league():
    return {"states": {"AA.X": "open", "BB.Y": "open", "CC.Z": "open", "DD.W": "closed", "EE.V": "plateau"},
            "entries": {"problem": {"AA.X": ["P1", "P2"], "BB.Y": ["P3"], "EE.V": ["P4"]},
                        "algorithm": {"AA.X": ["A1", "A2"], "BB.Y": ["A3", "A4"], "EE.V": ["A5"]}},
            "newest": {"problem": {"AA.X": "P2", "BB.Y": "P3", "EE.V": "P4"}, "algorithm": {"AA.X": "A2", "BB.Y": "A4", "EE.V": "A5"}}}


GOOD = {"focus": [{"type": "AA.X", "reason": "moving"}, {"type": "BB.Y", "reason": "due"}],
        "opponents": {"AA.X": {"problem": ["P1"], "algorithm": ["A1", "A2"]}, "BB.Y": {"problem": ["P3"], "algorithm": ["A3"]}},
        "revisit": None, "new_type": {"open": False, "reason": "enough open"},
        "states": [{"type": "CC.Z", "to": "plateau", "evidence": "progress 0.001 for 3 iterations"}],
        "requests": {"problem": ["harder instances"], "algorithm": []}, "reasons": "AA.X still moves; BB.Y is due."}


def check(plan, league=None, last=None):
    return governance.check_plan(plan, league or plan_league(), CFG, last)


def test_a_complete_plan_passes_and_is_taken_as_it_is():
    errors, plan = check(GOOD)
    assert errors == [] and plan["focus"] == ["AA.X", "BB.Y"] and plan["new_type"] is False and plan["revisit"] is None
    assert plan["opponents"]["AA.X"] == {"problem": ["P1"], "algorithm": ["A1", "A2"]}
    assert plan["states"] == [{"type": "CC.Z", "from": "open", "to": "plateau", "evidence": "progress 0.001 for 3 iterations"}]
    assert plan["requests"] == {"problem": ["harder instances"], "algorithm": []}
    errors, plan = check(GOOD | {"revisit": {"type": "EE.V", "reason": "ten rounds"}, "opponents": GOOD["opponents"] | {"EE.V": {"problem": ["P4"], "algorithm": ["A5"]}}})
    assert errors == [] and plan["revisit"] == "EE.V" and plan["opponents"]["EE.V"]["problem"] == ["P4"]


def test_what_is_wrong_is_kept_out_and_the_last_plan_fills_in():
    errors, plan = check(None, last={"focus": ["BB.Y", "AA.X"]})
    assert errors[0] == "outbox/plan.json is missing or is not a JSON object" and plan["focus"] == ["BB.Y", "AA.X"]
    errors, plan = check(GOOD | {"focus": [{"type": "DD.W", "reason": "x"}, {"type": "AA.X", "reason": "x"}], "states": []},
                         last={"focus": ["CC.Z"]})
    assert plan["focus"] == ["AA.X", "CC.Z"] and any("DD.W is not an open type" in e for e in errors)
    errors, plan = check(GOOD | {"states": [{"type": "AA.X", "to": "plateau", "evidence": "flat"}], "focus": GOOD["focus"]})
    assert any("AA.X is not an open type" in e for e in errors) and "AA.X" not in plan["focus"]   # states change first


@pytest.mark.parametrize("change,word", [
    ({"focus": [{"type": "AA.X", "reason": "x"}]}, "must name 2 types"),
    ({"focus": [{"type": "AA.X", "reason": "x"}, {"type": "DD.W", "reason": "x"}]}, "DD.W is not an open type"),
    ({"focus": [{"type": "AA.X", "reason": "x"}, {"type": "BB.Y"}]}, "give a reason for BB.Y"),
    ({"opponents": {"AA.X": {"problem": ["P1"], "algorithm": ["A2"]}, "BB.Y": {"problem": ["P3"], "algorithm": ["A3"]}}}, "older entry besides the newest, A2"),
    ({"opponents": {"AA.X": {"problem": ["P1"], "algorithm": ["A3"]}, "BB.Y": {"problem": ["P3"], "algorithm": ["A3"]}}}, "not playable entries of AA.X"),
    ({"opponents": {"AA.X": {"problem": ["P1"], "algorithm": ["A1"]}}}, "BB.Y is missing"),
    ({"opponents": {"AA.X": {"problem": ["P1"], "algorithm": []}, "BB.Y": {"problem": ["P3"], "algorithm": ["A3"]}}}, "needs at least one entry"),
    ({"new_type": True}, '"new_type" must be'),
    ({"new_type": {"open": True, "reason": "x"}}, ""),
    ({"states": [{"type": "CC.Z", "to": "mastered", "evidence": "x"}]}, '"to" among'),
    ({"states": [{"type": "CC.Z", "to": "plateau"}]}, "needs evidence"),
    ({"states": [{"type": "DD.W", "to": "open", "evidence": "new idea"}]}, "does not open again"),
    ({"requests": {"problem": ["a", "b", "c", "d"]}}, "at most 3 for the problem side"),
    ({"revisit": {"type": "AA.X", "reason": "x"}}, "naming a type in plateau"),
    ({"reasons": ""}, '"reasons" is missing')])
def test_a_plan_is_sent_back_with_what_is_wrong(change, word):
    errors, _ = check(GOOD | change)
    assert (word in " | ".join(errors)) if word else errors == []


def test_revisit_must_be_given_even_as_null():
    missing = dict(GOOD)
    del missing["revisit"]
    assert any("revisit" in e for e in check(missing)[0])


def test_a_new_type_only_while_few_are_open():
    league = plan_league()
    league["states"]["EE.V"] = "open"
    league["states"]["FF.U"] = "open"
    errors, plan = check(GOOD | {"new_type": {"open": True, "reason": "x"}}, league)
    assert any("fewer than 4" in e for e in errors) and plan["new_type"] is False
    assert check(GOOD | {"new_type": {"open": True, "reason": "x"}})[1]["new_type"] is True
    assert json.dumps(GOOD)                                                                    # the plan is plain JSON


def test_a_plateau_type_opens_again_only_where_there_is_room_and_types_must_be_names():
    league = plan_league()
    league["states"] |= {"FF.U": "open"}                                         # four open: the limit
    errors, plan = check(GOOD | {"states": [{"type": "EE.V", "to": "open", "evidence": "a new idea"}]}, league)
    assert any("EE.V cannot open again" in e for e in errors) and plan["states"] == []
    errors, _ = check(GOOD | {"states": [{"type": ["AA.X"], "to": "plateau", "evidence": "flat"}]})
    assert any("needs a known type" in e for e in errors)                        # a list is no type, and no crash
    errors, _ = check(GOOD | {"revisit": {"type": ["EE.V"], "reason": "x"}})
    assert errors


def test_no_new_type_in_a_league_of_fixed_types():
    errors, plan = governance.check_plan(GOOD | {"new_type": {"open": True, "reason": "x"}}, plan_league(),
                                         CFG | {"new_types": False})
    assert plan["new_type"] is False and any("no new types" in e for e in errors)
