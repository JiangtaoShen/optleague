"""Whole rounds with scripted agents, trusted code and the local backend."""
import json
import re
import shutil
import subprocess
import tarfile
import time

import pytest
import yaml

from scripted import ALG, README, Scripted, open_system
from seos import governance, ids, kb, lint, loop, views
from seos.agents import lab_tool, read_transcript
from seos.files import read_jsonl
from seos.lint import NOT_ACCEPTED, check_draft
from seos.store import Store
from seos.transport import ClusterUnavailable, JobFailed, Slurm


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
    make, agents = setup
    s = make()
    assert len(s.rows) == 6 and all(r["status"] == "ok" for r in s.rows), s.rows
    rec = play_round(s)
    assert rec["plan"]["generation_minutes"] == 16                       # kept within the limits
    assert rec["first_check_failures"]["problem"]["windows"] == [NOT_ACCEPTED]
    assert "tour must be" in str(rec["first_check_failures"]["algorithm"]["broken"])
    assert len(rec["rosters"]["problem"]) == 2 and len(rec["rosters"]["algorithm"]) == 1     # the repaired entry is in
    evaluations = {(ids.class_of(r["problem"]), r["evaluation"]) for r in s.rows if r["round"] == 1}
    assert evaluations == {("RT.TSP", "1"), ("RT.TSP", "2"), ("RT.TSP", "3"), ("RT.TSP", "first"), ("PK.OBPP", "1")}

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # symmetric visibility, with code
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/opponent/{opp}.*\.py$", k) for k in seen) and "inbox/scores.csv" in seen
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {r["seed"] for r in s.rows}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent
    assert "VRPTW" not in everything
    assert all(c["status"] == "active" for c in s.lib["problem"].cards.values())

    s = make()                                                           # from disk; then void one entry, publish another
    bad = next(i for i in s.state["rosters"]["problem"] if "TSP" in i)
    good = next(i for i, c in s.lib["algorithm"].cards.items() if c["evidence"]["runs"] >= 2)
    s.cfg["publish_min_runs"] = 2
    verdict = {"id": bad, "legitimate": False, "reason": "test"}
    agents.verdicts = [verdict, {**verdict, "legitimate": True}, {**verdict, "id": "PRB-RT-TSP-000099-X"}, "junk", {"id": 3}]
    agents.publish = [good, bad, "PRB-XX", {}]
    rec = play_round(s)
    assert rec["verdicts"] == [verdict] and rec["published"] == [good]
    new = {i for side in s.lib for i, c in s.lib[side].cards.items() if c["round"] == 1}
    asked = agents.seen["meta"][-1]["task"].split("## Judge")[1].split("Give a verdict")[0]
    assert all(i in asked for i in new) and good not in asked and new - {*s.state["judged"]} == new - {bad}
    assert s.lib["problem"].cards[bad]["status"] == "rejected" and s.lib["algorithm"].cards[good]["status"] == "published"
    assert not any(bad in k for k in agents.seen["algorithm_generator"][-1] if k.startswith("inbox/opponent"))
    assert all(r["problem"] != bad for r in s.rows if r["round"] == 2)
    assert "False" in views.scores(s.rows, s.legitimate) and make().state["round"] == 3


def test_feedback_reaches_the_right_agent(setup):
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    seen = {side: agents.seen[f"{side}_generator"][-2]["inbox/feedback.yaml"] for side in s.side}
    assert "accepted after repair" in seen["algorithm"] and "E17" not in seen["algorithm"]
    assert "E17" in seen["problem"] and "bad or repeated folder name" in seen["problem"]
    look = [r for r in s.rows if r["round"] == 2 and r["evaluation"] == "look_back"]
    assert look and {ids.class_of(r["problem"]) for r in look} <= {"RT.TSP", "PK.OBPP"}


def test_each_side_keeps_its_own_library(setup):
    """Retired entries stay playable; a new README is judged again, whatever the first verdict was; nothing else is touched."""
    make, agents = setup
    s = make()
    play_round(s)
    lib, out = s.lib["algorithm"], s.side["algorithm"] / "outbox"
    old, bad, good = (next(i for i, c in lib.cards.items() if c["mode"] == "seed" and x in i) for x in ("TSP", "OBPP", "CVRP"))
    lib.update(bad, "test", status="rejected")
    lib.update(good, "test", status="published")
    prb = next(iter(s.lib["problem"].cards))
    s.step()
    s.step()
    (out / "library.json").write_text(json.dumps([
        {"id": old, "retire": "outdone"}, {"id": bad, "retire": "hide it"}, {"id": good, "retire": "x"}, {"id": prb, "retire": "theirs"},
        {"id": good, "summary": "a better line"}, {"id": good, "summary": "with time windows"}, {"id": [1]}, 7]))
    for i in (bad, good):
        (out / f"{i}.md").write_text(README["algorithm"] + "corrected\n")
    (out / f"{old}.md").write_text("no sections")
    (out / f"{prb}.md").write_text(README["problem"])
    s.step()
    assert [lib.cards[i]["status"] for i in (old, bad, good)] == ["retired", "rejected", "active"]
    assert lib.cards[good]["summary"] == "a better line" and s.lib["problem"].cards[prb]["status"] == "active"
    assert "corrected" in (lib.dir(bad) / "README.md").read_text() and "corrected" not in (lib.dir(old) / "README.md").read_text()
    assert len([e for e in s.state["feedback"]["algorithm"]["not_accepted"] if e["outcome"] == "ignored"]) == 7
    assert lib.playable(old) and old in s._seeds("algorithm", "RT.TSP") and not {bad, good} & set(s.state["judged"])
    s.step()
    assert len(s.store.read("rounds")[-1]["library_changes"]["algorithm"]) == 4
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "README is right now"} for i in (bad, good)]
    s.cfg["publish_min_runs"], agents.publish = 1, [good, bad]
    s.step()
    assert {bad, good} <= set(s.state["judged"]) and lib.cards[bad]["status"] == "active"
    assert bad in agents.seen["meta"][-1]["task"].split("## Judge")[1]
    assert lib.cards[good]["status"] == "active"                         # approval needs the new verdict first


def test_costs_per_agent(setup):
    make, _ = setup
    s = make()
    play_round(s)
    s.store.charge(round=1, kind="agent", name="09_meta_again", usd=0.5, tokens={"output_tokens": 1500}, cost_complete=False)
    costs = s.store.costs()
    assert set(costs) == {"meta", "problem_generator", "algorithm_generator"} and costs["problem_generator"]["calls"] == 2
    assert abs(sum(a["usd"] for a in costs.values()) - s.store.spent()["usd"]) < 1e-6 and s.store.costs(7) == {}
    text = views.costs(costs, 2.0)
    assert "0.51" in text and "1,500" in text and "total" in text and "1 calls were stopped" in text
    assert views.costs({}, 0).startswith("agent")


def test_trials_accounts_archive(setup):
    make, agents = setup
    s = make()
    rec = play_round(s)
    ran = agents.trials["ran"]
    assert "broken,PRB-RT-TSP" in ran and "failed" in ran and "# good: median gap" in ran and "Trials left: 3" in ran
    assert all("not counted" in agents.trials[k] for k in ("outside", "foreign", "junk"))
    assert rec["trials"] == {"problem": 0, "algorithm": 1} and not any(r["evaluation"] == "trial" for r in s.rows)
    assert ",4,1," in views.activity(s.store.read("rounds"), ("problem", "algorithm"))

    ledger = read_jsonl(s.store.ledger)
    jobs = [r for r in ledger if r["kind"] != "agent"]
    assert {r["kind"] for r in jobs} == {"check", "trial", "match"}
    assert all(0 < r["busy_core_hours"] <= r["core_hours"] * 1.5 for r in jobs)
    files = archived(s, 1)
    calls = {k.split("/")[0] for k in files if "/" in k}
    assert {c[3:] for c in calls} == {"meta", "problem_generator", "algorithm_generator", "problem_generator_repair",
                                      "algorithm_generator_repair"}
    assert all(f"{c}/task.md" in files and json.loads(files[f"{c}/result.json"])["status"] == "ok" for c in calls)
    assert {"r00001c1.json", "r00001c2.json", "r00001ta1.json", "r00001m.json"} <= set(files)
    assert "# v2" in files["r00001ta1.json"]                             # the tested draft and its result are kept
    assert [p.name for p in s.store.archive.iterdir() if p.is_dir()] == []
    old = s.store._git("show", "round-00001:meta/outbox/plan.json")
    assert json.loads(old)["reasons"] == "test"                          # what agents wrote stays in the history


def test_snapshots_and_forks(setup, tmp_path):
    make, agents = setup
    s = make()
    assert [x["version"] for x in s.store.read("snapshots")] == ["hour-000"]
    due = []
    for hours in (1, 3, 3.4, 13, 24, 35, 48.1, 167.9, 168.2):
        s.state["elapsed_s"] = hours * 3600
        due.append([x for x in s._close_round() if x.startswith("hour")])
    assert due[:7] == [[], ["hour-003"], [], ["hour-006", "hour-012"], ["hour-024"], [], ["hour-036", "hour-048"]]
    assert due[7][-1] == "hour-156" and due[8] == ["hour-168"]

    s = make()
    s.state["elapsed_s"] = s.state["snapshots_until_s"] = 3 * 3600 - 0.05        # the hour strikes while the Meta-Agent plans
    play_round(s)
    assert s.store.read("snapshots")[-1]["version"] == "hour-003" and "hour-003" in s.store._git("tag")
    store = Store(tmp_path / "forked")
    store.fork(s.store, "hour-000")
    old = open_system(tmp_path / "forked", agents)
    assert old.state["round"] == 1 and len(old.rows) == 6 and len(old.lib["algorithm"].cards) == 3
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 2 and s.state["round"] == 2


def test_meta_agent_steers_the_round(setup):
    """Classes, a pause, opponents called back and requests all take effect, and the sides' answers come back."""
    make, agents = setup
    s = make()
    play_round(s)
    old = {side: next(i for i, c in s.lib[side].cards.items() if c["mode"] == "seed" and "TSP" in i) for side in s.lib}
    other = next(i for i in s.lib["problem"].cards if "CVRP" in i)
    agents.plan = {"classes": ["RT.TSP", "XX", 5], "writers": ["algorithm"], "opponents": [old["problem"], old["algorithm"], other, "PRB-X", {}],
                   "requests": {"algorithm": ["beat the first algorithm", " ", 7, "b", "c", "d"], "problem": ["never asked"]}, "problem_roster": 0}

    def trouble(role, task):
        if role == "algorithm_generator" and task.startswith("# Round"):
            assert "1. beat the first algorithm" in task and "### RT.CVRP" not in task and "never asked" not in task
            (s.side["algorithm"] / "outbox/replies.json").write_text(json.dumps([{"request": 1, "done": True, "note": "yes"}, {"request": "2"}, 3]))
    agents.trouble = trouble
    writers = len(agents.seen["problem_generator"])
    rec = play_round(s)
    assert rec["plan"]["classes"] == ["RT.TSP"] and rec["plan"]["problem_roster"] == 1
    assert rec["called"] == {"problem": [old["problem"]], "algorithm": [old["algorithm"]]}
    assert len(agents.seen["problem_generator"]) == writers and rec["rosters"]["problem"] == [] and rec["new_entries"]["problem"] == []
    assert s.state["fielded"]["problem"]["RT.TSP"] and s.state["fielded"]["problem"]["PK.OBPP"]        # a pause loses nothing
    rows = [r for r in s.rows if r["round"] == 2]
    assert {ids.class_of(r["problem"]) for r in rows} == {"RT.TSP"}
    assert any(r["evaluation"] == "called" and r["problem"] == old["problem"] for r in rows)
    assert any(k.startswith(f"inbox/opponent/{old['problem']}") for k in agents.seen["algorithm_generator"][-2])
    agents.trouble, agents.plan = lambda role, task: None, {"classes": "x"}
    s.step()
    seen = agents.seen["meta"][-1]
    assert old["problem"] in seen["inbox/last_plan.yaml"]
    assert "note: 'yes'" in seen["inbox/replies.yaml"] and seen["inbox/replies.yaml"].count("no answer") == 2
    assert "algorithm" in seen["inbox/activity.csv"] and "2,problem,0,0,0,0,0,0,,paused" in seen["inbox/activity.csv"]
    assert set(s.state["plan"]["classes"]) == {"RT.CVRP", "PK.OBPP"}     # no usable choice: those that waited longest


def test_meta_agent_is_sent_back_once(setup):
    """It may not skip the verdicts or a check that is due; what it has saved stays."""
    make, agents = setup
    s = make()
    agents.plan = {"issues": [{"symptom": "a", "action": "b", "check_round": 2}]}
    assert "meta_again" not in play_round(s)["agents"]                   # nothing to judge, nothing due
    agents.plan, calls = {}, len(agents.seen["meta"])
    rec = play_round(s)
    first, second = agents.seen["meta"][calls:]
    assert second["task"].startswith("# You stopped") and "due for I-001" in second["task"] and "verdicts on" in second["task"]
    assert "outbox/plan.json" in second and "meta_again" in rec["agents"]
    fair = [{"id": i, "legitimate": True, "reason": "x"} for side in s.lib for i, c in s.lib[side].cards.items() if i not in s.state["judged"]]
    agents.verdicts, agents.plan = fair, {"issues": [{"id": "I-001", "status": "solved", "result": "yes"}]}
    assert "meta_again" not in play_round(s)["agents"] and s.state["issues"]["closed"]


def test_missing_class_is_reported_not_fatal(setup):
    """A side that ignores a class in play, or fields a class that is not, hears of it; the class keeps its opponents."""
    make, agents = setup
    s = make()
    agents.plan = {"classes": ["RT.CVRP", "PK.OBPP"]}
    rec = play_round(s)
    assert rec["not_delivered"] == {"problem": ["RT.CVRP"], "algorithm": ["PK.OBPP", "RT.CVRP"]}
    assert "not in play" in str(rec["first_check_failures"]["problem"]["small"]) and rec["rosters"]["algorithm"] == []
    agents.plan = {"classes": ["RT.TSP"]}
    play_round(s)
    assert {r["evaluation"] for r in s.rows if r["round"] == 2} >= {"1", "2"}


def test_experiments_and_reviews(setup):
    make, agents = setup
    s = make()
    p, a = (next(i for i in s.lib[side].cards if "TSP" in i) for side in ("problem", "algorithm"))
    ask = {"question": "does the seed hold?", "problems": [p], "algorithms": [a], "instances": 1}
    agents.experiments = [ask, ask | {"question": ""}, ask | {"problems": ["PRB-RT-TSP-000099-X"]}, ask | {"algorithms": []}, "x",
                          ask | {"instances": 99}, ask]
    agents.plan = {"review_next": True}
    rec = play_round(s)
    ran = agents.results
    assert f"# {a}: mean gap" in ran[0] and "best or equal best on 1" in ran[0] and "Experiments left: 1" in ran[0]
    assert all("not counted" in x for x in ran[1:5]) and "over 4 runs" in ran[5] and "no experiments left" in ran[6]
    assert rec["experiments"] == 2 and not any(r["evaluation"] == "experiment" for r in s.rows)
    assert not rec["review"] and "review round" not in agents.seen["meta"][-1]["task"]
    agents.experiments, agents.plan = [], {}
    rec = play_round(s)
    seen = agents.seen["meta"][-1]
    assert rec["review"] and s.state["last_review"] == 2 and "This is a review round" in seen["task"]
    assert "does the seed hold?" in seen["inbox/experiments.csv"] and "meta" in rec["agents"]
    assert not play_round(s)["review"]
    s.state["last_review"] = s.state["round"] - 10
    assert play_round(s)["review"]
    assert "Not played for a long time" not in seen["task"]
    s.state["round"] += 5
    s.step()
    assert re.search(r"Not played for a long time:.* RT.CVRP \(9 rounds\)", agents.seen["meta"][-1]["task"])


def test_opponents_in_either_form():
    assert governance.opponents({"opponents": ["a", 1, {}]}) == ["a"]
    assert governance.opponents({"opponents": {"problem": ["a"], "algorithm": ["b", None], "x": "c"}}) == ["a", "b"]
    assert governance.opponents({"opponents": "a"}) == governance.opponents({}) == []


def test_issue_list():
    new = {"symptom": "only one class", "action": "play all", "check_round": 500}
    issues, changes = governance.update_issues({"open": [], "closed": [], "count": 0}, {"issues": [
        new, {"symptom": "no action"}, 5, {"id": "I-009", **new}, {**new, "check_round": True}]}, 7, 12)
    assert [i["id"] for i in issues["open"]] == ["I-001", "I-002"] == [c["id"] for c in changes]
    assert issues["open"][0]["check_round"] == 37 and issues["open"][1]["check_round"] == 12
    issues, _ = governance.update_issues(issues, {"issues": [{"id": "I-001", "status": "solved"}]}, 8, 12)
    assert len(issues["open"]) == 2                              # closed only with a result
    issues, changes = governance.update_issues(issues, {"issues": [{"id": "I-001", "status": "solved", "result": "gap halved"}, *[new] * 20]}, 9, 3)
    assert [i["id"] for i in issues["closed"]] == ["I-001"] and issues["closed"][0]["closed_round"] == 9
    assert [i["id"] for i in issues["open"]] == ["I-002", "I-003", "I-004"] and len(changes) == 3
    for t in range(10, 40):
        issues, _ = governance.update_issues(issues, {"issues": [{"id": i["id"], "status": "dropped", "result": "x"} for i in issues["open"]] + [new]}, t, 3)
    assert len(issues["closed"]) == 12 and issues["count"] == 34 and issues["closed"][-1]["closed_round"] == 39


def test_yardstick_compares_on_the_same_instances():
    p, seed, prev, best, weak = "PRB-RT-TSP-000001-X", "S", "P", "N1", "N2"
    row = lambda a, i, gap, ev="yardstick", status="ok": {"round": 4, "evaluation": ev, "problem": p, "algorithm": a, "instance": i, "status": status, "gap": gap}
    rows = [row(seed, 0, .2), row(seed, 1, .4), row(prev, 0, .1), row(prev, 1, .3), row(best, 0, .1), row(best, 1, .5),
            row(weak, 0, .9), row(weak, 1, 1.0, status="failed"), row(best, 2, 0.0), row(seed, 0, 1.0, "1"), row(seed, 2, None, status="no_reference")]
    (out,) = views.yardstick(rows, lambda r: True, {seed}, {4: {best, weak}})
    assert out["instances"] == 2 and abs(out["first_mean_gap"] - .3) < 1e-9 and abs(out["previous_mean_gap"] - .2) < 1e-9
    assert abs(out["new_mean_gap"] - .3) < 1e-9 and (out["new_better"], out["new_worse"]) == (1, 1)     # instance 2 has no comparison


def test_yardstick_in_a_run(setup):
    make, agents = setup
    s = make()
    for _ in range(3):
        play_round(s)
    s.step()
    assert re.search(r"\n3,RT.TSP,\d+,\d+,0\.", agents.seen["meta"][-1]["inbox/yardstick.csv"])
    assert agents.seen["algorithm_generator"][-1]["inbox/yardstick.csv"].startswith("round,class")


def test_emptied_notes_are_deleted(tmp_path):
    (tmp_path / "failures").mkdir()
    (tmp_path / "failures/a.md").write_text(" \n")
    (tmp_path / "failures/b.md").write_text("kept")
    assert kb.rebuild_index(tmp_path) == 1 and not (tmp_path / "failures/a.md").exists()


def test_trial_tool_protocol():
    asked = []
    with lab_tool("trial", lambda a: asked.append(a) or "gap 0.1") as mcp:
        server = mcp["mcpServers"]["lab"]
        p = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for m in ({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                  {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                  {"id": 3, "method": "tools/call", "params": {"name": "trial", "arguments": {"entries": ["a"]}}}):
            p.stdin.write(json.dumps({"jsonrpc": "2.0"} | m) + "\n")
            p.stdin.flush()
        got = [json.loads(p.stdout.readline()) for _ in range(3)]
        p.stdin.close()
        assert p.wait(10) == 0
    assert got[1]["result"]["tools"][0]["name"] == "trial" and got[2]["result"]["content"][0]["text"] == "gap 0.1"
    assert asked == [{"entries": ["a"]}]


def test_cut_short_call_keeps_its_tokens(tmp_path):
    f = tmp_path / "t.jsonl"
    part = {"type": "assistant", "message": {"id": "m1", "model": "x", "usage": {"input_tokens": 5, "output_tokens": 7}}}
    f.write_text("\n".join(map(json.dumps, (part, part))) + "\n{cut")
    final, tokens, models = read_transcript(f)
    assert final is None and tokens["output_tokens"] == 7 and models == ["x"]


def test_lint(setup):
    make, _ = setup
    s = make()
    lib, sealed = s.lib["algorithm"], s.sealed
    meta, readme = {"name": "abc", "class": "RT.TSP", "summary": "s"}, README["algorithm"]
    for code, word in (("import os\n" + ALG, "os"), (ALG + "open('x')", "open"), (ALG + "x=().__class__", "__class__"),
                       ("import dataclasses\n" + ALG + "dataclasses.sys", "sys"), ("x=1", "solve")):
        assert word in " ".join(check_draft("algorithm", meta, code, readme, lib, sealed))
    assert check_draft("algorithm", meta | {"class": "PK.MKP"}, ALG, readme, lib, sealed) == [NOT_ACCEPTED]
    same = lib.code(next(i for i in lib.cards if "TSP" in i))
    assert "identical" in " ".join(check_draft("algorithm", meta, same + "\n\n", readme, lib, sealed))


def test_cards_and_texts_are_taken_with_care(setup, tmp_path):
    make, _ = setup
    lib = make().lib["algorithm"]
    good = {"name": "abc", "class": "RT.TSP", "summary": "s"}
    for bad in ({"class": ["RT.TSP"]}, {"name": 5}, {"summary": "a\nb"}, {"summary": "a|b"}, {"summary": "by me@example.com"}):
        assert check_draft("algorithm", good | bad, ALG, README["algorithm"], lib, []), bad
    assert "e-mail" in str(check_draft("algorithm", good, ALG + "# me@example.com\n", README["algorithm"], lib, []))
    card = tmp_path / "card.yaml"
    for text in ("a: &a [x, x]\nb: [*a, *a]\n", "x" * 2001, "[" * 1900):
        card.write_text(text)
        with pytest.raises((ValueError, yaml.YAMLError)):
            lint.read_card(card)
    (tmp_path / "kb/failures").mkdir(parents=True)
    (tmp_path / "kb/failures/n.md").write_text("note by me@example.com")
    assert kb.rebuild_index(tmp_path / "kb") == 1 and "example" not in (tmp_path / "kb/failures/n.md").read_text()


def test_large_classes_stay_readable(setup):
    """The index an agent reads every round has a fixed size; nothing drops out of the complete list."""
    make, _ = setup
    lib = make().lib["algorithm"]
    made = [lib.add({"name": f"n{i}", "class": "RT.TSP", "summary": f"entry {i}"}, f"# {i}", "", 1, "create", None, {})
            for i in range(80)]
    lib.set_evidence({i: {"runs": 1, "median_gap": 1 - k / 100} for k, i in enumerate(reversed(made))})
    lib.rebuild_index()
    short, full = ((lib.root / "RT/TSP" / n).read_text() for n in ("index.md", "all.md"))
    assert short.count("| [ALG") == 60 and made[0] in short and made[-1] in short and made[40] not in short
    assert all(i in full for i in made)
    assert len(loop.newest([lib.cards.values(), []], 20)) == 20 and loop.newest([lib.cards.values()], 1) == [made[-1]]


def test_illegitimate_opponents_do_not_count_as_evidence(setup):
    make, _ = setup
    s = make()
    alg, prob = (next(i for i in s.lib[side].cards if "TSP" in i) for side in ("algorithm", "problem"))
    assert s.lib["algorithm"].cards[alg]["evidence"]["runs"] > 0
    s.lib["problem"].update(prob, "test", status="rejected")
    play_round(s)
    assert prob not in str(s.lib["algorithm"].cards[alg]["evidence"])


def test_rounds_without_a_common_class_are_not_a_fault(setup, monkeypatch):
    make, _ = setup
    s = make()
    monkeypatch.setattr(s, "_match", lambda: [])
    for _ in range(4):
        play_round(s)
    assert s.state["rounds_without_scores"] == 0


@pytest.mark.parametrize("reachable,error", [(True, JobFailed), (False, ClusterUnavailable)])
def test_a_lost_connection_is_not_a_failed_job(monkeypatch, reachable, error):
    s, start = Slurm("x", {"host": "nowhere"}), time.time()

    def ssh(command, **_):
        if time.time() - start > 0.2 and not reachable:
            raise ClusterUnavailable("no network")
        return b"RUNNING"
    monkeypatch.setattr(s, "ssh", ssh)
    clock = iter(range(0, 10**6, 60))                            # every look at the clock is a minute later
    monkeypatch.setattr("seos.transport.time", type("T", (), {"time": lambda: next(clock), "sleep": lambda s: time.sleep(0.05)}))
    with pytest.raises(error):
        s._wait("1", "d", 60 * 40, 0)


def test_login_node_is_never_used_for_work():
    s = Slurm("x", {"host": "nowhere"})
    for cmd in ("tar xzf - -C x", "cat > a && gzip -d a", "python3 x.py", "cat a | sort", "ls; awk 1 f"):
        with pytest.raises(ValueError):
            s.ssh(cmd)
