"""The table and the checks of a plan of the Meta-Agent."""
import csv
import io
import json
import pathlib

import pytest
import yaml

from seos import governance, metric, table
from seos import instances as R
from seos.files import foreign
from seos.table import Table

CFG = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config" / "default.yaml").read_text())


class Lib:
    def __init__(self, cards):
        self.cards = {i: {"id": i, "class": "AA.X", "name": i.lower(), "round": t, "mode": mode, "status": "active"} for i, t, mode in cards}


class Types:
    @staticmethod
    def open():
        return ["AA.X"]

    @staticmethod
    def title(cls):
        return "a type"

    @staticmethod
    def sign(cls):
        return 1


def league(tmp_path, runs=()):
    """Two problems, PRB-1 of the league and PRB-2 of round 1, and three algorithms: the simple one, one of round 1 and one of
    round 2. Two score instances a problem, on which the solver reached 100."""
    book = R.Book(tmp_path)
    for p in ("PRB-1", "PRB-2"):
        book.add(p, 0, CFG["instances"] | {"pools": {"score": 2, "trial": 1}, "seeds": 1})
        book.note([{"problem": p, "key": k, "seed": 0, "status": "ok", "objective": 100.0} for k in book.instances(p)])
    lib = {"problem": Lib([("PRB-1", 0, "seed"), ("PRB-2", 1, "create")]),
           "algorithm": Lib([("ALG-1", 0, "seed"), ("ALG-2", 1, "create"), ("ALG-3", 2, "refine")])}
    rows = [run(p, a, i, o) for p, a, *objectives in runs for i, o in enumerate(objectives)]
    return Table(lib, book, Types, rows, {"algorithm": {"AA.X": [0, 1, 2]}, "problem": {"AA.X": [0, 1]}}), book


def run(p, a, i, objective, **x):
    """objective: of the whole run, or (at a tenth, at half, at the end), or None for a failed run."""
    o10, o50, o = objective if isinstance(objective, tuple) else (objective,) * 3
    return {"round": 1, "problem": p, "algorithm": a, "key": f"score/{i}", "status": "ok" if o else "failed", "objective": o, "objective50": o50,
            "objective10": o10} | x


FULL = [("PRB-1", "ALG-1", 120, 140), ("PRB-1", "ALG-2", 110, 110), ("PRB-1", "ALG-3", 102, 104),
        ("PRB-2", "ALG-1", 130, None), ("PRB-2", "ALG-2", 125, 125), ("PRB-2", "ALG-3", 110, 130)]


def test_cells_and_blanks(tmp_path):
    """A cell is blank until all its instances have run, and the blanks are what a match has to run, newest entries first."""
    t, _ = league(tmp_path, [("PRB-1", "ALG-1", 120, 140), ("PRB-1", "ALG-2", 110)])
    assert t.gap("PRB-1", "ALG-1") == pytest.approx(0.3) and t.gap("PRB-1", "ALG-2") is None
    blanks = t.blanks("AA.X")
    assert [(p, a) for p, a, _ in blanks[:2]] == [("PRB-1", "ALG-3"), ("PRB-2", "ALG-3")]
    assert len(blanks) == 5 and ("PRB-1", "ALG-2", ["score/1"]) in blanks
    t, _ = league(tmp_path, FULL)
    assert t.blanks("AA.X") == [] and t.gap("PRB-2", "ALG-1") == pytest.approx((0.3 + 1) / 2)       # a failed run counts 1
    t.runs[("PRB-1", "ALG-1")].pop("score/0")
    t.lib["algorithm"].cards["ALG-3"]["status"] = "rejected"
    assert [b[:2] for b in t.blanks("AA.X")] == [("PRB-1", "ALG-1")] and "ALG-3" not in str(t.page("AA.X"))


def test_a_page_holds_raw_results(tmp_path):
    t, book = league(tmp_path, FULL)
    page = lambda: {r[0]: dict(zip(t.page("AA.X")[0], r)) for r in t.page("AA.X")[1:]}
    was = page()
    assert t.page("AA.X")[0][0] == "problem (lower is better)" and [was["PRB-1"][f"ALG-{i}"] for i in (1, 2, 3)] == [130, 110, 103]
    assert was["PRB-1"]["solver"] == 100 and was["PRB-2"]["ALG-1"] == "1 failed, else 130"
    t.runs[("PRB-1", "ALG-2")].pop("score/0")
    t.runs[("PRB-1", "ALG-1")]["score/0"] |= {"status": "na", "objective": None}
    assert page()["PRB-1"]["ALG-2"] is None and page()["PRB-1"]["ALG-1"] == "N/A"
    t.types = type("Up", (Types,), {"sign": staticmethod(lambda cls: -1)})
    t.runs[("PRB-1", "ALG-3")] = {f"score/{i}": run("PRB-1", "ALG-3", i, -50.0) for i in (0, 1)}
    assert t.page("AA.X")[0][0] == "problem (higher is better)" and page()["PRB-1"]["ALG-3"] == 50
    assert set(table.files(t)) == {"overview.csv", "AA.X.csv"}


def test_the_numbers_of_a_page(tmp_path):
    t, book = league(tmp_path, FULL)
    assert t.opened("PRB-1") is None                                     # one of the league's own first problems
    assert t.opened("PRB-2") == pytest.approx(0.65)                      # what ALG-1 left on it; ALG-2 came with it, not before it
    assert [t.answers(p) for p in ("PRB-1", "PRB-2")] == [2, 1]
    assert t.gains("ALG-3")["PRB-1"] == pytest.approx(0.07) and t.gains("ALG-3")["PRB-2"] == pytest.approx(0.05)             # over ALG-2
    assert t.gains("ALG-1") == {} and t.champion("PRB-2") == "ALG-3" and t.best_on("ALG-3") == 2
    assert t.strongest("AA.X") == ["ALG-3", "ALG-2", "ALG-1"] and t.hardest("AA.X") == ["PRB-2", "PRB-1"]
    (line,) = t.overview()
    assert set(line) == set(table.OVERVIEW) and line["problems"] == line["algorithms"] == 2
    assert line["gap"] == pytest.approx((0.03 + 0.2) / 2) and line["unanswered"] == 0
    assert line["gains"] == "round 1: 0.4; round 2: 0.07" and line["opened"] == "round 1: 0.65"
    page = {r["problem (lower is better)"]: r for r in csv.DictReader(io.StringIO(table.files(t)["AA.X.csv"]))}
    assert page["PRB-1"]["solver"] == "100" and page["PRB-1"]["gap"] == "0.03" and page["PRB-2"]["ALG-3"] == "120"
    assert page["(best on)"]["ALG-3"] == "2" and list(page["PRB-1"])[-2:] == ["solver", "gap"]


def test_an_algorithm_may_beat_the_solver(tmp_path):
    """There is no floor at the solver: the gap goes below 0, and what is better still is a gain. Nothing else moves."""
    t, _ = league(tmp_path, FULL)
    before = t.gap("PRB-1", "ALG-1"), t.gap("PRB-1", "ALG-2")
    for i in (0, 1):
        t.runs[("PRB-1", "ALG-3")][f"score/{i}"] |= {"objective": 80.0}
    assert t.gap("PRB-1", "ALG-3") == pytest.approx(-0.2) and t.gains("ALG-3")["PRB-1"] == pytest.approx(0.3)
    assert (t.gap("PRB-1", "ALG-1"), t.gap("PRB-1", "ALG-2")) == before


def test_what_the_rounds_of_a_side_brought(tmp_path):
    t, book = league(tmp_path, FULL)
    t.chosen = {"algorithm": {"AA.X": [0, 1, 2, 3, 5]}, "problem": {"AA.X": [0, 1, 2, 3]}}        # nothing came of rounds 3 and 5
    assert t.overview()[0]["gains"] == "round 2: 0.07; round 3: -; round 5: -"
    for i in (0, 1):                                                       # what came in round 2 is no better than what there was
        t.runs[("PRB-1", "ALG-3")][f"score/{i}"] |= {"objective": 110.0}
        t.runs[("PRB-2", "ALG-3")][f"score/{i}"] |= {"objective": 125.0}
    assert t.gains("ALG-3") == {"PRB-1": 0.0, "PRB-2": 0.0} and t.overview()[0]["gains"].startswith("round 2: 0;")
    t.runs[("PRB-2", "ALG-2")]["score/0"] |= {"status": "failed", "objective": None}
    assert t.gains("ALG-3")["PRB-2"] == pytest.approx(0.375)               # a solution where there was none


def test_a_row_has_no_gaps_before_its_solver_has_run(tmp_path):
    t, book = league(tmp_path, FULL)
    b = book.get("PRB-2")
    b["runs"].pop("trial/0#0")
    assert t.gap("PRB-2", "ALG-1") is None and t.opened("PRB-2") is None and t.gap("PRB-1", "ALG-1") is not None and t.blanks("AA.X") == []
    assert t.hardest("AA.X")[0] == "PRB-2" or t.answers("PRB-2") > 0
    b["tries"]["trial/0#0"] = R.TRIES                                      # one that never gives a result is not waited for
    assert t.gap("PRB-2", "ALG-1") is not None


def test_a_problem_an_algorithm_is_not_made_for_is_no_result(tmp_path):
    """N/A counts neither for nor against an algorithm, and its runs are not asked for again."""
    t, _ = league(tmp_path, FULL)
    t.runs[("PRB-2", "ALG-3")]["score/1"] |= {"status": "na", "objective": None}
    assert t.gap("PRB-2", "ALG-3") is None and t.shown("PRB-2", "ALG-3") == "N/A" and t.blanks("AA.X") == []
    assert t.column("ALG-3") == t.gap("PRB-1", "ALG-3") and t.champion("PRB-2") == "ALG-2"
    assert [x[5] for x in t.page("AA.X") if x[0] == "PRB-2"] == ["N/A"]


def test_the_problems_nobody_worked_on_come_first(tmp_path):
    t, _ = league(tmp_path, FULL)
    t.lib["problem"].cards["PRB-2"]["round"] = 2                         # as new as the newest algorithm
    t.runs[("PRB-1", "ALG-3")] = t.runs[("PRB-1", "ALG-1")]
    assert t.hardest("AA.X") == ["PRB-2", "PRB-1"] and t.answers("PRB-2") == 0


def test_the_workbook_shows_the_same_table(tmp_path):
    from openpyxl import load_workbook
    t, _ = league(tmp_path / "book", FULL)
    table.workbook(t, tmp_path / "table.xlsx")
    wb = load_workbook(tmp_path / "table.xlsx")
    assert wb.sheetnames == ["Overview", "AA.X"]
    plain = lambda v: None if v == "" else round(v, 9) if isinstance(v, float) else v
    shown = [[plain(c.value) for c in row] for row in wb["AA.X"].iter_rows()]
    assert shown == [[plain(v) for v in line] for line in t.page("AA.X")] and wb["Overview"]["A2"].value == "AA.X"
    empty, _ = league(tmp_path / "other")
    table.workbook(empty, tmp_path / "table.xlsx")                      # nothing has run yet
    assert load_workbook(tmp_path / "table.xlsx")["AA.X"]["D4"].value is None


# ---------- the plan ----------
def plan_league():
    problems = {"AA.X": ["P1", "P2"], "BB.Y": ["P3"], "CC.Z": ["P4", "P5", "P6", "P7", "P8", "P9"]}
    return {c: {"algorithm": ps[::-1], "problem": [f"A{c[0]}{n}" for n in range(1, 7)]} for c, ps in problems.items()}


ALG = {"type": "AA.X", "metric": {"P1": {"weight": 1}}, "trials": 5, "reason": "stalled"}
PRB = {"type": "BB.Y", "metric": {"AB1": {"weight": 1}, "AB2": {"weight": 1}}, "trials": 10, "reason": "the best two"}
GOOD = {"algorithm": ALG, "problem": PRB, "verdicts": []}
NEW = {"type": "new", "trials": 7, "reason": "little left to teach"}


def check(plan, last=None, cfg=CFG):
    return governance.check_plan(plan, plan_league(), cfg, last)


def counts(**weights):
    return {i: {"weight": w} for i, w in weights.items()}


def test_a_complete_plan_passes_and_is_taken_as_it_is():
    errors, plan = check(GOOD)
    usual = {"at": 1, "over": "mean"}
    assert errors == [] and plan == {"pages": {"algorithm": "AA.X", "problem": "BB.Y"}, "new_type": False, "trials": {"algorithm": 5, "problem": 10}, "reasons": {"algorithm": "stalled", "problem": "the best two"},
                                     "metric": {"algorithm": {"P1": {"weight": 1} | usual}, "problem": {"AB1": {"weight": 0.5} | usual, "AB2": {"weight": 0.5} | usual}}}
    assert json.dumps(plan)


def test_the_metric_of_a_plan():
    """The weights of a side sum to 1; what is left out or wrong is the usual rule."""
    errors, plan = check(GOOD | {"algorithm": ALG | {"metric": {"P1": {"weight": 0.2}, "P2": {"weight": 0.6, "at": 0.5, "over": "worst"}}}})
    assert errors == [] and list(plan["metric"]["algorithm"].items()) == [("P2", {"weight": 0.75, "at": 0.5, "over": "worst"}), ("P1", {"weight": 0.25, "at": 1, "over": "mean"})]
    for more, word in (({"at": 0.3}, '"at" must be one of 1, 0.5, 0.1'), ({"at": True}, '"at" must be one of'), ({"over": ["mean"]}, '"over" must be one of mean, worst'),
                       ({"base": "solver"}, "it has no base")):
        errors, plan = check(GOOD | {"algorithm": ALG | {"metric": {"P1": {"weight": 1} | more}}})
        assert len(errors) == 1 and word in errors[0] and plan["metric"]["algorithm"] == {"P1": {"weight": 1, "at": 1, "over": "mean"}}, (more, errors)


def test_the_gap_of_a_run():
    run = {"status": "ok", "objective": 90.0, "objective50": 110.0, "objective10": None}
    assert metric.gap(run, 100.0) == pytest.approx(-0.1) and metric.gap(run, 100.0, 0.5) == pytest.approx(0.1)
    assert metric.gap(run, 100.0, 0.1) == 1 == metric.gap({"status": "failed"}, 100.0) and metric.gap({"status": "na"}, 100.0) is None is metric.gap(run, None)
    assert metric.gap(run | {"objective": 900.0}, 100.0) == 1 and metric.gap(run | {"objective": -90.0}, -100.0) == pytest.approx(0.1)       # a type to be maximised
    values = [0.0, 0.1, 0.2, 0.3, 0.4]
    assert metric.over(values, {"over": "mean"}) == pytest.approx(0.2) and metric.over(values, {"over": "worst"}) == pytest.approx(0.3)
    assert metric.weighted([(0.5, 1), (0.25, 0)]) == pytest.approx(2 / 3) and metric.weighted([]) is None


def test_what_is_wrong_is_kept_out_and_the_table_fills_in():
    errors, plan = check(None, last={"pages": {"algorithm": "CC.Z", "problem": None}})
    assert errors[0] == "outbox/plan.json is missing or is not a JSON object" and plan["pages"] == {"algorithm": "CC.Z", "problem": "AA.X"}
    assert {s: list(x) for s, x in plan["metric"].items()} == {"algorithm": ["P9", "P8", "P7", "P6", "P5"], "problem": ["AA1", "AA2", "AA3", "AA4", "AA5"]}
    assert {x["weight"] for x in plan["metric"]["problem"].values()} == {0.2}
    errors, plan = check(GOOD | {"problem": PRB | {"type": "DD.W"}}, last={"pages": {"algorithm": "GONE", "problem": "GONE"}})
    assert plan["pages"] == {"algorithm": "AA.X", "problem": "AA.X"} and any('"DD.W" is not an open type' in e for e in errors)
    errors, plan = check(GOOD | {"algorithm": ALG | {"metric": counts(P3=1, P2=1)}})
    assert "P3 is none that may play" in errors[0] and list(plan["metric"]["algorithm"]) == ["P2"]


def test_a_page_with_nothing_to_work_against_is_no_page():
    """The solver of its only problem has not run yet."""
    league = plan_league() | {"BB.Y": {"algorithm": [], "problem": ["AB1", "AB2"]}}
    errors, plan = governance.check_plan(GOOD | {"algorithm": ALG | {"type": "BB.Y"}}, league, CFG)
    assert '"BB.Y" is not an open type with problems to work against' in errors[0] and plan["pages"] == {"algorithm": "AA.X", "problem": "BB.Y"}


@pytest.mark.parametrize("change,word", [
    ({"algorithm": ALG | {"type": ["AA.X"]}}, "is not an open type"),
    ({"algorithm": NEW}, '"new" is not an open type'),
    ({"algorithm": ["P1"]}, "is not an open type"),
    ({"problem": NEW | {"reason": " "}}, '"problem": give a reason from the table'),
    ({"algorithm": ALG | {"metric": ["P1"]}}, "must name 1 to 5 problems of AA.X"),
    ({"problem": PRB | {"metric": {}}}, "must name 1 to 5 algorithms of BB.Y"),
    ({"problem": PRB | {"metric": counts(AA1=1)}}, "AA1 is none that may play"),
    ({"problem": PRB | {"metric": counts(AB1=1, AB2=1, AB3=1, AB4=1, AB5=1, AB6=1)}}, "must name 1 to 5"),
    ({"algorithm": {k: v for k, v in ALG.items() if k != "reason"}}, '"algorithm": give a reason from the table'),
    ({"algorithm": ALG | {"trials": 4}}, '"algorithm": "trials" must be a whole number from 5 to 10'),
    ({"problem": PRB | {"trials": 11}}, '"problem": "trials" must be a whole number from 5 to 10'),
    ({"problem": NEW | {"trials": 7.5}}, '"problem": "trials" must be a whole number'),
    ({"algorithm": {k: v for k, v in ALG.items() if k != "trials"}}, '"algorithm": "trials" must be a whole number'),
    ({"algorithm": ALG | {"metric": counts(P1=0, P2=1)}}, 'in the metric of P1, "weight" must be a number above 0'),
    ({"algorithm": ALG | {"metric": counts(P1=True)}}, 'in the metric of P1, "weight" must be a number above 0'),
    ({"algorithm": ALG | {"metric": counts(P1="high")}}, 'in the metric of P1, "weight" must be a number above 0'),
    ({"algorithm": ALG | {"metric": counts(P1=float("nan"))}}, 'in the metric of P1, "weight" must be a number above 0')])
def test_a_plan_is_sent_back_with_what_is_wrong(change, word):
    errors, _ = check(GOOD | change)
    assert word in " | ".join(errors), errors


def test_a_new_type_beside_the_page_of_the_algorithm_side():
    """The problem side defines it and has no metric; the algorithm side goes on."""
    errors, plan = check(GOOD | {"problem": NEW})
    assert errors == [] and plan["new_type"] is True and plan["pages"] == {"algorithm": "AA.X", "problem": None} and list(plan["metric"]["algorithm"]) == ["P1"] and plan["metric"]["problem"] == {}
    errors, plan = check(GOOD | {"problem": NEW}, cfg=CFG | {"new_types": False})
    assert '"new" is not an open type' in errors[0] and plan["new_type"] is False and len(plan["metric"]["problem"]) == 5
    errors, plan = governance.check_plan({}, {}, CFG)                    # nothing is open: only a new type is left
    assert errors == [] and plan["new_type"] and plan["pages"] == {"algorithm": None, "problem": None} and plan["metric"] == {"algorithm": {}, "problem": {}}
    assert plan["trials"] == {"algorithm": 0, "problem": 10}


def test_a_plan_is_in_english():
    errors, plan = check(GOOD | {"algorithm": ALG | {"reason": "\u66f4\u96be"}})
    assert "in English" in errors[0] and plan["reasons"]["algorithm"] == ""


ROOT = pathlib.Path(__file__).parents[1]


def test_the_whole_system_is_in_english():
    files = [p for d in ("seos", "prompts", "config", "seeds", "hpc", "tests") for p in (ROOT / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [ROOT / f for f in ("run.py", "evaluate.py", "README.md")]
    assert len(files) > 50 and [p.as_posix() for p in files if foreign(p.read_text(encoding="utf-8", errors="replace"))] == []
