"""Whole rounds with scripted agents, trusted code and the local backend."""
import json
import re
import shutil
import subprocess
import tarfile

import pytest

from scripted import ALG, README, Scripted, open_system
from seos import ids, views
from seos.agents import read_transcript, trial_tool
from seos.files import read_jsonl
from seos.lint import NOT_ACCEPTED, check_draft
from seos.store import Store
from seos.transport import Slurm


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
    assert len(s.rows) == 8 and all(r["status"] == "ok" for r in s.rows), s.rows
    rec = play_round(s)
    assert rec["plan"]["generation_minutes"] == 16                       # kept within the limits
    assert rec["first_check_failures"]["problem"]["windows"] == [NOT_ACCEPTED]
    assert "tour must be" in str(rec["first_check_failures"]["algorithm"]["broken"])
    assert len(rec["rosters"]["problem"]) == 2 and len(rec["rosters"]["algorithm"]) == 1     # the repaired entry is in
    evaluations = {(ids.class_of(r["problem"]), r["evaluation"]) for r in s.rows if r["round"] == 1}
    assert evaluations == {("RT.TSP", "1"), ("RT.TSP", "2"), ("RT.TSP", "3"), ("PK.OBPP", "1")}

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # symmetric visibility, with code
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/opponent/{opp}.*\.py$", k) for k in seen) and "inbox/scores.csv" in seen
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {r["seed"] for r in s.rows}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent
    assert "VRPTW" not in everything
    assert all(c["status"] == "reviewed" for c in s.lib["problem"].cards.values())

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
    lib = s.lib["algorithm"]
    entry = next(i for i, c in lib.cards.items() if c["round"] == 1)
    lib.update(entry, "test", status="checked")
    assert s._apply(lib, {"id": entry, "action": "return", "reason": "README is wrong"})
    assert not s._apply(lib, {"id": entry, "action": "approve"})         # must be corrected first
    s.step()                                                             # plan
    s.step()                                                             # write
    seen = agents.seen["algorithm_generator"][-1]["inbox/feedback.yaml"]
    assert "accepted after repair" in seen and entry in seen and "README is wrong" in seen
    assert "E17" in agents.seen["problem_generator"][-1]["inbox/feedback.yaml"]
    assert "README is wrong" not in "".join(agents.seen["problem_generator"][-1].values())

    fix = s.side["algorithm"] / "outbox" / f"{entry}.md"
    fix.write_text(README["algorithm"] + "corrected\n")
    s.step()                                                             # admit
    assert lib.cards[entry]["status"] == "checked" and "corrected" in (lib.dir(entry) / "README.md").read_text()
    s.step()                                                             # play
    look = [r for r in s.rows if r["round"] == 2 and r["evaluation"] == "look_back"]
    assert look and {ids.class_of(r["problem"]) for r in look} <= {"RT.TSP", "PK.OBPP"}
    s.step()
    progress = agents.seen["meta"][-1]["inbox/progress.csv"]
    assert "RT.TSP,0,0," in progress and "RT.TSP,0,1," in progress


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
                                      "algorithm_generator_repair", "problem_curator", "algorithm_curator"}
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
    for a, b in ((0, 1), (2.9, 3), (3, 3.4), (11, 13), (23, 24), (24, 35), (35, 48.1)):
        s.state["elapsed_s"] = b * 3600
        due.append([x for x in s._close_round(a * 3600) if x.startswith("hour")])
    assert due == [[], ["hour-003"], [], ["hour-012"], ["hour-024"], [], ["hour-036", "hour-048"]]

    s = make()
    play_round(s)
    store = Store(tmp_path / "forked")
    store.fork(s.store, "hour-000")
    old = open_system(tmp_path / "forked", agents)
    assert old.state["round"] == 1 and len(old.rows) == 8 and len(old.lib["algorithm"].cards) == 4
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 2 and s.state["round"] == 2


def test_trial_tool_protocol():
    asked = []
    with trial_tool(lambda a: asked.append(a) or "gap 0.1") as mcp:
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
                       ("x=1", "solve")):
        assert word in " ".join(check_draft("algorithm", meta, code, readme, lib, sealed))
    assert check_draft("algorithm", meta | {"class": "PK.MKP"}, ALG, readme, lib, sealed) == [NOT_ACCEPTED]
    same = lib.code(next(i for i in lib.cards if "TSP" in i))
    assert "identical" in " ".join(check_draft("algorithm", meta, same + "\n\n", readme, lib, sealed))


def test_login_node_is_never_used_for_work():
    s = Slurm("x", {"host": "nowhere"})
    for cmd in ("tar xzf - -C x", "cat > a && gzip -d a", "python3 x.py", "cat a | sort", "ls; awk 1 f"):
        with pytest.raises(ValueError):
            s.ssh(cmd)
