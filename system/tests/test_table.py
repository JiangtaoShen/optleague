"""The table, the metrics, and the checks of a plan of the Meta-Agent."""
import csv
import io
import json
import pathlib

import pytest
import yaml

from seos import governance, table
from seos import references as R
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


def league(tmp_path, runs=()):
    """Two problems, PRB-1 of the league and PRB-2 of round 1, and three algorithms: the simple one, one of round 1 and one of
    round 2. Two score instances a problem, whose best known is 100."""
    book = R.Book(tmp_path)
    for p in ("PRB-1", "PRB-2"):
        book.add(p, 0, CFG["references"] | {"pools": {"score": 2, "trial": 1}, "seeds": 1})
        book.note_reference("j" + p, [{"problem": p, "key": k, "seed": 0, "status": "ok", "objective": 100.0, "instance_hash": p + k,
                                       "objective_short": 102.0} for k in book.instances(p)], 0)
    lib = {"problem": Lib([("PRB-1", 0, "seed"), ("PRB-2", 1, "create")]),
           "algorithm": Lib([("ALG-1", 0, "seed"), ("ALG-2", 1, "create"), ("ALG-3", 2, "refine")])}
    rows = [run(p, a, i, o) for p, a, *objectives in runs for i, o in enumerate(objectives)]
    return Table(lib, book, Types, rows, {"AA.X": 1}, 3), book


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
    assert t.cell("PRB-1", "ALG-1") == pytest.approx(0.3) and t.cell("PRB-1", "ALG-2") is None
    blanks = t.blanks("AA.X")
    assert [(p, a) for p, a, _ in blanks[:2]] == [("PRB-1", "ALG-3"), ("PRB-2", "ALG-3")]
    assert len(blanks) == 5 and ("PRB-1", "ALG-2", ["score/1"]) in blanks
    t, _ = league(tmp_path, FULL)
    assert t.blanks("AA.X") == [] and t.cell("PRB-2", "ALG-1") == pytest.approx((0.3 + 1) / 2)       # a failed run counts 1
    t.runs[("PRB-1", "ALG-1")].pop("score/0")
    t.lib["algorithm"].cards["ALG-3"]["status"] = "rejected"
    assert [b[:2] for b in t.blanks("AA.X")] == [("PRB-1", "ALG-1")] and "ALG-3" not in str(t.page("AA.X"))


def test_a_metric_rereads_the_runs_and_the_raw_regret_stays(tmp_path):
    t, book = league(tmp_path, [("PRB-1", "ALG-1", (150, 130, 110), (120, 110, 100))])
    book.get("PRB-1")
    assert t.cell("PRB-1", "ALG-1") == pytest.approx(0.05) == t.regret("PRB-1", "ALG-1")
    for metric, want in (((1, 0.2, "mean"), 0.25), ((0.5, 0.5, "mean"), 0.4), ((0.1, 0.2, "mean"), 1.0), ((1, 0.001, "mean"), 0.5)):
        table.set_metric(book, "PRB-1", 3, dict(zip(("time", "scale", "over"), metric)) | {"reason": "x"})
        assert t.cell("PRB-1", "ALG-1") == pytest.approx(want) and t.regret("PRB-1", "ALG-1") == pytest.approx(0.05)
    assert len(R.Book(tmp_path).get("PRB-1")["metrics"]) == 1                                    # the last one of a round
    many = [0.0] * 8 + [0.1, 0.2, 0.3]
    assert table.score(many, table.UNSET | {"over": "worst"}) == pytest.approx(0.2)
    assert table.score(many, table.UNSET) == pytest.approx(0.6 / 11)


def test_the_numbers_of_a_page(tmp_path):
    t, book = league(tmp_path, FULL)
    assert t.first_answer("PRB-1") is None                               # one of the league's own first problems
    assert t.first_answer("PRB-2") == pytest.approx(0.2)                 # ALG-3 of round 2: ALG-2 of the same round had not seen it
    table.set_metric(book, "PRB-2", 2, {"time": 1, "scale": 0.4, "over": "mean", "reason": "x"})
    assert t.first_answer("PRB-2") == pytest.approx(0.5)
    table.set_metric(book, "PRB-2", 3, {"time": 1, "scale": 0.2, "over": "mean", "reason": "tighter"})
    assert t.first_answer("PRB-2") == pytest.approx(0.5) and t.cell("PRB-2", "ALG-3") == pytest.approx(0.75)    # nothing earned by it
    assert t.last_gain("PRB-1") == pytest.approx(0.1 - 0.03)
    assert t.iterations("AA.X") == 2 and t.strongest("AA.X", 2) == ["ALG-3", "ALG-2"]
    (line,) = t.overview()
    assert set(line) == set(table.OVERVIEW) and line["problems"] == 2 and line["rounds_since_chosen"] == 2
    assert line["gap"] == pytest.approx((0.03 + 0.75) / 2) and line["regret"] == pytest.approx((0.03 + 0.2) / 2)
    page = {r["problem"]: r for r in csv.DictReader(io.StringIO(table.files(t)["AA.X.csv"]))}
    assert page["PRB-2"]["metric"] == "time 1, scale 0.2, mean" and page["PRB-1"]["metric"] == "not set"
    assert page["PRB-1"]["solver_short"] == "0.02" and page["PRB-1"]["references"] == "complete" and page["(regret)"]["ALG-3"] == "0.115"
    assert [r["reason"] for r in csv.DictReader(io.StringIO(table.files(t)["metrics.csv"]))] == ["x", "tighter"]
    evidence = t.evidence("algorithm")
    assert evidence["ALG-1"]["failed"] == 1 and evidence["ALG-3"] == {"score": 0.39, "regret": 0.115, "runs": 4, "failed": 0}
    assert t.evidence("problem")["PRB-2"]["score"] == 0.5


def test_the_workbook_shows_the_same_table(tmp_path):
    from openpyxl import load_workbook
    t, _ = league(tmp_path / "book", FULL)
    table.workbook(t, tmp_path / "table.xlsx")
    wb = load_workbook(tmp_path / "table.xlsx")
    assert wb.sheetnames == ["Overview", "AA.X", "Metrics"]
    plain = lambda v: None if v == "" else round(v, 9) if isinstance(v, float) else v
    shown = [[plain(c.value) for c in row] for row in wb["AA.X"].iter_rows()]
    assert shown == [[plain(v) for v in line] for line in t.page("AA.X")] and wb["Overview"]["A2"].value == "AA.X"
    empty, _ = league(tmp_path / "other")
    table.workbook(empty, tmp_path / "table.xlsx")                      # nothing has run yet
    assert load_workbook(tmp_path / "table.xlsx")["AA.X"]["E4"].value is None


# ---------- the plan ----------
SET = {"round": 1, "time": 1, "scale": 0.1, "over": "mean", "reason": "x"}


def plan_league(iterations=3, unset=()):
    problems = {"AA.X": ["P1", "P2"], "BB.Y": ["P3"], "CC.Z": ["P4", "P5", "P6", "P7"]}
    return {"types": {"AA.X": 5, "BB.Y": iterations, "CC.Z": 3}, "problems": {c: {p: None if p in unset else SET for p in ps} for c, ps in problems.items()}}


GOOD = {"types": [{"type": "AA.X", "reason": "moving"}, {"type": "BB.Y", "reason": "due"}],
        "metrics": [{"problem": "P1", "time": 1, "scale": 0.02, "over": "worst", "reason": "best score 0.03"}],
        "requests": {"problem": ["harder instances"], "algorithm": []}, "verdicts": []}


def check(plan, last=None, cfg=CFG, **x):
    return governance.check_plan(plan, plan_league(**x), cfg, last)


def test_a_complete_plan_passes_and_is_taken_as_it_is():
    errors, plan = check(GOOD)
    assert errors == [] and plan == {"types": ["AA.X", "BB.Y"], "new_type": False, "reasons": {"AA.X": "moving", "BB.Y": "due"},
                                     "metrics": GOOD["metrics"], "requests": GOOD["requests"]}
    assert json.dumps(plan)


def test_what_is_wrong_is_kept_out_and_the_last_plan_fills_in():
    errors, plan = check(None, last={"types": ["CC.Z", "GONE"]})
    assert errors[0] == "outbox/plan.json is missing or is not a JSON object" and plan["types"] == ["CC.Z", "AA.X"]
    errors, plan = check(GOOD | {"types": [{"type": "DD.W", "reason": "x"}, {"type": "BB.Y", "reason": "x"}]})
    assert plan["types"] == ["BB.Y", "AA.X"] and any("DD.W is not an open type" in e for e in errors)


@pytest.mark.parametrize("change,word", [
    ({"types": [{"type": "AA.X", "reason": "x"}]}, "must name 2 different types"),
    ({"types": []}, "must name 2 different types"),
    ({"types": [{"type": "AA.X", "reason": "x"}] * 2}, "must name 2 different types"),
    ({"types": ["AA.X", "BB.Y"]}, '"types" must be a list of'),
    ({"types": [{"type": "AA.X", "reason": "x"}, {"type": "BB.Y"}]}, "give a reason for BB.Y"),
    ({"metrics": {}}, '"metrics" must be a list'),
    ({"metrics": [{"problem": ["P1"]}]}, "names no problem"),
    ({"metrics": [{"problem": "P9", "time": 1, "scale": 1, "over": "mean", "reason": "x"}]}, "names no problem"),
    ({"metrics": [{"problem": "P1", "time": 0.2, "scale": 1, "over": "mean", "reason": "x"}]}, "time must be one of 1, 0.5, 0.1"),
    ({"metrics": [{"problem": "P1", "time": 1, "scale": 0, "over": "mean", "reason": "x"}]}, "scale a number from 0.001 to 1"),
    ({"metrics": [{"problem": "P1", "time": True, "scale": 1, "over": "mean", "reason": "x"}]}, "time must be one of"),
    ({"metrics": [{"problem": "P1", "time": 1, "scale": 1, "over": "best", "reason": "x"}]}, "over one of mean, worst"),
    ({"metrics": [{"problem": "P1", "time": 1, "scale": 1, "over": "mean"}]}, "give a reason from the data"),
    ({"metrics": [{"problem": "P1", "time": 0.5, "scale": 1, "over": "mean", "reason": "x"}]}, "at most 30% may be, here 0"),
    ({"requests": {"problem": ["a", "b", "c", "d"]}}, "at most 3 for the problem side"),
    ({"requests": []}, '"requests" must be')])
def test_a_plan_is_sent_back_with_what_is_wrong(change, word):
    errors, _ = check(GOOD | change)
    assert word in " | ".join(errors), errors


def test_every_problem_of_the_round_gets_a_metric():
    errors, plan = check(GOOD, unset=("P2", "P4"))
    assert [e for e in errors if "P2 has none yet" in e] and not any("P4" in e for e in errors)        # P4's type is not played
    assert check(GOOD | {"metrics": [SET | {"problem": "P2"}]}, unset=("P2", "P4"))[0] == []


def test_early_scoring_stays_the_exception():
    early = [{"problem": p, "time": 0.1, "scale": 0.1, "over": "mean", "reason": "quick answers"} for p in ("P4", "P5")]
    assert check(GOOD | {"metrics": early[:1]})[0] == []                 # one of the four problems of CC.Z
    errors, plan = check(GOOD | {"metrics": early})
    assert "2 of the 4 problems of CC.Z" in errors[0] and [m["time"] for m in plan["metrics"]] == [0.1, 1]


def test_a_new_type_only_after_enough_iterations_of_every_type():
    new = GOOD | {"types": [{"type": "new", "reason": "all worked through"}, {"type": "AA.X", "reason": "x"}]}
    errors, plan = check(new)
    assert errors == [] and plan["new_type"] is True and plan["types"] == ["AA.X"]
    errors, plan = check(new, iterations=2)
    assert "BB.Y has 2" in errors[0] and plan["new_type"] is False and plan["types"] == ["AA.X", "BB.Y"]
    errors, plan = check(new, cfg=CFG | {"new_types": False})
    assert "this league has none" in errors[0] and plan["new_type"] is False
    nothing = {"types": {}, "problems": {}}
    errors, plan = governance.check_plan({"types": [{"type": "new", "reason": "x"}], "requests": {}}, nothing, CFG)
    assert errors == [] and plan["new_type"] and plan["types"] == []


def test_a_plan_is_in_english():
    errors, plan = check(GOOD | {"requests": {"problem": ["\u66f4\u96be"], "algorithm": ["faster"]}})
    assert "in English" in errors[0] and plan["requests"] == {"problem": [], "algorithm": ["faster"]}


ROOT = pathlib.Path(__file__).parents[1]


def test_the_whole_system_is_in_english():
    files = [p for d in ("seos", "prompts", "config", "seeds", "hpc", "tests") for p in (ROOT / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [ROOT / f for f in ("run.py", "evaluate.py", "README.md")]
    assert len(files) > 50 and [p.as_posix() for p in files if foreign(p.read_text(encoding="utf-8", errors="replace"))] == []
