"""Whole rounds with scripted agents, trusted code and the local backend."""
import csv
import gzip
import json
import re
import shutil
import subprocess
import tarfile
import time

import pytest
import yaml
from scipy import stats

from own_type import OWN, TYPE
from scripted import ALG, BETTER, README, TSP, Scripted, define, draft, iterate, open_system
from seos import ids, kb, lint, loop, outbox, table, tasks, views
from seos.agents import AgentResult, ClaudeAgents, lab_tool, paths_read, price, read_transcript, this_call
from seos.files import read_jsonl, write
from seos.worker.host import PACKED
from seos.lint import check_draft
from seos.store import Store
from seos.clock import Clock
from seos.transport import ClusterUnavailable, JobFailed, Slurm, sizes
from seos.trial import TrialDesk, beyond_noise


def counts(weights):
    return {i: {"weight": w} for i, w in weights.items()}


def weights(plan):
    """{side: {entry: weight}} of a plan."""
    return {side: {i: rule["weight"] for i, rule in m.items()} for side, m in plan["metric"].items()}


def last_plan(agents):
    """What the Meta-Agent saw in its last planning call, not in a second try."""
    return [c for c in agents.seen["meta"] if c["task"].startswith("# Round")][-1]


def play_round(s):
    t = s.state["round"]
    while s.state["round"] == t:
        s.step()
    return s.store.read("rounds")[-1]


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    """Round 0 takes a while, so it is played once and copied."""
    path = tmp_path_factory.mktemp("seeded") / "run"
    play_round(open_system(path, Scripted()))
    return path


@pytest.fixture
def setup(seeded, tmp_path):
    shutil.copytree(seeded, tmp_path / "run")
    agents = Scripted()
    return (lambda: open_system(tmp_path / "run", agents)), agents


def archived(s, t):
    """name -> content of every file archived for a round."""
    with tarfile.open(s.store.archive / f"round_{t:05d}.tar.gz") as tar:
        return {m.name.split("/", 1)[1]: tar.extractfile(m).read().decode() for m in tar.getmembers() if m.isfile()}


def test_two_rounds(setup):
    """Each round one page, and on it one new problem and one new algorithm, whose cells are filled at once."""
    make, agents = setup
    s = make()
    assert len(s.rows) == 4 and all(r["status"] == "ok" and r["key"].startswith("score/") for r in s.rows), s.rows
    assert all(s.book.get(p) for p in s.lib["problem"].cards) and (s.store.path / loop.TABLE).exists()
    first = {side: next(i for i in s.lib[side].cards if "TSP" in i) for side in s.lib}
    rec = play_round(s)
    assert rec["plan"]["pages"] == {"algorithm": "RT.TSP", "problem": "RT.TSP"} and rec["plan_errors"] == []
    assert weights(rec["plan"]) == {"algorithm": {first["problem"]: 1}, "problem": {first["algorithm"]: 1}}
    assert rec["first_check_failures"]["problem"] == {} and "README.md needs" in str(rec["first_check_failures"]["algorithm"]["good"])
    (new_p,), (new_a,) = rec["new_entries"]["problem"], rec["new_entries"]["algorithm"]       # the repaired entry is in
    rows = [r for r in s.rows if r["round"] == 1]
    assert {(r["problem"], r["algorithm"]) for r in rows} == {(new_p, new_a), (new_p, first["algorithm"]), (first["problem"], new_a)}
    assert s.table().blanks("RT.TSP") == [] and rec["match"] == {"runs": 6, "left_blank": 0, "why_blank": [], "solver_runs": 4, "solver_runs_failed": 0}
    assert s.book.pending(new_p) == [] and rec["match"]["solver_runs"] == 4      # its solver ran in the same match
    page = s.table()
    assert page.gains(new_a)[first["problem"]] > 0 and page.opened(new_p) is not None and page.champion(first["problem"]) == new_a

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # each sees its targets with code, and the page
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/targets/{opp}.*\.py$", k) for k in seen)
        assert {"inbox/table/RT.TSP.csv", "inbox/types.csv"} <= set(seen) and not {"inbox/table/RT.CVRP.csv", "inbox/table/overview.csv", "inbox/brief.md"} & set(seen)
        assert not any(k.endswith("solver.py") for k in seen if k.startswith("inbox"))
    assert "inbox/types/RT.TSP.rules.py" in agents.seen["algorithm_generator"][0]
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {x for p in s.lib["problem"].cards for x in s.book.instances(p).values()}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent

    s = make()                                                           # from disk; then void one entry
    verdict = {"id": new_p, "legitimate": False, "reason": "test"}
    agents.verdicts = [verdict, {**verdict, "legitimate": True}, {**verdict, "id": "PRB-RT-TSP-000099-X"}, "junk", {"id": 3}]
    agents.plan = {"algorithm": {"metric": counts({first["problem"]: 0.5, new_p: 0.5}), "reason": "both"}, "problem": {"metric": counts({new_a: 1}), "reason": "the best"}}
    rec = play_round(s)
    assert rec["verdicts"] == [verdict] and weights(rec["plan"])["algorithm"] == {first["problem"]: 1}        # voided in the same plan
    asked = last_plan(agents)["task"].split("## Judge")[1].split("## Write")[0]
    assert all(i in asked for i in (new_p, new_a)) and f"{new_p}/generator.py" in asked and f"{new_p}/solver.py" in asked
    assert new_a not in s.state["judged"] and new_p in s.state["judged"]
    assert s.lib["problem"].cards[new_p]["status"] == "rejected"
    assert not any(new_p in k for k in agents.seen["algorithm_generator"][-1] if k.startswith("inbox/targets"))
    assert all(r["problem"] != new_p for r in s.rows if r["round"] == 2)
    assert make().state["round"] == 3


def test_a_side_hears_what_came_of_its_entry_and_its_trials(setup):
    make, agents = setup
    s = make()

    def trouble(role, task):
        if role == "problem_generator" and task.startswith("# Round 1"):
            return AgentResult("ok", 0.1)
    agents.trouble = trouble
    rec = play_round(s)
    assert "0 of the 2 trials were done" in str(s.state["reports"]["problem"]["errors"]) and rec["new_entries"]["problem"] == []
    after = agents.seen["algorithm_generator"][-1]
    log = yaml.safe_load(after["inbox/trials.yaml"])
    assert [x["change"] for x in log] == ["one more move", "one more move again"] and all("of the best so far: better, beyond noise" in x["result"] for x in log)
    results = after["inbox/results/RT.TSP.csv"].splitlines()
    assert results[0].startswith("round,problem,algorithm,instance,status,gap,gap10") and all(",score/" in x for x in results[1:])
    assert {x.split(",")[0] for x in results[1:]} == {"1"} and "inbox/table/RT.TSP.csv" in after
    play_round(s)
    seen = {side: next(x for x in agents.seen[f"{side}_generator"] if x["task"].startswith("# Round 2")).get("inbox/feedback.yaml") for side in s.side}
    assert seen["algorithm"] is None and "0 of the 2 trials" in seen["problem"]        # an entry that was repaired is in
    reports = yaml.safe_load(last_plan(agents)["inbox/reports.yaml"])
    assert reports["algorithm"]["entered"] == rec["new_entries"]["algorithm"][0] and reports["algorithm"]["trials"][1]["change"] == "one more move again"
    assert reports["problem"]["entered"] is None and reports["problem"]["errors"] == ["0 of the 2 trials were done; the draft stays in outbox/ to go on with"]


def test_each_side_works_on_its_own_page(setup):
    """The Meta-Agent may send them to different ones: each sees its own only, may enter there only, and the match fills both."""
    make, agents = setup
    s = make()
    cvrp = next(i for i in s.lib["problem"].cards if "CVRP" in i)
    agents.plan = {"algorithm": {"type": "RT.CVRP", "metric": counts({cvrp: 1})}}
    rec = play_round(s)
    assert rec["plan"]["pages"] == {"algorithm": "RT.CVRP", "problem": "RT.TSP"} and weights(rec["plan"])["algorithm"] == {cvrp: 1}
    mine, theirs = agents.seen["algorithm_generator"][0], agents.seen["problem_generator"][0]
    assert "inbox/table/RT.CVRP.csv" in mine and "inbox/table/RT.TSP.csv" not in mine and "Your type this round is RT.CVRP" in mine["task"]
    assert "inbox/table/RT.TSP.csv" in theirs and "inbox/table/RT.CVRP.csv" not in theirs and "Your type this round is RT.TSP" in theirs["task"]
    assert "your type this round is RT.CVRP, not RT.TSP" in str(agents.trials) + str(s.state["reports"]["algorithm"]["errors"])     # the scripted one writes for the TSP
    (new,) = rec["new_entries"]["problem"]
    assert rec["new_entries"]["algorithm"] == [] and s.table().blanks("RT.TSP", "RT.CVRP") == [] and s.table().opened(new) is not None
    assert s.state["chosen"] == {"algorithm": {"RT.CVRP": [0, 1], "RT.TSP": [0]}, "problem": {"RT.CVRP": [0], "RT.TSP": [0, 1]}}
    (line,) = [x for x in s.table().overview() if x["type"] == "RT.CVRP"]
    assert line["gains"] == "round 1: -" and line["opened"] == ""


def test_the_metric_of_the_plan_rules_the_trials(setup):
    """It makes the number of the trials and is told to the sides, without the reasons; the table keeps raw results."""
    make, agents = setup
    s = make()
    play_round(s)
    (new,) = (i for i, c in s.lib["problem"].cards.items() if c["round"] == 1)
    alg = s.table().strongest("RT.TSP")[0]
    page = s.table().page("RT.TSP")
    agents.plan = {"algorithm": {"metric": {new: {"weight": 1, "over": "worst"}}, "reason": "a secret"}, "problem": {"metric": {alg: {"weight": 1, "at": 0.1}}}}
    rec = play_round(s)
    assert rec["plan"]["metric"] == {"algorithm": {new: {"weight": 1, "at": 1, "over": "worst"}}, "problem": {alg: {"weight": 1, "at": 0.1, "over": "mean"}}}
    task = {side: next(x["task"] for x in agents.seen[f"{side}_generator"] if x["task"].startswith("# Round 2")) for side in s.side}
    assert f"- {new}: weight 1, gap at the end of the time, mean of the 3 worst instances" in task["algorithm"] and "a secret" not in str(agents.seen["algorithm_generator"])
    assert f"- {alg}: weight 1, gap after a tenth of the time, mean of all instances" in task["problem"]
    rows = [x for x in csv.DictReader(agents.said[0].splitlines()) if x["algorithm"] == alg]
    number = float(re.search(rf"# {alg} \(weight 1\): gap ([\d.e-]+)", agents.said[0])[1])
    assert number == pytest.approx(sum(float(x["gap10"]) for x in rows) / len(rows), rel=0.01) and rec["trials"]["problem"][0]["least"] == pytest.approx(number, rel=0.01)
    cells = lambda lines: {(x[0], a): v for x in lines if x[0].startswith("PRB") for a, v in zip(lines[0], x) if a.startswith("ALG")}
    now = cells(s.table().page("RT.TSP"))
    assert cells(page) and all(now[k] == v for k, v in cells(page).items())          # no metric changes a raw result


def test_a_refined_entry_is_judged_by_its_changes(setup):
    """Once the parent is judged, a diff with every change stands for the code; until then the code itself is read."""
    make, agents = setup
    s = make()
    play_round(s)
    lib, meta = s.lib["algorithm"], {"class": "RT.TSP", "summary": "test"}
    parent = lib.add(meta | {"name": "first"}, "from lib import ls\nA = 1\n", README["algorithm"], 1, "create", None, {}, modules={"code": {"lib/ls.py": "B = 1\n", "lib/old.py": "C = 1\n"}})
    child = lib.add(meta | {"name": "second"}, "from lib import ls\nA = 1\n", README["algorithm"], 1, "refine", parent, {}, modules={"code": {"lib/ls.py": "B = 2\n"}})
    assert f"{lib.dir(child).as_posix()}/modules/lib/ls.py" in s._files_of(child)
    s.state["judged"].append(parent)
    s.rows += [r | {"algorithm": child} for r in s.rows if "TSP" in r["problem"] and r["round"] == 1][:1]      # it has played
    s.step()
    asked, seen = last_plan(agents)["task"].split("## Judge")[1].split("## Write")[0], last_plan(agents)[f"inbox/changes/{child}.diff"]
    assert f"{child}/README.md" in asked and f"inbox/changes/{child}.diff" in asked and f"{child}/modules" not in asked
    assert all(x in seen for x in ("-B = 1\n+B = 2", "--- parent/modules/lib/old.py", "-C = 1")) and "algorithm.py" not in seen


def test_runs_that_did_not_happen_are_made_up_for(setup, monkeypatch):
    """What a match leaves blank is run the next time the type is played; what has run is never run again."""
    make, _ = setup
    s = make()
    whole = s._match
    monkeypatch.setattr(s, "_match", lambda *asked: [[r | {"status": "not_run", "error": "late"} if n % 2 else r for n, r in enumerate(rows)] for rows in whole(*asked)])
    rec = play_round(s)
    assert rec["match"] == {"runs": 3, "left_blank": 3, "why_blank": ["not_run: late"], "solver_runs": 2, "solver_runs_failed": 0}
    (new,) = rec["new_entries"]["problem"]
    assert s.table().blanks("RT.TSP") and len(s.book.pending(new)) == 2 and s.table().opened(new) is None
    monkeypatch.setattr(s, "_match", whole)
    play_round(s)
    keys = [(r["problem"], r["algorithm"], r["key"]) for r in s.rows]
    assert s.table().blanks("RT.TSP") == [] and len(keys) == len(set(keys)) and s.book.pending(new) == [] and s.table().opened(new) is not None


def algorithm(out, name, moves, parent=None):
    draft(out, name, "RT.TSP", BETTER.replace("MOVES", str(moves)), "algorithm")
    if parent:
        (out / name / "card.yaml").write_text(yaml.safe_dump(yaml.safe_load((out / name / "card.yaml").read_text()) | {"parent": parent}))


def one_side(agents, side, act):
    """This side does act(outbox, trial tool, task) in every round; the other one does nothing."""
    def trouble(role, task):
        if role.endswith("_generator") and task.startswith(("# Round", "# Go on")):
            home = agents.home[role]
            if role.startswith(side):
                act(home / "outbox", agents.tool[role]["trial"], task)
            return AgentResult("ok", 0.1)
    agents.trouble = trouble


@pytest.mark.parametrize("parent", [True, False])
def test_the_card_names_the_parent(setup, parent):
    """The parent is the entry of the side's own library that card.yaml names; a folder no trial ran is a draft."""
    make, agents = setup
    s = make()
    first = next(i for i in s.lib["algorithm"].cards if "TSP" in i)

    def act(out, trial, task):
        algorithm(out, "better", 5, first if parent else "ALG-RT-TSP-000099-X")
        draft(out, "only-a-draft", "RT.TSP", ALG, "algorithm")
        iterate(trial, out, "better")
    one_side(agents, "algorithm", act)
    (new,) = play_round(s)["new_entries"]["algorithm"]
    card, told = s.lib["algorithm"].cards[new], s.state["reports"]["algorithm"]["errors"]
    assert (card["mode"], card["parent"]) == (("refine", first) if parent else ("create", None))
    assert parent and told == [] or "counts as one without a parent" in told[0]
    assert list((s.side["algorithm"] / "outbox").iterdir()) == []        # it is entered: the next round starts from nothing


def test_the_trials_of_a_round(setup):
    """Nothing is undone; after the last trial the best version is the entry, with the modules it imports."""
    make, agents = setup
    s, said, stands = make(), {}, []

    def act(out, trial, task):
        t, code, module = s.state["round"], out / "aaa/algorithm.py", out.parent / "kb/lib/moves.py"
        if t == 1:                                                       # stops early, and again when it is sent back
            if task.startswith("# Round"):
                algorithm(out, "aaa", 3)
                trial({"entry": "aaa", "change": "x"})
        elif t == 2:                                                     # worse than the best there is
            assert code.exists()                                         # the draft waited
            draft(out, "aaa", "RT.TSP", ALG, "algorithm")
            iterate(trial, out, "aaa")
        elif task.startswith("# Round"):
            write(module, "MOVES = 5\n")
            draft(out, "aaa", "RT.TSP", BETTER.replace("list(start(instance, budget_s / 4, seed, report)), MOVES", "list(start(instance, budget_s / 4, seed, report)), lib.moves.MOVES")
                  .replace("import numpy as np", "import lib.moves\nimport numpy as np", 1), "algorithm")
            said["first"] = trial({"entry": "aaa", "change": "five moves"})
            stands.append(code.read_text())
        else:                                                            # sent back: a rewrite that is worse, then one never tried
            write(module, "MOVES = 0\n")
            draft(out, "aaa", "RT.TSP", "import lib.moves\n" + ALG, "algorithm")
            said["last"] = trial({"entry": "aaa", "change": "all anew"})
            stands.append(code.read_text())
            assert module.read_text() == "MOVES = 5\n" and "all trials are made" in agents.tool["algorithm_generator"]["pick"]({"trial": 2})
            algorithm(out, "aaa", 6)
    one_side(agents, "algorithm", act)
    for why in ("1 of the 2 trials were done", "not lower than that of the best algorithms so far"):
        rec = play_round(s)
        assert rec["new_entries"]["algorithm"] == [] and why in str(s.state["reports"]["algorithm"]["errors"]), (why, s.state["reports"])
    rec = play_round(s)
    assert "# trial 1: your entry as it stands" in said["first"] and "# trial 2: your entry stays that of trial 1" in said["last"], said
    assert "Trials done: 2 of 2. The version of trial 1 is your entry" in said["last"] and "algorithm_generator_on" in rec["agents"]
    (new,) = rec["new_entries"]["algorithm"]
    assert stands[0] == stands[1] and "lib.moves.MOVES" in str(s.lib["algorithm"].code(new)) and "MOVES = 5" in str(s.lib["algorithm"].code(new))
    assert [(x["best"], x["parent"]) for x in rec["trials"]["algorithm"]] == [(True, None), (False, 1)]


def test_a_side_picks_the_parent_of_its_next_version(setup):
    """Any version tried in the round, not only the best, or none; without a choice it goes on from the last one."""
    make, agents = setup
    s, seen, said, refused = make(), [], [], []
    s.cfg["governance"]["trials"] = [2, 4]
    agents.plan = {"algorithm": {"trials": 4}}

    def act(out, trial, task):
        code, pick = out / "aaa/algorithm.py", agents.tool["algorithm_generator"]["pick"]
        said.extend(pick(x) for x in ({"trial": 1}, {"trial": True}, "junk"))
        algorithm(out, "aaa", 5)
        trial({"entry": "aaa", "change": "five moves"})
        draft(out, "aaa", "RT.TSP", ALG, "algorithm")
        trial({"entry": "aaa", "change": "all anew"})
        seen.append(code.read_text())                                    # worse, and still there
        said.append(pick({"trial": 1}))
        seen.append(code.read_text())
        pick({"trial": 2})
        code.write_text(ALG + "# from the worse one\n")
        trial({"entry": "aaa", "change": "on from the second"})
        refused.extend(trial({"entry": "aaa", "change": "x", "parent": x}) for x in (4, -1, True, "1"))
        code.write_text(ALG + "# from nothing\n")
        trial({"entry": "aaa", "change": "anew", "parent": 0})
        seen.append(code.read_text())
    one_side(agents, "algorithm", act)
    rec = play_round(s)
    assert all(x.startswith("Not done: `trial` must be") for x in said[:3]) and "again as in trial 1" in said[3], said
    assert seen[0] == ALG and seen[1] == seen[2] != ALG                  # after the last trial the best one is back
    assert [x["parent"] for x in rec["trials"]["algorithm"]] == [None, 1, 2, None] and [x["best"] for x in rec["trials"]["algorithm"]] == [True, False, False, False]
    assert len(refused) == 4 and all("`parent` must be" in x for x in refused), refused
    assert s.lib["algorithm"].cards[rec["new_entries"]["algorithm"][0]]["name"] == "aaa"


TINY = """import numpy as np


def generate(seed):
    corners = np.random.default_rng(seed).uniform(0, 1000, (3, 2))
    return {"coords": np.round(np.repeat(corners, 3, axis=0), 3).tolist()}
"""


def test_a_problem_must_leave_its_targets_a_gap(setup):
    """Cities in three places only are no problem for anyone. One the targets do not handle shows nothing."""
    make, agents = setup
    s = make()

    def act(out, trial, task):
        draft(out, "tiny", "RT.TSP", TINY, "problem")
        iterate(trial, out, "tiny")
    one_side(agents, "problem", act)
    rec = play_round(s)
    assert rec["new_entries"]["problem"] == [] and "too easy" in str(s.state["reports"]["problem"]["errors"]) and rec["trials"]["problem"][0]["gap"] < 0.005


def test_an_algorithm_that_does_not_apply_has_no_cell(setup):
    """N/A where it says no; its other cells count, and it is asked only once."""
    make, agents = setup
    s = make()
    play_round(s)
    small = next(i for i, c in s.lib["problem"].cards.items() if c["round"] == 1)

    def act(out, trial, task):
        algorithm(out, "large", 9)
        code = out / "large/algorithm.py"
        code.write_text(code.read_text() + "\ndef applies(instance):\n    return len(instance['coords']) > 100\n")
        iterate(trial, out, "large")
    one_side(agents, "algorithm", act)
    (new,) = play_round(s)["new_entries"]["algorithm"]
    page = s.table()
    assert page.shown(small, new) == "N/A" and page.blanks("RT.TSP") == [] and page.champion(small) != new
    assert ",N/A," in table.files(page)["RT.TSP.csv"]


def test_costs_per_agent(setup):
    make, _ = setup
    s = make()
    play_round(s)
    s.store.charge(round=1, kind="agent", name="09_meta_again", usd=0.5, tokens={"output_tokens": 1500}, cost_complete=False, estimated=True)
    s.store.charge(round=1, kind="agent", name="10_algorithm_generator", usd=0.0, cost_complete=False)
    costs = s.store.costs()
    assert set(costs) == {"meta", "problem_generator", "algorithm_generator", "problem_reflect", "algorithm_reflect"}
    assert costs["problem_generator"]["calls"] == 1 and costs["algorithm_generator"]["calls"] == 3   # write, repair; and one charged above
    assert abs(sum(a["usd"] for a in costs.values()) - s.store.spent()["usd"]) < 1e-6 and s.store.costs(7) == {}
    text = views.costs(costs, 2.0)
    assert "0.51" in text and "1,500" in text and "total" in text and "1 calls were stopped" in text and "1 calls have no price" in text
    table = views.rounds_cost(s.store.by_round(), s.store.read("rounds")).splitlines()
    assert table[0].split()[:3] == ["round", "minutes", "meta"] and table[-1].split()[0] == "1" and len(table) == 3
    assert abs(float(table[-1].split()[-2]) - s.store.spent()["usd"]) < 0.01          # the run's USD so far


def test_a_resumed_call_is_charged_for_itself():
    """total_cost_usd counts the whole conversation; the ledger must count each call once."""
    final = {"total_cost_usd": 0.47, "usage": {"output_tokens": 1e6},
             "model_usage_since_last_result": {"claude-x": {"costUSD": 0.07}}}
    prices = {"claude-x": {"input": 0, "cache_write_5m": 0, "cache_write_1h": 0, "cache_read": 0, "output": 10}}
    assert this_call(final, True, ["claude-x"], prices) == 0.07
    del final["model_usage_since_last_result"]
    assert this_call(final, False, ["claude-x"], prices) == 0.47 and this_call(final, True, ["claude-x"], prices) == 10


def test_price_of_a_call_cut_short():
    """List prices per million tokens; a cache write without a split counts as Claude Code's one-hour cache."""
    prices = {"claude-x": {"input": 2, "cache_write_5m": 2.5, "cache_write_1h": 4, "cache_read": 0.1, "output": 10}}
    u = {"input_tokens": 1e6, "cache_creation_input_tokens": 2e6, "cache_creation": {"ephemeral_5m_input_tokens": 1e6},
         "cache_read_input_tokens": 1e6, "output_tokens": 1e6}
    assert abs(price([("claude-x-20261201", u)], prices) - (2 + 2.5 + 4 + 0.1 + 10)) < 1e-9
    assert price([("claude-y", u)], prices) is None and price([], prices) == 0
    assert views.costs({}, 0).startswith("agent")


def test_trials_accounts_archive(setup):
    make, agents = setup
    s = make()
    rec = play_round(s)
    first, last = agents.trials["first"], agents.trials["last"]
    assert "good,PRB-RT-TSP" in first and ",trial/1,1,ok," in first and "\nALG-RT-TSP" in first and "Trials done: 1 of 2" in first
    assert "\nALG-RT-TSP" not in last and "ALG-RT-TSP" in last and "Trials done: 2 of 2. The version of trial " in last         # the baseline runs once
    assert "time_s,compile_s,note" in first and "numba compiled" not in first
    assert "Not run: trial 1 ran the same code" in agents.trials["same"]
    assert all("Not run: " in agents.trials[k] and "Trials done: 1 of 2" in agents.trials[k] for k in ("same", "outside", "junk"))
    assert "(weight 1): gap " in agents.said[0] and "s, is beaten on " in agents.said[0]
    assert {side: len(x) for side, x in rec["trials"].items()} == {"problem": 2, "algorithm": 2} and not any(r["key"].startswith("trial") for r in s.rows)

    ledger = read_jsonl(s.store.ledger)
    jobs = [r for r in ledger if r["kind"] != "agent"]
    assert {r["kind"] for r in jobs} == {"check", "trial", "match"}
    assert all(0 < r["busy_core_hours"] <= r["core_hours"] * 1.5 for r in jobs)
    files = archived(s, 1)
    calls = {k.split("/")[0] for k in files if "/" in k}
    assert {c[3:] for c in calls} == {"meta", "problem_generator", "algorithm_generator", "algorithm_generator_repair",
                                      "problem_reflect", "algorithm_reflect"}
    assert all(f"{c}/task.md" in files and json.loads(files[f"{c}/result.json"])["status"] == "ok" for c in calls)
    assert {"r00001c1.json", "r00001c2.json", "r00001ta1.json", "r00001m.json"} <= set(files)
    assert "moves one city elsewhere" in files["r00001ta1.json"]         # the tested draft and its result are kept
    assert [p.name for p in s.store.archive.iterdir() if p.is_dir()] == []
    old = s.store._git("show", "round-00001:meta/outbox/plan.json")
    assert json.loads(old)["problem"]["type"] == "RT.TSP"                           # what agents wrote stays in the history


def test_the_plan_sets_how_many_trials_a_side_makes(setup):
    make, agents = setup
    s = make()
    agents.plan = {"problem": {"trials": 3}}
    rec = play_round(s)
    assert {side: len(x) for side, x in rec["trials"].items()} == {"algorithm": 2, "problem": 3} == rec["plan"]["trials"]
    for side, n in rec["plan"]["trials"].items():
        assert f"You make {n} trials this round" in agents.seen[f"{side}_generator"][0]["task"]


def test_a_desk_takes_so_many_requests(setup):
    """What was refused is no trial, but there is an end to that too."""
    make, _ = setup
    s = make()
    prb = next(i for i in s.lib["problem"].cards if "TSP" in i)
    s.state["plan"] |= {"pages": {"algorithm": "RT.TSP", "problem": None}, "metric": {"algorithm": {prb: {"weight": 1, "at": 1, "over": "mean"}}, "problem": {}}, "trials": {"algorithm": 2, "problem": 0}}
    desk, out = TrialDesk(s, "algorithm", 1, Clock(900)), s.side["algorithm"] / "outbox"
    draft(out, "other", "RT.CVRP", ALG, "algorithm")
    draft(out, "fails", "RT.TSP", "def solve(i, b, s, r):\n    return [0]\n", "algorithm")
    said = [desk({"entry": n, "change": "x"}) for n in ("../inbox", "other", next(iter(s.lib["algorithm"].cards)), "fails", "fails", "fails", "fails")]
    assert "is not a draft" in said[0] and "your type this round is RT.TSP, not RT.CVRP" in said[1] and "is not a draft" in said[2]
    assert "does not count as a trial" in said[3] and "the tour must be" in said[3] and "Trials done: 0 of 2" in said[5]
    assert said[6].startswith("Not run: no trials left") and desk.log == []


@pytest.mark.parametrize("side,entry", [("algorithm", 1), ("problem", 3)])
def test_only_a_new_type_is_entered_as_its_last_version(setup, monkeypatch, side, entry):
    """In the same round the algorithm side enters its best version, as always."""
    make, _ = setup
    s = make()
    prb = next(i for i in s.lib["problem"].cards if "TSP" in i)
    s.state["plan"] |= {"pages": {"algorithm": "RT.TSP", "problem": None}, "new_type": True, "trials": {"algorithm": 3, "problem": 3},
                        "metric": {"algorithm": {prb: {"weight": 1, "at": 1, "over": "mean"}}, "problem": {}}}
    desk, values = TrialDesk(s, side, 1, Clock(900)), iter([0.3, 0.1, 0.2])
    monkeypatch.setattr(desk, "_draft", lambda name: ("RT.TSP", f"hash {len(desk.log)}", {}, {}))
    monkeypatch.setattr(desk, f"_{side}", lambda *_: ("rows", {"value": (v := next(values)), "gap": v, "least": v, "weight": 1.0, "result": ""}))
    said = [desk({"entry": "x", "change": f"change {n}"}) for n in range(3)]
    assert desk.best() == entry and f"The version of trial {entry} is your entry" in said[-1]


def test_noise():
    one = lambda d, c=0.95: beyond_noise([(1, d)], c)
    assert one([0.01, 0.012, 0.011, 0.009, 0.01, 0.011]) and not one([0.05, -0.04, 0.01, 0.0, -0.01, 0.0])
    assert one([0.01, 0.01]) and not any(one(x, 0.5) for x in ([], [1.0], [0.0, 0.0], [-0.1, -0.1])) and not beyond_noise([], 0.5)
    assert type(one([0.01, 0.012, 0.011, 0.009])) is bool                # it goes into state.json, which takes no numpy value
    d = [0.05, -0.01, 0.04, 0.03, 0.0, 0.02]                             # one group: the paired t test
    assert all(one(d, c) == (stats.ttest_1samp(d, 0, alternative="greater").pvalue < 1 - c) for c in (0.5, 0.9, 0.95, 0.97, 0.98, 0.99, 0.999))
    good, bad = [0.1, 0.12, 0.11, 0.09], [-0.1, -0.12, -0.11, -0.09]     # what is won on one target can be lost on another
    assert beyond_noise([(0.8, good), (0.2, bad)], 0.95) and not beyond_noise([(0.2, good), (0.8, bad)], 0.95) and not beyond_noise([(0.5, good), (0.5, bad)], 0.95)


def test_the_weights_make_one_number(setup):
    """The weighted gap over the targets; one that is N/A is left out, and an entry that counts on too little of the weight is refused."""
    make, agents = setup
    s = make()
    play_round(s)
    first, small = (next(i for i, c in s.lib["problem"].cards.items() if "TSP" in i and c["round"] == t) for t in (0, 1))
    limit = {"n": 0}

    def act(out, trial, task):
        algorithm(out, "large", 9 + s.state["round"])
        if limit["n"]:
            code = out / "large/algorithm.py"
            code.write_text(code.read_text() + f"\ndef applies(instance):\n    return len(instance['coords']) > {limit['n']}\n")
        iterate(trial, out, "large")
    one_side(agents, "algorithm", act)
    played = {}
    for n, heavy in ((0, small), (100, small), (100, first)):
        limit["n"] = n
        light = first if heavy == small else small
        agents.plan = {"algorithm": {"metric": counts({heavy: 0.9, light: 0.3}), "reason": "x"}, "problem": {"metric": counts({}), "reason": "x"}}
        rec = play_round(s)
        assert weights(rec["plan"])["algorithm"] == {heavy: 0.75, light: 0.25}
        played[n, heavy] = rec["trials"]["algorithm"][-1], rec["new_entries"]["algorithm"], str(s.state["reports"]["algorithm"]["errors"])
    both, declined, light_one = played[0, small], played[100, small], played[100, first]
    parts = {p: float(re.search(rf"{p} \(weight [\d.]+\): gap ([\d.e-]+)", both[0]["result"])[1]) for p in (first, small)}
    assert both[0]["gap"] == pytest.approx(0.75 * parts[small] + 0.25 * parts[first], abs=1e-3) and both[0]["weight"] == 1
    assert declined[0]["weight"] == 0.25 and declined[1] == [] and "25% of the weight only" in declined[2] and "N/A" in declined[0]["result"]
    assert light_one[0]["weight"] == 0.75 and "of the weight only" not in light_one[2]


def test_versions_and_forks(setup, tmp_path):
    """Each round leaves a tag; a new run can start from any of them, with what its solvers had reached then."""
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    assert {"round-00001", "round-00002"} <= set(s.store._git("tag").split()) and "hour-" not in s.store._git("tag")
    store = Store(tmp_path / "forked")
    store.fork(s.store, "round-00001")
    old = open_system(tmp_path / "forked", agents)
    assert old.state["round"] == 2 and len(old.lib["algorithm"].cards) == 3 and all(old.book.get(p) for p in old.lib["problem"].cards)     # as round 1 left it
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 3 == s.state["round"]


def test_meta_agent_steers_the_round(setup):
    """Its pages and metric take effect, and what the sides did comes back to it."""
    make, agents = setup
    s = make()
    play_round(s)
    new = {side: next(i for i, c in s.lib[side].cards.items() if c["round"] == 1) for side in s.lib}
    agents.plan = {"algorithm": {"metric": counts({new["problem"]: 1}), "reason": "the Meta-Agent sees nobody worked on it"},
                   "problem": {"metric": counts({new["algorithm"]: 1}), "reason": "it holds the best scores"}}
    rec = play_round(s)
    assert weights(rec["plan"]) == {"algorithm": {new["problem"]: 1}, "problem": {new["algorithm"]: 1}}
    assert all(e.startswith('"verdicts"') for e in rec["plan_errors"]), rec["plan_errors"]
    task = next(x["task"] for x in agents.seen["algorithm_generator"] if x["task"].startswith("# Round 2"))
    assert f"This is your metric:\n- {new['problem']}: weight 1, gap at the end" in task and "nobody worked on it" not in task
    agents.plan = {"algorithm": {"metric": counts({"PRB-1": 1}), "reason": "x"}}
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "x"} for lib in s.lib.values() for i in lib.cards]
    cvrp = {side: next(i for i in s.lib[side].cards if "CVRP" in i) for side in s.lib}
    agents.plan_back = {"algorithm": {"type": "RT.CVRP", "metric": counts({cvrp["problem"]: 1}), "reason": "x"}, "problem": {"type": "RT.CVRP", "metric": counts({cvrp["algorithm"]: 1}), "reason": "x"}}
    s.step()
    seen = last_plan(agents)
    assert new["problem"] in seen["inbox/last_plan.json"] and "one more move again" in seen["inbox/reports.yaml"]
    assert {"inbox/table/overview.csv", "inbox/table/RT.CVRP.csv", "inbox/types.csv"} <= set(seen)
    back = agents.seen["meta"][-1]["task"]
    assert "PRB-1 is none that may play" in back and set(s.state["plan"]["pages"].values()) == {"RT.CVRP"}
    assert weights(s.state["plan"]) == {"algorithm": {cvrp["problem"]: 1}, "problem": {cvrp["algorithm"]: 1}}


def test_kb_skeleton_health_and_scratch(setup):
    """Each side keeps its kb/ in the skeleton; code reports what is outside it, too long or unused, and deletes
    untouched scratch, which the history keeps."""
    make, agents = setup
    s = make()
    play_round(s)
    kb_dir = s.side["algorithm"] / "kb"
    (kb_dir / "scratch").mkdir(parents=True, exist_ok=True)
    (kb_dir / "scratch" / "try.py").write_text("x = 1\n")
    (kb_dir / "types/RT.CVRP").mkdir(parents=True, exist_ok=True)
    (kb_dir / "types/RT.CVRP/card.md").write_text("line\n" * 200 + "see kb/lib/gone.py and scratch/try.py\n")
    play_round(s)
    health = (s.side["algorithm"] / "inbox" / "health.md").read_text()
    assert "notes.md" in health and "types/RT.CVRP/card.md: 202 lines, at most 40" in health and "- README.md, the index of kb/" in health and "- guide.md, what you know across types" in health
    assert "- lib/gone.py, in types/RT.CVRP/card.md" in health and "- scratch/try.py, in" not in health       # only what is not there
    for _ in range(s.cfg["kb"]["scratch_rounds"] + 1):
        play_round(s)
    assert not (kb_dir / "scratch" / "try.py").exists() and s.store._git("show", "round-00002:algorithm_side/kb/scratch/try.py") == "x = 1\n"
    assert any(r["scratch_deleted"]["algorithm"] == ["scratch/try.py"] for r in s.store.read("rounds"))


def test_each_agent_keeps_one_conversation_over_rounds(setup):
    """A side writes, repairs and reflects in the conversation of its earlier rounds, as the Meta-Agent plans in its own:
    the whole task once, then only what is new."""
    make, agents = setup
    s = make()
    play_round(s)
    start = len(agents.conversations)
    for _ in range(3):
        play_round(s)
    by_role = {}
    for role, head, session in agents.conversations[start:]:
        by_role.setdefault(role, set()).add(session)
    assert {("algorithm_generator", "# Repair"), ("algorithm_generator", "# After the match of round 3: reflect and consolidate")} <= \
        {(role, head) for role, head, _ in agents.conversations[start:]}
    assert all(len(v) == 1 for v in by_role.values()) and len(set.union(*by_role.values())) == len(by_role) == 3
    assert set.union(*by_role.values()) <= agents.kept
    for side in ("problem", "algorithm"):
        first, *later = [c["task"] for c in agents.seen[f"{side}_generator"] if c["task"].startswith("# Round")]
        assert "## Read" in first and later and all("## Read" not in x and "as before" in x for x in later)


@pytest.mark.parametrize("who", ["problem", "algorithm"])
def test_a_side_hands_over_when_its_context_is_full(setup, who):
    """Once its context reaches its limit, a side writes a handover in its next reflection; a new conversation then starts
    from it with the whole task. The others go on."""
    make, agents = setup
    s, role = make(), f"{who}_generator"
    play_round(s)
    play_round(s)
    session, others = s._session(s._home(who)), {s._session(s._home(w)) for w in ("meta", "problem", "algorithm") if w != who}
    agents.context = lambda r: s.cfg["agents"][role]["handover_tokens"] if r.startswith(role) else 10
    rec = {}
    for _ in range(2):
        rec = play_round(s)
        if who in rec.get("handovers", []):
            break
    assert rec.get("handovers") == [who] and session not in agents.kept and others <= agents.kept
    asked = [c["task"] for c in agents.seen[role] if "## Hand over" in c["task"]]
    assert len(asked) == 1 and asked[0].startswith("# After the match")
    assert (s._home(who) / "kb" / "handover.md").exists()
    agents.context = 10
    play_round(s)
    task = next(c["task"] for c in agents.seen[role] if c["task"].startswith("# Round") and "## Read" in c["task"] and
                "handed over to you in kb/handover.md" in c["task"])
    assert "## Hand over" not in task and s._session(s._home(who)) != session


def test_the_meta_agent_starts_afresh_when_its_context_is_full(setup):
    """It keeps no notes: its next round begins a new conversation with the whole task, and the sides go on in theirs."""
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    old, sides = s._session(s.meta), {s._session(d) for d in s.side.values()}
    agents.context = lambda r: s.cfg["agents"]["meta"]["handover_tokens"] if r == "meta" else 10
    play_round(s)
    assert "## Read" not in last_plan(agents)["task"] and s._session(s.meta) == old      # full at the end of this round
    agents.context = 10
    rec = play_round(s)
    assert "## Read" in last_plan(agents)["task"] and s._session(s.meta) != old and "handovers" not in rec
    assert old not in agents.kept and sides | {s._session(s.meta)} <= agents.kept
    play_round(s)
    assert "## Read" not in last_plan(agents)["task"]


def test_a_restore_brings_the_conversations_back(setup):
    """What an interrupted stage added to a conversation, or a conversation it started, is gone after a restore: the
    repeated stage goes on from the last commit."""
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    meta = s._session(s.meta)
    before = dict(agents.turns)
    agents.turns[meta] += 3
    s.store.restore()
    s.load()
    assert agents.turns == before
    s.state["conversations"]["problem"] = s._conversation()             # a new one, not yet in a commit
    s.store.save_state(s.state)
    s.store.commit("a new conversation")
    s._keep_sessions()
    agents.kept.add(s._session(s.side["problem"]))
    s.store.restore()
    s.load()
    assert s._session(s.side["problem"]) not in agents.kept and meta in agents.kept


def test_meta_agent_is_sent_back_once(setup):
    """It may not skip the verdicts; what it has saved stays."""
    make, agents = setup
    s = make()
    assert "meta_again" not in play_round(s)["agents"]                   # nothing to judge yet
    calls = len(agents.seen["meta"])
    rec = play_round(s)
    first, second = agents.seen["meta"][calls:]
    assert second["task"].startswith("# Your plan did not pass") and '"verdicts": none on' in second["task"]
    assert "This was the task" not in second["task"]                     # it goes on in the same conversation
    assert "outbox/plan.json" in second and "meta_again" in rec["agents"]
    fair = [{"id": i, "legitimate": True, "reason": "x"} for side in s.lib for i, c in s.lib[side].cards.items() if i not in s.state["judged"]]
    agents.verdicts = fair
    assert "meta_again" not in play_round(s)["agents"]


def test_the_problem_side_defines_a_type(setup):
    """A new type, when the league asks for one, is played at once by its simple method, is answered when its page is chosen, and
    can be closed. Meanwhile the algorithm side goes on with the page of the round."""
    make, agents = setup
    s, results = make(), {}

    def trouble(role, task):
        t, side = s.state["round"], role.split("_")[0]
        if role == "meta" or not task.startswith("# Round"):
            return None
        out, desk = s.side[side] / "outbox", agents.tool[role]["trial"]
        if side == "problem" and t == 1:
            results["asked"] = task
            draft(out, "small", "RT.TSP", TSP % 30, "problem")
            results["old type"] = desk({"entry": "small", "change": "x"})
            define(out, "jobs", "SC.WCT")
            results["trial"] = desk({"entry": "jobs", "change": "first"})
            write(out / "jobs/rules.py", OWN["rules.py"] + "# sounder\n")
            results["rules"] = desk({"entry": "jobs", "change": "only the rules"})
        elif side == "algorithm" and t == 2:
            results["algorithm side"] = task, "\n".join(agents.seen[role][-1])
            draft(out, "wspt", "SC.WCT", OWN["solver.py"] + "# mine\n", "algorithm")
            results["answer"] = iterate(desk, out, "wspt")[0]
        elif side == "algorithm" and t == 1:
            return None
        return AgentResult("ok", 0.1)
    agents.trouble, agents.new = trouble, True
    rec = play_round(s)
    assert "Define a new type of problem" in results["asked"] and "asks you to define a new type" in results["old type"]
    assert "# simple.py (weight 1): gap " in results["trial"] and "algorithm,instance,status,gap,gap10,gap50," in results["trial"]
    assert "; solver.py, with 10 s, is beaten on 0 of 2 instances" in results["trial"], results["trial"]
    assert "The version of trial 2 is your entry" in results["rules"], results["rules"]   # other rules are another draft, and the last one counts
    assert "# sounder" in (s.types.dir("SC.WCT") / "rules.py").read_text()
    assert rec["new_types"] == ["SC.WCT"] and s.types.open() == ["RT.CVRP", "RT.TSP", "SC.WCT"] and rec["plan"]["pages"] == {"algorithm": "RT.TSP", "problem": None}, rec
    assert rec["new_entries"]["algorithm"] and weights(rec["plan"])["problem"] == {}
    prb = next(i for i in s.lib["problem"].cards if ids.class_of(i) == "SC.WCT")
    first = [r for r in s.rows if r["round"] == 1 and r["problem"] == prb]
    assert first and all(r["status"] == "ok" for r in first) and s.book.pending(prb) == []
    assert s.table().written("SC.WCT") == [] and s.table().hardest("SC.WCT") == [prb]

    agents.type, agents.new = "SC.WCT", False
    rec = play_round(s)
    task, files = results["algorithm side"]
    assert "SC.WCT Weighted completion times on one machine: one sequence, cost depends on position. NEW TO YOU." in task
    assert "SC.WCT.rules.py" in files and "/solver.py" not in files and "simple.py" not in files
    assert "the draft is better" in results["answer"] and rec["new_entries"]["algorithm"]
    assert s.table().answers(prb) == 1 and s.table().best(prb, s.table().written("SC.WCT")) == 0
    meta = last_plan(agents)
    assert "type/rules.py" in meta["task"] and "ALG-SC-WCT-" in meta["task"]        # what defines the type is judged with it

    s = make()                                                           # from disk
    assert "SC.WCT" in s.types.open()
    agents.verdicts = [{"id": "SC.WCT", "legitimate": False, "reason": "the Meta-Agent found the rules wrong"},
                       {"id": "SC.NONE", "legitimate": False, "reason": "x"}]
    s.step()
    assert "SC.WCT" not in s.types.open() and not s.lib["problem"].playable(prb)
    assert set(s.state["plan"]["pages"].values()) == {"RT.CVRP"} and all("CVRP" in next(iter(x)) for x in weights(s.state["plan"]).values())     # the page it chose is gone
    errors = check_draft("problem", {"card": {"name": "abc", "class": "SC.WCT", "summary": "s"}, "readme": None,
                                     "files": {"generator.py": "x=1", "solver.py": ""}}, s.lib["problem"], s.types)
    assert "it was closed: the Meta-Agent found the rules wrong" in str(errors)


def test_the_last_fit_version_defines_a_type(setup):
    """Neither the one with the best number, nor a later one that could not be entered."""
    make, agents = setup
    s, said = make(), []
    agents.new, agents.plan = True, {"problem": {"trials": 3}}

    def act(out, trial, task):
        define(out, "jobs", "SC.WCT")
        for change, files in (("first", {}), ("sounder", {"rules.py": OWN["rules.py"] + "# sounder\n"}), ("too easy", {"simple.py": OWN["solver.py"]})):
            for f, text in files.items():
                write(out / "jobs" / f, text)
            said.append(trial({"entry": "jobs", "change": change}))
    one_side(agents, "problem", act)
    rec = play_round(s)
    assert "your entry stays that of trial 2. It could not be entered: the strongest algorithm has a gap of 0: too easy" in said[2], said
    assert [x["best"] for x in rec["trials"]["problem"]] == [True, True, False] and rec["new_types"] == ["SC.WCT"], rec
    assert "# sounder" in (s.types.dir("SC.WCT") / "rules.py").read_text()


def test_a_type_too_easy_or_too_loose_is_refused(setup):
    """A type whose simple method is as good as its solver shows nothing; rules that let a wrong solution through are found."""
    make, agents = setup
    s = make()
    drafts = {1: ("easy", "SC.EASY", OWN | {"simple.py": OWN["solver.py"]}),
              2: ("loose", "SC.LOOSE", OWN | {"rules.py": OWN["rules.py"].replace("if sorted(solution) !=", "if 0 and sorted(solution) !=")})}

    def act(out, trial, task):
        if task.startswith("# Round"):
            name, cls, files = drafts[s.state["round"]]
            define(out, name, cls, files)
            iterate(trial, out, name)
    one_side(agents, "problem", act)
    agents.new = True
    rec = play_round(s)
    assert "too easy, at least 0.01 must be left" in str(s.state["reports"]["problem"]["errors"])
    rec = play_round(s)
    assert "as a solution better than" in str(rec["first_check_failures"]["problem"]["loose"])
    assert sorted(s.types.own) == ["RT.CVRP", "RT.TSP"]


def test_new_types_can_be_switched_off(setup, tmp_path):
    make, _ = setup
    s = make()
    define(tmp_path, "jobs", "SC.WCT")
    x = outbox.read_draft("problem", tmp_path / "jobs", s.lib["problem"])
    check = lambda x, allowed=True: check_draft("problem", x, s.lib["problem"], s.types, allowed)
    assert check(x) == [] and "switched off" in str(check(x, False))
    for about, word in (({"seconds": 60}, "seconds"), ({"objective": "best"}, "objective"), ({"more": 1}, "nothing else"), ({"title": "a|b"}, "title"),
                        ({"sources": ["ALE-Bench: ahc005"]}, "nothing else")):
        assert word in str(check(x | {"card": x["card"] | {"type": TYPE | about}}))
    for cls in ("RT.TSP", "SCH.X", "SC.W/T", 5):
        assert check(x | {"card": x["card"] | {"class": cls}}), cls
    assert "rules.py: evaluate is not defined" in str(check(x | {"files": x["files"] | {"rules.py": "def check_instance(i): pass"}}))
    assert "also needs simple.py" in str(check(x | {"files": {k: v for k, v in x["files"].items() if k != "simple.py"}}))
    about = "Euclidean TSP", "one sequence.", True
    assert "## Defining a new type" not in tasks.generator("problem", 1, s.state["plan"], s.cfg | {"new_types": False}, ((0, 0), []), 9, about)
    assert "## Defining a new type" in tasks.generator("problem", 1, s.state["plan"], s.cfg, ((0, 0), []), 9, about)


def test_a_verdict_needs_a_reason_in_english(setup):
    make, agents = setup
    s = make()
    play_round(s)
    new = [i for lib in s.lib.values() for i, c in lib.cards.items() if c["round"] == 1]
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "\u66f4\u96be\u7684\u9898"} for i in new]
    rec = play_round(s)
    assert not set(new) & set(s.state["judged"]) and any("in English" in e for e in rec["plan_errors"])


def test_emptied_files_are_deleted(tmp_path):
    """kb/ is in whatever form its agent chooses; code only removes what was written empty."""
    (tmp_path / "anything/deep").mkdir(parents=True)
    (tmp_path / "anything/deep/a.md").write_text(" \n")
    (tmp_path / "anything/b.py").write_text("kept")
    (tmp_path / "data.bin").write_bytes(bytes(range(256)))
    assert kb.tidy(tmp_path) == (2, 260) and not (tmp_path / "anything/deep/a.md").exists()


def entry_draft(side_dir, name, code):
    d = side_dir / "outbox" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "card.yaml").write_text(f"name: {name}\nclass: RT.TSP\nsummary: uses its own tools\n")
    (d / "README.md").write_text("## Idea\nx\n## Works well on\nx\n## Weaknesses\nx\n## Usage\nx\n")
    (d / "algorithm.py").write_text(code)
    return outbox.read_draft("algorithm", d)


def test_entries_carry_the_modules_they_import(setup):
    """An entry may import modules its side keeps in kb/. They are checked like entry code, frozen into the entry when it is
    accepted, run with it and shown with it."""
    make, _ = setup
    s = make()
    side, lib = s.side["algorithm"], s.lib["algorithm"]
    (side / "kb/tools").mkdir(parents=True)
    (side / "kb/tools/ls.py").write_text("from tools.util import double\ndef improve(t):\n    return double(t)\n")
    (side / "kb/tools/util.py").write_text("import numpy as np\ndef double(t):\n    return t\n")
    (side / "kb/tools/bad.py").write_text("import os\n")
    (side / "kb/notes.md").write_text("free form")
    code = "from tools import ls\nimport math\ndef solve(inst, budget, seed, report):\n    return ls.improve(list(range(len(inst['points']))))\n"
    draft = entry_draft(side, "own-tools", code)
    assert sorted(draft["modules"]["code"]) == ["tools/ls.py", "tools/util.py"]
    assert lint.check_draft("algorithm", draft, lib, s.types) == []
    entry = s._enter("algorithm", draft | {"checks": {}}, 1)
    packed = lib.code(entry)
    assert packed.startswith(PACKED) and "def double" in packed and "bad.py" not in packed
    (side / "kb/tools/util.py").write_text("def double(t):\n    return t + t\n")
    assert lib.code(entry) == packed                          # frozen when accepted
    again = entry_draft(side, "own-tools-2", code)
    assert lint.check_draft("algorithm", again, lib, s.types) == []   # same code, other modules: not a copy
    lib.export(entry, side / "seen")
    assert (side / f"seen/{entry}/modules/tools/util.py").read_text().count("return t\n") == 1

    errors = lint.check_draft("algorithm", entry_draft(side, "bad-tools", code.replace("from tools import ls", "from tools import bad\nimport tools.gone")),
                              lib, s.types)
    assert any("kb/tools/bad.py: import of os is not allowed" in e for e in errors)
    assert any("there is no kb/tools/gone.py" in e for e in errors)
    errors = lint.check_draft("algorithm", entry_draft(side, "stdlib", "import os\n" + code), lib, s.types)
    assert errors.count("import of os is not allowed") == 1


def test_trial_tool_protocol():
    asked = []
    with lab_tool({"trial": lambda a: asked.append(a) or "gap 0.1", "bench": str}) as mcp:
        server = mcp["mcpServers"]["lab"]
        p = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for m in ({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                  {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                  {"id": 3, "method": "tools/call", "params": {"name": "trial", "arguments": {"entry": "a"}}}):
            p.stdin.write(json.dumps({"jsonrpc": "2.0"} | m) + "\n")
            p.stdin.flush()
        got = [json.loads(p.stdout.readline()) for _ in range(3)]
        p.stdin.close()
        assert p.wait(10) == 0
    assert [t["name"] for t in got[1]["result"]["tools"]] == ["trial", "bench"] and got[2]["result"]["content"][0]["text"] == "gap 0.1"
    assert asked == [{"entry": "a"}]


def test_cut_short_call_keeps_its_tokens(tmp_path):
    f = tmp_path / "t.jsonl"
    part = {"type": "assistant", "message": {"id": "m1", "model": "x", "usage": {"input_tokens": 5, "output_tokens": 7}}}
    f.write_text("\n".join(map(json.dumps, (part, part))) + "\n{cut")
    final, tokens, models, _ = read_transcript(f)
    assert final is None and tokens["output_tokens"] == 7 and models == ["x"]


def test_lint(setup):
    make, _ = setup
    s = make()
    lib = s.lib["algorithm"]
    meta, readme = {"name": "abc", "class": "RT.TSP", "summary": "s"}, README["algorithm"]
    def check(card, code):
        return check_draft("algorithm", {"card": card, "files": {"algorithm.py": code}, "readme": readme}, lib, s.types)
    for code, word in (("import os\n" + ALG, "os"), (ALG + "open('x')", "open"), (ALG + "x=().__class__", "__class__"),
                       ("import dataclasses\n" + ALG + "dataclasses.sys", "sys"), ("x=1", "solve")):
        assert word in " ".join(check(meta, code))
    assert "no problem type" in str(check(meta | {"class": "PK.MKP"}, ALG))
    same = lib.code(next(i for i in lib.cards if "TSP" in i))
    assert "identical" in " ".join(check(meta, same + "\n\n"))


def test_cards_and_texts_are_taken_with_care(setup, tmp_path):
    make, _ = setup
    s = make()

    def check(card, code):
        return check_draft("algorithm", {"card": card, "files": {"algorithm.py": code}, "readme": README["algorithm"]}, s.lib["algorithm"], s.types)
    good = {"name": "abc", "class": "RT.TSP", "summary": "s"}
    for bad in ({"class": ["RT.TSP"]}, {"name": 5}, {"summary": "\u4e2d\u6587"}, {"summary": "a\nb"}, {"summary": "a|b"}, {"summary": "by me@example.com"}):
        assert check(good | bad, ALG), bad
    assert "e-mail" in str(check(good, ALG + "# me@example.com\n")) and "write in English" in str(check(good, ALG + "# \u4e2d\u6587\n"))
    card = tmp_path / "card.yaml"
    for text in ("a: &a [x, x]\nb: [*a, *a]\n", "x" * 2001, "[" * 1900):
        card.write_text(text)
        with pytest.raises((ValueError, yaml.YAMLError)):
            lint.read_card(card)
    (tmp_path / "kb/failures").mkdir(parents=True)
    (tmp_path / "kb/failures/n.md").write_text("note by me@example.com")
    assert kb.tidy(tmp_path / "kb")[0] == 1 and "example" not in (tmp_path / "kb/failures/n.md").read_text()


def test_the_index_of_a_library(setup):
    """One list of the types and one of the entries of each; results stand in the table only."""
    make, _ = setup
    lib = make().lib["algorithm"]
    new = lib.add({"name": "one", "class": "RT.TSP", "summary": "entry one"}, "# 1", "", 3, "create", None, {})
    lib.update(new, "test", status="rejected")
    lib.rebuild_index()
    assert "- [RT.TSP](RT/TSP/index.md): 1 active, 1 rejected" in (lib.root / "index.md").read_text()
    assert f"| [{new}]({new}/README.md) | 3 | rejected | entry one |" in (lib.root / "RT/TSP/index.md").read_text()


def test_rounds_without_a_blank_are_not_a_fault(setup, monkeypatch):
    make, _ = setup
    s = make()
    monkeypatch.setattr(type(s.table()), "blanks", lambda self, *classes: [])
    for _ in range(4):
        play_round(s)
    assert s.state["rounds_without_scores"] == 0


HPC = {"host": "nowhere", "partition": "p", "constraint": "epyc", "cores": {"most": 64, "least": 8}, "gb_per_core": {"most": 5, "least": 3, "again": 6},
       "patience_s": 300, "queue_hours": 24, "poll_s": 30, "result_wait_s": 120}


class Cluster:
    """Slurm as Slurm.run sees it: the command line of the login node, with a clock that moves only while the poller sleeps. Each job starts after
    queue(cores, gb) seconds, runs 100 seconds and then ends(n), for the n-th job submitted: a state of sacct, "ok" with a result, or "oom" with
    a result and a process killed for memory. A result shows up `late` seconds after the end. away: when the login node cannot be reached."""

    def __init__(self, monkeypatch, nodes=((64, 500),), queue=lambda cores, gb: 0, ends=lambda n: "ok", late=0, away=(0, 0)):
        self.now, self.jobs, self.cancelled, self.slurm = 0.0, {}, [], Slurm("x", HPC)
        self.nodes, self.queue, self.ends, self.late, self.away = nodes, queue, ends, late, away
        monkeypatch.setattr("seos.transport.time", type("T", (), {"time": lambda: self.now, "sleep": lambda t: setattr(self, "now", self.now + t)}))
        monkeypatch.setattr(self.slurm, "ssh", self.ssh)

    def ssh(self, command, data=None, **_):
        if self.away[0] < self.now < self.away[1]:
            raise ClusterUnavailable("no network")
        word = command.split()[0]
        if word == "sinfo":
            return "".join(f"{64 - c}/{c}/0/64  512000  {512000 - gb * 1024}  epyc,avx2\n" for c, gb in self.nodes).encode() + b"0/32/0/32 380000 0 xeon\n"
        if word == "sbatch":
            text, n = data.decode(), len(self.jobs) + 1
            cores, gb = int(re.search(r"-c (\d+)", text)[1]), int(re.search(r"--mem=(\d+)G", text)[1])
            start = self.now + self.queue(cores, gb)
            self.jobs[str(n)] = {"cores": cores, "gb": gb, "start": start, "end": start + 100, "how": self.ends(n), "name": re.search(r"-J (\S+)", text)[1],
                                 "runs": [int(x) for x in re.search(r'result.json" \d+ ?([\d,]*)\n', text)[1].split(",") if x], "limit": int(re.search(r'result.json" (\d+)', text)[1]), "number": re.search(r"log-(\d+)", text)[1]}
            return f"{n}\n".encode()
        if word == "scancel":
            self.cancelled += command.split()[1:]
        if word == "sacct":
            how = self.jobs[re.search(r"-j (\d+)", command)[1]]["how"]
            return {"ok": b"COMPLETED", "oom": b"OUT_OF_MEMORY"}.get(how, how.encode())
        if word == "ls":
            there = [f"result-{j['number']}.json.gz" for i, j in self.jobs.items() if j["how"] in ("ok", "oom") and self.now >= j["end"] + self.late and i not in self.cancelled]
            if "squeue" in command:
                assert "|" not in command
                there += [f"{i} {'RUNNING' if self.now >= j['start'] else 'PENDING'}" for i, j in self.jobs.items()
                          if j["name"] in re.search(r"-n (\S+)", command)[1].split(",") and self.now < j["end"] and i not in self.cancelled]
            return "\n".join(there).encode()
        if "result-" in command:
            i, j = next((i, j) for i, j in self.jobs.items() if f"result-{j['number']}.json" in command)
            return gzip.compress(json.dumps({"runs": [{"key": f"{x}", "by": i} for x in j["runs"]], "node": f"n{i}", "cores": j["cores"], "job_s": 100.0, "busy_core_s": 50.0,
                                             "oom": j["how"] == "oom"}).encode())
        return b"worker log" if "log-" in command else b""

    def run(self, n=20, limit=180):
        return self.slurm.run("k", {"mode": "play", "runs": [{}] * n}, limit, cores=n)

    def asked(self):
        return [(j["cores"], j["gb"]) for j in self.jobs.values()]


@pytest.mark.parametrize("need,nodes,jobs", [
    (24, [(64, 500)], [(24, 120)]),                                      # room for all: one job, the most memory
    (200, [(64, 500), (64, 500)], None),                                 # never more than the most
    (20, [(12, 47), (11, 45), (30, 10)], "fits"),
    (24, [(12, 47), (9, 30), (7, 99)], [(12, 36), (9, 27)]),             # room for a part of it
    (3, [], [(8, 24)]), (17, [(7, 500), (30, 23)], [(8, 24)])])          # no room anywhere
def test_jobs_ask_for_much_but_never_less_than_the_least(need, nodes, jobs):
    got = sizes(min(need, 64), nodes, HPC)
    assert all(c >= 8 and gb >= 3 * c for c, gb in got) and got
    if jobs == "fits":
        assert all(any(c <= n and gb <= m for n, m in nodes) for c, gb in got) and len(got) == 2
    elif jobs:
        assert got == jobs
    else:
        assert got == [(64, 320)]


def test_the_runs_of_a_bundle_are_shared_out(monkeypatch):
    c = Cluster(monkeypatch, nodes=[(12, 100), (8, 100)])
    out = c.run(45)
    assert [r["key"] for r in out["runs"]] == [str(i) for i in range(45)] and {r["node"] for r in out["runs"]} == {f"n{i}" for i in c.jobs}
    assert [len(j["runs"]) for j in c.jobs.values()] == [29, 16]
    assert [j["limit"] for j in c.jobs.values()] == [540, 360]           # three and two times in a row what was meant for once
    assert out["ran_s"] == 100 and out["job"] == ",".join(c.jobs) and not c.cancelled and not c.slurm.open


def test_a_job_that_does_not_start_is_asked_for_smaller(monkeypatch):
    c = Cluster(monkeypatch, queue=lambda cores, gb: 40000 if gb == 24 else 10**6)
    out = c.run(20)
    assert c.asked() == [(20, 100), (8, 24)] and [j["limit"] for j in c.jobs.values()] == [180, 540] and c.cancelled == ["1"] and len(out["runs"]) == 20      # these keep their place in the queue
    assert c.now > 40000 and out["ran_s"] == 100


def test_what_never_starts_is_an_outage(monkeypatch):
    c = Cluster(monkeypatch, nodes=[], queue=lambda *_: 10**9)
    with pytest.raises(ClusterUnavailable, match="did not start in 24 hours"):
        c.run(8)
    assert c.cancelled == ["1"] and 86400 < c.now < 87000 and not c.slurm.open


@pytest.mark.parametrize("how", ["oom", "OUT_OF_MEMORY", "NODE_FAIL"])
def test_a_job_that_breaks_off_is_done_again_with_more_memory(monkeypatch, how):
    """Also one with a result, if the kernel killed a process in it: its neighbours may have been the cause."""
    c = Cluster(monkeypatch, nodes=[(12, 100), (12, 100)], ends=lambda n: how if n == 1 else "ok")
    out = c.run(24)
    assert c.asked()[2:] == [(8, 48)]
    assert [r["key"] for r in out["runs"]] == [str(i) for i in range(24)] and {r["by"] for r in out["runs"]} == {"2", "3"}


def test_a_second_time_out_of_memory_counts(monkeypatch):
    """The result stands if there is one; without one the job has failed, and the others are taken back."""
    c = Cluster(monkeypatch, ends=lambda n: "oom")
    assert len(c.run(8)["runs"]) == 8 and c.asked() == [(8, 40), (8, 48)]
    c = Cluster(monkeypatch, nodes=[(8, 100), (8, 100)], queue=lambda cores, gb: 0, ends=lambda n: "OUT_OF_MEMORY")
    with pytest.raises(JobFailed, match="OUT_OF_MEMORY.*worker log") as e:
        c.run(8)
    assert e.value.state == "OUT_OF_MEMORY" and e.value.job


def test_a_result_the_login_node_sees_late_is_still_collected(monkeypatch):
    assert len(Cluster(monkeypatch, late=70).run()["runs"]) == 20
    c = Cluster(monkeypatch, late=10**6)                                 # completed, but its result never shows
    with pytest.raises(JobFailed, match="COMPLETED"):
        c.run()
    assert c.now < 1000


def test_entries_are_shared_out_like_runs(monkeypatch):
    c = Cluster(monkeypatch, nodes=[])
    out = c.slurm.run("k", {"mode": "check", "entries": [{}] * 20}, 100, cores=20)
    assert [(j["runs"], j["limit"]) for j in c.jobs.values()] == [(list(range(20)), 300)] and "checks" in out
    c.slurm.run("k", {"mode": "bench"}, 100)
    assert (c.jobs["2"]["runs"], c.jobs["2"]["limit"]) == ([], 100)


def test_a_lost_connection_is_waited_for(monkeypatch):
    """The jobs run on meanwhile; only after queue_hours is it an outage."""
    c = Cluster(monkeypatch, away=(20, 7200))
    assert len(c.run()["runs"]) == 20 and len(c.jobs) == 1 and 7200 < c.now < 7600
    c = Cluster(monkeypatch, away=(20, 10**9))
    with pytest.raises(ClusterUnavailable, match="out of reach"):
        c.run()


def test_a_run_that_is_ended_leaves_no_job_behind(monkeypatch):
    c = Cluster(monkeypatch)
    c.slurm.open += [{"7": None}, {"8": None, "9": None}]
    c.slurm.abandon()
    assert c.cancelled == ["7", "8", "9"]


def test_waiting_for_the_cluster_does_not_count(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("seos.clock.time", type("T", (), {"time": lambda: now[0]}))
    c = Clock(100)
    now[0] = 10
    with c.still() as one:
        now[0] = 500
        assert c.left() == 90
        with c.still() as two:                                           # side by side: the longer one counts
            now[0] = 600
            two.append(20)
        assert c.left() == 90
        one.append(30)
    assert c.left() == 60 and c.waited == 560
    with pytest.raises(JobFailed), c.still():                            # a job without a result took none of the time
        now[0] = 700
        raise JobFailed("x")
    assert c.left() == 60


def test_an_agent_is_stopped_by_its_clock(tmp_path, monkeypatch):
    """In time, but not while a job of it is under way."""
    exe = tmp_path / "claude"
    exe.write_text("""#!/bin/sh
case "$1" in --version) echo 1;; plugin) echo '[]';; *) cat > got.txt; sleep 1.5; echo '{"type": "result", "result": "ready"}';; esac
""")
    exe.chmod(0o755)
    monkeypatch.setattr("seos.agents.shutil.which", lambda _: str(exe))
    a = ClaudeAgents({"meta": {"model": "m", "effort": "low", "max_usd": 1}}, tmp_path)

    def call(clock, name):
        (tmp_path / name).mkdir()
        return a.call("meta", tmp_path, "the task", tmp_path / name, clock, system="s")
    assert call(30, "a").status == "ok" and (tmp_path / "got.txt").read_text() == "the task"
    late = call(Clock(0.4), "b")
    assert late.status == "unavailable" and late.error == "no answer in time" and late.seconds < 1.4
    clock = Clock(0.4)
    with clock.still():
        assert call(clock, "c").status == "ok"


def test_the_queue_takes_nothing_from_a_round(setup, monkeypatch):
    """The jobs of a round wait for hours by the clock of the test: every trial is made and the round's own time stays short."""
    make, agents = setup
    s, real, late = make(), time.time, [0.0]

    def act(out, trial, task):
        draft(out, "one", "RT.TSP", TSP % 30, "problem")
        iterate(trial, out, "one")
    one_side(agents, "problem", act)
    monkeypatch.setattr(s, "_writers", lambda: ["problem"])               # its waiting moves the clock of the test for everybody
    monkeypatch.setattr("seos.clock.time", type("T", (), {"time": lambda: real() + late[0]}))
    monkeypatch.setattr("seos.loop.time", type("T", (), {"time": lambda: real() + late[0], "sleep": time.sleep}))
    run = s.transport.run

    def slow(*a, **k):
        late[0] += 7200
        return run(*a, **k)
    monkeypatch.setattr(s.transport, "run", slow)
    record = play_round(s)
    assert late[0] >= 7200 * 3 and len(record["trials"]["problem"]) == record["plan"]["trials"]["problem"]
    assert sum(record["seconds"].values()) < 600 and record["waited_s"]["write"] > 7200 and record["waited_s"]["play"] > 7000


def test_login_node_is_never_used_for_work():
    s = Slurm("x", {"host": "nowhere"})
    for cmd in ("tar xzf - -C x", "cat > a && gzip -d a", "python3 x.py", "cat a | sort", "ls; awk 1 f"):
        with pytest.raises(ValueError):
            s.ssh(cmd)


def test_what_a_call_read(tmp_path):
    """Reads and searches are taken from the transcript; listings, writes and broken lines are not."""
    use = lambda name, **inp: json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})
    lines = [use("Read", file_path="/s/a/x.md"), use("Grep", pattern="p", path="/s/b"), use("Glob", pattern="*", path="/s/c"),
             use("Write", file_path="/s/d.md", content=""), use("Grep", pattern="p"), "{", json.dumps([1]), use("Read", file_path=3)]
    (tmp_path / "t.jsonl").write_text("\n".join(lines))
    assert paths_read(tmp_path / "t.jsonl") == ["/s/a/x.md", "/s/b"]


def test_outside_solvers_are_for_solver_py_only(setup, tmp_path):
    make, _ = setup
    s = make()
    code = "import elkai\nimport pyvrp\n"
    for side, name, files, errors in (("problem", "a", {"solver.py": code + ALG}, []), ("problem", "b", {"generator.py": code + "def generate(seed): pass"}, ["elkai", "pyvrp"]),
                                      ("algorithm", "c", {"algorithm.py": code + ALG}, ["elkai", "pyvrp"])):
        draft(tmp_path / "outbox", name * 3, "RT.TSP", "def generate(seed): pass" if side == "problem" else ALG, side)
        for f, x in files.items():
            (tmp_path / "outbox" / (name * 3) / f).write_text(x)
        found = " ".join(check_draft(side, outbox.read_draft(side, tmp_path / "outbox" / (name * 3), s.lib[side]), s.lib[side], s.types))
        assert all(x in found for x in errors) and bool(found) == bool(errors), found


def test_the_tasks_say_what_the_code_does(setup):
    """The whole task of each side, with its numbers from the settings and no trace of what was taken out."""
    make, _ = setup
    s = make()
    text = {side: tasks.generator(side, 1, s.state["plan"] | {"trials": dict.fromkeys(s.side, 2)}, s.cfg, ((0, 0), []), 9, ("Euclidean TSP", "one sequence.", False)) for side in s.side}
    text["meta"] = tasks.meta(1, s.cfg, {"problem": "p", "algorithm": "a"}, {"PRB-1": ["p/x.py"]}, 7)
    text["on"] = tasks.go_on(1, 5, 9)
    for name, x in text.items():
        assert not re.search(r"\btier\b|plateau|headroom|holdout|held.out|focus|dashboard|matri|attic|roster|kb/methods|to_league|retire|first_answer|\bregret|best.known|\breference|\bscored?\b|\biterations\b|\{[a-z_]+\[", x), (name, re.search(r".{40}(\btier\b|plateau|headroom|holdout|held.out|focus|dashboard|matri).{40}", x, re.S))
        assert name == "on" or "The gap says how far a run stays behind the problem's own solver.py" in x
    assert "LKH" in text["problem"] and "LKH" not in text["algorithm"] and "- PRB-1: p/x.py" in text["meta"]
    assert '{"type": "new", "trials": ..., "reason": "..."}' in text["meta"] and "makes, from 2 to 3" in text["meta"] and "names 1 to 5 problems of it" in text["meta"] and "taken: 1, 0.5, 0.1" in text["meta"]
    assert all("You make 2 trials this round, one after the other:" in text[side] and "NEW TO YOU" in text[side] for side in s.side)
