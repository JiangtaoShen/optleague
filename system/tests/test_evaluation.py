"""Agents exported from snapshots of a run, and the E1 and E2 evaluations, with scripted agents and the local backend."""
import csv
import json
import shutil

import pytest

from scripted import Expert, Scripted, define, open_system
from seos import export, ids
from seos.agents import AgentResult
from seos.evaluation import Evaluation, choose_problems
from seos.store import Store
from seos.transport import Local

SETTINGS = {"seed": 7, "instances": 2, "solver_minutes": 0.05, "parallel": 2, "job_minutes": 5, "cores": 4, "max_runs": 400,
            "e1": {"minutes": 1, "max_usd": 1, "panel": "round-00001", "tasks": [
                {"id": "open-01", "kind": "open", "structure": "jobs on one machine"}, {"id": "open-02", "kind": "open"},
                {"id": "target-01", "kind": "targeted", "target": "panel RT.TSP"},
                {"id": "target-02", "kind": "targeted", "target": "first RT.CVRP"}]},
            "e2": {"minutes": 1, "max_usd": 1, "attempts": 2, "feedback_instances": 1, "tiers": {"start": 1, "easy": 1, "hard": 1}},
            "memory": {"full": [], "no-skills": ["skills"], "only-skills": ["library", "notes"]}}
VERSIONS = ["round-00000", "round-00001"]


def play_round(s):
    t = s.state["round"]
    while s.state["round"] == t:
        s.step()


@pytest.fixture(scope="module")
def league(tmp_path_factory):
    """Two rounds: in round 1 the problem side defines SC.WCT and writes a skill, and the algorithm side adds an algorithm for
    RT.TSP."""
    path = tmp_path_factory.mktemp("league") / "run"
    s = open_system(path, Scripted())
    s.cfg["governance"]["iterations"] = 0

    def trouble(role, task):
        if role == "problem_generator" and task.startswith("# Round 1"):
            define(s.side["problem"] / "outbox", "jobs", "SC.WCT")
            skill = s.side["problem"] / "kb/skills/pose/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\nname: pose\ndescription: when posing\n---\nfind what the solvers assume\n")
            (s.side["problem"] / "outbox/roster.json").write_text(json.dumps([{"mode": "create", "dir": "jobs"}]))
            return AgentResult("ok", 0.1)
    s.agents.trouble = trouble
    play_round(s)
    s.agents.types = ["new", "RT.TSP"]
    play_round(s)
    return path


@pytest.fixture
def run(league, tmp_path):
    shutil.copytree(league, tmp_path / "run")
    return tmp_path / "run"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_an_agent_is_exported_from_a_version_and_called_on_its_own(run, tmp_path):
    store = Store(run)
    folders = {side: export.export(run, version, side, tmp_path / side) for side, version in (("problem", "round-00001"), ("algorithm", "round-00000"))}
    for side, d in folders.items():
        a = export.about(d)
        assert a["side"] == side and a["role"] == f"{side}_generator" and a["commit"] == store.commit_of(a["version"])
        assert a["agent"]["model"] and a["prices"] and {p.name for p in d.iterdir()} == {"prompt.md", "library", "kb", "types", "agent.yaml"}
        assert (d / "prompt.md").read_text() == (store.setup / "prompts" / f"{side}_generator.md").read_text()
    assert (folders["problem"] / "library/SC/WCT/type/rules.py").exists() and (folders["problem"] / "kb/notes.md").read_text() == "short"
    first = ["RT.CVRP.md", "RT.CVRP.rules.py", "RT.TSP.md", "RT.TSP.rules.py"]
    assert sorted(p.name for p in (folders["problem"] / "types").iterdir()) == [*first, "SC.WCT.md", "SC.WCT.rules.py"]
    assert len(list((folders["algorithm"] / "library").glob("*/*/ALG*"))) == 2 and not list((folders["algorithm"] / "kb").iterdir())
    assert sorted(p.name for p in (folders["algorithm"] / "types").iterdir()) == first   # no SC.WCT yet

    agents, d = Expert(), folders["problem"]
    work = export.workspace(d, tmp_path / "work")
    res = export.ask(agents, d, work, "# Task open-02: pose a hard problem\n", tmp_path / "log", 60)
    c = agents.calls[-1]
    assert res.status == "ok" and c["role"] == "problem_generator" and c["system"] == (d / "prompt.md").read_text()
    assert c["readable"] == [d.resolve()] and c["writable"] == ("outbox", "kb") and c["session"] is None
    assert c["skills"] == work / "kb/skills"                            # its own skills, from the copy of kb/
    assert c["task"].startswith("# On your own") and f"{d.resolve().as_posix()}/" in c["task"] and "solver.py" in c["task"]
    assert c["files"] == ["kb/notes.md", "kb/skills/pose/SKILL.md", "kb/types/RT.TSP/card.md"] and (work / "outbox/problem/generator.py").exists()
    assert (d / "kb/notes.md").read_text() == "short" and not (d / "outbox").exists()          # the export stays as it was
    with pytest.raises(RuntimeError):
        export.export(run, "round-00009", "problem", tmp_path / "nothing")


def test_e1_poses_the_same_tasks_at_every_version(run):
    agents = Expert()
    ev = Evaluation(run, "e1", SETTINGS, agents, Local(4))
    assert ev.final == "round-00001"
    ev.e1(VERSIONS)
    problems = {(r["snapshot"], r["task"]): r for r in read(run / "evaluations/e1/problems.csv")}
    assert len(problems) == 8 and all(r["call"] == "ok" and r["usd"] == "0.01" for r in problems.values())
    for v in VERSIONS:
        assert problems[v, "open-01"]["status"] == "ok" and problems[v, "open-01"]["new_type"] == "True"
        assert problems[v, "target-02"]["status"] == "check_failed"        # a TSP generator posed as RT.CVRP
        assert problems[v, "open-02"]["status"] == problems[v, "target-01"]["status"] == "ok"
    tsp = [c for c in agents.calls if "inbox/target/ALG-RT-TSP" in c["task"]]
    assert len(tsp) == 2 and all(any(f.startswith("inbox/target/ALG-RT-TSP") for f in c["files"]) for c in tsp)

    rows = read(run / "evaluations/e1/results.csv")
    assert {r["seed"] for r in rows} == {str(x) for x in ev.seeds} and all(r["status"] == "ok" and r["regret"] and r["reference"] for r in rows)
    roles = {k: {r["role"] for r in rows if (r["snapshot"], r["task"]) == k} for k in problems}
    assert roles["round-00000", "open-01"] == {"first"} and rows[0]["problem"].startswith("PRB-")
    assert roles["round-00000", "target-01"] == {"first", "panel+target"} and roles["round-00001", "open-02"] == {"first", "panel"}
    simple = [r for r in rows if r["task"] == "open-01"]
    assert all(r["algorithm"].startswith("simple.py of PRB-SC-NEW") and 0 < float(r["regret"]) < 1 for r in simple)
    assert len(list((run / "evaluations/references").iterdir())) == 4     # two different problems, two instances: made once each
    hashes = {(r["task"], r["snapshot"], r["instance"]): r["instance_hash"] for r in rows if r["task"] == "open-02"}
    assert hashes["open-02", "round-00000", "0"] == hashes["open-02", "round-00001", "0"]   # the same instances for every version

    calls, jobs = len(agents.calls), len(read_ledger(run, "e1"))
    ev.e1(VERSIONS)                                                     # continued: nothing is done twice
    assert len(agents.calls) == calls and len(read_ledger(run, "e1")) == jobs
    assert Store(run)._git("status", "--porcelain") == ""              # world/ is untouched


def read_ledger(run, name):
    return [json.loads(line) for line in (run / f"evaluations/{name}/ledger.jsonl").read_text().splitlines()]


def test_e2_designs_for_the_same_problems_at_every_version(run):
    def answer(role, cwd, task):
        """At round 0 the first attempt for RT.CVRP has a bad card, which the second one mends."""
        Expert.default(role, cwd, task)
        card = cwd / "outbox/algorithm/card.yaml"
        if "RT-CVRP" in cwd.parent.name and cwd.parent.parent.name == "round-00000":
            bad, good = "name: Bad Name", "name: algorithm"
            card.write_text(card.read_text().replace(*((good, bad) if "Attempt" not in task else (bad, good))))
    agents = Expert(answer)
    ev = Evaluation(run, "e2", SETTINGS, agents, Local(4))
    ev.e2(VERSIONS)
    fixed = read(run / "evaluations/e2/problem_set.csv")
    assert [(p["tier"], p["class"]) for p in fixed] == [("start", "RT.CVRP"), ("easy", "SC.WCT")]

    attempts = {(r["snapshot"], r["class"], r["attempt"]): r for r in read(run / "evaluations/e2/attempts.csv")}
    assert len(attempts) == 8
    assert attempts["round-00000", "RT.CVRP", "1"]["status"] == "refused" and "name must be" in attempts["round-00000", "RT.CVRP", "1"]["errors"]
    assert all(r["status"] == "ok" and r["regret"] for k, r in attempts.items() if k != ("round-00000", "RT.CVRP", "1"))
    assert attempts["round-00000", "SC.WCT", "1"]["seen_type"] == "False" and attempts["round-00001", "SC.WCT", "1"]["seen_type"] == "True"
    assert float(attempts["round-00001", "SC.WCT", "2"]["regret"]) == 0             # the problem side's own solver

    sessions = {}
    for c in agents.calls:
        sessions.setdefault(c["session"], []).append(c["task"])
    assert len(sessions) == 4 and sorted(agents.forgotten) == sorted(sessions)
    assert all(t[0].startswith("# On your own") and t[1].startswith("# Attempt 2 of 2") for t in sessions.values())   # the context once
    refused = next(t[1] for t in sessions.values() if "could not be used" in t[1])
    assert "name must be" in refused
    results = next(t[1] for t in sessions.values() if "Its results" in t[1])
    assert results.count("\n0,ok,") == 1                                 # one feedback instance

    rows = read(run / "evaluations/e2/results.csv")
    assert {r["split"] for r in rows} == {"feedback", "fixed"} and all(r["first_regret"] and float(r["regret"]) <= float(r["first_regret"]) for r in rows if r["status"] == "ok")
    fixed_seeds = {r["seed"] for r in rows if r["split"] == "fixed"}
    assert fixed_seeds == {str(x) for x in ev.seeds}
    feedback = {(r["attempt"], r["seed"]) for r in rows if r["split"] == "feedback"}
    assert len(feedback) == 2 and len({s for _, s in feedback}) == 2       # fresh feedback instances per attempt

    calls = len(agents.calls)
    ev.e2(VERSIONS)
    assert len(agents.calls) == calls
    with pytest.raises(ValueError):                                     # one folder, one kind of evaluation
        ev.e1(VERSIONS)


def test_e7_and_e8_agents_keep_parts_of_their_memory_and_run_on_other_models(run, tmp_path):
    def parts(without):
        d = export.export(run, "round-00001", "problem", tmp_path / f"export{len(list(tmp_path.iterdir()))}", without)
        return d, sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and p.parts[len(d.parts)] in ("kb", "library"))
    full = parts([])[1]
    assert "kb/notes.md" in full and "kb/skills/pose/SKILL.md" in full and any(f.startswith("library/SC/WCT/type/") for f in full)
    assert parts(["skills"])[1] == [f for f in full if not f.startswith("kb/skills/")]
    assert parts(["notes"])[1] == [f for f in full if not f.startswith("kb/") or f.startswith("kb/skills/")]
    d, kept = parts(["library", "notes"])
    assert kept == ["kb/skills/pose/SKILL.md"] and export.about(d)["without"] == ["library", "notes"]
    text = export.context(d, "problem", True, export.about(d)["without"])
    assert "library/:" not in text and "kb/skills/" in text
    with pytest.raises(ValueError):
        export.export(run, "round-00001", "problem", tmp_path / "x", ["weights"])

    agents = Expert()
    settings = SETTINGS | {"e1": SETTINGS["e1"] | {"tasks": SETTINGS["e1"]["tasks"][1:2]}}
    ev = Evaluation(run, "e7", settings, agents, Local(4))
    ev.e1(["round-00001", "round-00001+no-skills", "round-00001+only-skills@claude-haiku-5-5"])
    assert sorted(str(c["model"]) for c in agents.calls) == ["None", "None", "claude-haiku-5-5"]
    ev.e1(["round-00000"])                                              # a later command adds to the same tables
    problems = {r["agent"]: r for r in read(run / "evaluations/e7/problems.csv")}
    assert list(problems) == ["round-00000", "round-00001", "round-00001+no-skills", "round-00001+only-skills@claude-haiku-5-5"]
    assert all(r["status"] == "ok" for r in problems.values())
    only = problems["round-00001+only-skills@claude-haiku-5-5"]
    assert (only["snapshot"], only["memory"], only["model"]) == ("round-00001", "only-skills", "claude-haiku-5-5")
    assert [json.loads(problems[a]["skills_called"]) for a in problems] == [[], ["pose"], [], ["pose"]]
    skills = read(run / "evaluations/e7/skills.csv")
    assert sorted((r["agent"], r["skill"]) for r in skills) == [("round-00001", "pose"), ("round-00001+only-skills@claude-haiku-5-5", "pose")]
    assert len({r["sha"] for r in skills}) == 1
    assert {r["agent"] for r in read(run / "evaluations/e7/results.csv")} == set(problems)
    with pytest.raises(ValueError):
        ev.e1(["round-00001+no-weights"])


class Lib:
    def __init__(self, cards):
        self.cards = {c["id"]: c for c in cards}

    def playable(self, i):
        return self.cards[i]["status"] != "rejected"


class Types:
    @staticmethod
    def open():
        return ["RT.TSP", "SC.A", "SC.B"]


def test_the_problem_set_spreads_over_types_and_rounds():
    cards = [{"id": ids.make_id("PRB", cls, n), "class": cls, "round": rnd, "mode": "seed" if rnd == 0 else "create",
              "status": "rejected" if n == 10 else "active", "evidence": {"regret": gap} if gap is not None else {}}
             for n, (cls, rnd, gap) in enumerate([("RT.TSP", 0, None), ("SC.A", 1, 0.1), ("SC.A", 2, 0.2), ("SC.B", 2, 0.3), ("SC.A", 4, 0.1),
                                                  ("SC.A", 6, 0.5), ("SC.B", 6, 0.2), ("SC.B", 6, None), ("SC.C", 6, 0.9), ("SC.B", 6, 0.9)], 1)]
    chosen = choose_problems(Lib(cards), Types(), {"start": 2, "easy": 2, "medium": 1, "hard": 2}, seed=1)
    by = {}
    for p in chosen:
        by.setdefault(p["tier"], []).append(p)
    assert [p["class"] for p in by["start"]] == ["RT.TSP"]
    assert sorted(p["class"] for p in by["easy"]) == ["SC.A", "SC.B"] and [p["round"] for p in by["medium"]] == [4]
    assert [(p["class"], p["regret"]) for p in by["hard"]] == [("SC.A", 0.5), ("SC.B", 0.2)]   # not rejected, not a closed type
    assert chosen == choose_problems(Lib(cards), Types(), {"start": 2, "easy": 2, "medium": 1, "hard": 2}, seed=1)
