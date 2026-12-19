"""Whole rounds with scripted agents, trusted code and the local backend."""
import gzip
import json
import re
import shutil
import subprocess
import tarfile
import time

import pytest
import yaml

from own_type import OWN, TYPE
from scripted import ALG, README, ROOT, Scripted, define, draft, open_system
from seos import governance, ids, kb, lint, loop, outbox, tasks, views
from seos.agents import AgentResult, lab_tool, paths_read, price, read_transcript, this_call
from seos.files import read_jsonl
from seos.library import OTHER
from seos.worker.host import PACKED
from seos.lint import check_draft
from seos.store import Store
from seos.transport import ClusterUnavailable, JobFailed, Slurm
from seos.trial import TrialDesk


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
    make, agents = setup
    s = make()
    assert len(s.rows) == 12 and all(r["status"] == "ok" for r in s.rows), s.rows
    rec = play_round(s)
    assert rec["plan"]["generation_minutes"] == 18                       # kept within the limits
    assert rec["first_check_failures"]["problem"]["windows"] == ["import of os is not allowed"]
    assert "tour must be" in str(rec["first_check_failures"]["algorithm"]["broken"])
    assert len(rec["rosters"]["problem"]) == 2 and len(rec["rosters"]["algorithm"]) == 1     # the repaired entry is in
    evaluations = {(ids.class_of(r["problem"]), r["evaluation"]) for r in s.rows if r["round"] == 1}
    assert evaluations == {("RT.TSP", "1"), ("RT.TSP", "2"), ("RT.TSP", "3"), ("RT.TSP", "first"), ("PK.OBPP", "1")}, evaluations

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # symmetric visibility, with code
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/opponent/{opp}.*\.py$", k) for k in seen) and "inbox/scores.csv" in seen
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {r["seed"] for r in s.rows}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent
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
    asked = last_plan(agents)["task"].split("## Judge")[1].split("Give a verdict")[0]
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
    assert "accepted after repair" in seen["algorithm"] and "import of os" not in seen["algorithm"]
    assert "import of os" in seen["problem"] and "bad or repeated folder name" in seen["problem"]
    assert not [r for r in s.rows if r["round"] == 2 and r["evaluation"] == "look_back"]     # only seeds are older yet
    play_round(s)
    look = [r for r in s.rows if r["round"] == 3 and r["evaluation"] == "look_back"]
    assert look and {ids.class_of(r["problem"]) for r in look} <= {"RT.TSP", "PK.OBPP"}
    assert all(s.lib["algorithm"].cards[r["algorithm"]]["mode"] != "seed" for r in look)    # the seeds play as "first"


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
        {"id": good, "summary": "a better line"}, {"id": good, "summary": "a | b"}, {"id": [1]}, 7]))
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
    s.step()
    assert len(s.store.read("rounds")[-1]["library_changes"]["algorithm"]) == 4
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "README is right now"} for i in (bad, good)]
    s.cfg["publish_min_runs"], agents.publish = 1, [good, bad]
    s.step()
    assert {bad, good} <= set(s.state["judged"]) and lib.cards[bad]["status"] == "active"
    assert bad in last_plan(agents)["task"].split("## Judge")[1]
    assert lib.cards[good]["status"] == "active"                         # approval needs the new verdict first


def test_costs_per_agent(setup):
    make, _ = setup
    s = make()
    play_round(s)
    s.store.charge(round=1, kind="agent", name="09_meta_again", usd=0.5, tokens={"output_tokens": 1500}, cost_complete=False, estimated=True)
    s.store.charge(round=1, kind="agent", name="10_algorithm_generator", usd=0.0, cost_complete=False)
    costs = s.store.costs()
    assert set(costs) == {"meta", "problem_generator", "algorithm_generator", "problem_reflect", "algorithm_reflect"}
    assert costs["problem_generator"]["calls"] == 2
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
                                      "algorithm_generator_repair", "problem_reflect", "algorithm_reflect"}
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
    assert old.state["round"] == 1 and len(old.rows) == 12 and len(old.lib["algorithm"].cards) == 3
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 2 and s.state["round"] == 2


def test_meta_agent_steers_the_round(setup):
    """A pause, opponents called back and requests all take effect, and the sides' answers come back."""
    make, agents = setup
    s = make()
    play_round(s)
    old = {side: next(i for i, c in s.lib[side].cards.items() if c["mode"] == "seed" and "TSP" in i) for side in s.lib}
    other = next(i for i in s.lib["problem"].cards if "CVRP" in i)
    agents.plan = {"writers": ["algorithm"], "opponents": [old["problem"], old["algorithm"], other, "PRB-X", {}],
                   "requests": {"algorithm": ["beat the first algorithm", " ", 7, "b", "c", "d"], "problem": ["never asked"]}, "problem_roster": 0}

    def trouble(role, task):
        if role == "algorithm_generator" and task.startswith("# Round"):
            assert "1. beat the first algorithm" in task and "never asked" not in task
            (s.side["algorithm"] / "outbox/replies.json").write_text(json.dumps([{"request": 1, "done": True, "note": "yes"}, {"request": "2"}, 3]))
    agents.trouble = trouble
    writers = len(agents.seen["problem_generator"])
    rec = play_round(s)
    assert rec["plan"]["problem_roster"] == 1
    assert rec["called"] == {"problem": [old["problem"], other], "algorithm": [old["algorithm"]]}
    assert len(agents.seen["problem_generator"]) == writers and rec["rosters"]["problem"] == [] and rec["new_entries"]["problem"] == []
    assert s.state["fielded"]["problem"]["RT.TSP"] and s.state["fielded"]["problem"]["PK.OBPP"]        # a pause loses nothing
    rows = [r for r in s.rows if r["round"] == 2]
    assert {ids.class_of(r["problem"]) for r in rows} == {"RT.TSP"}
    assert any(r["evaluation"] == "called" and r["problem"] == old["problem"] for r in rows)
    assert any(k.startswith(f"inbox/opponent/{old['problem']}") for k in agents.seen["algorithm_generator"][-2])
    agents.trouble, agents.plan = lambda role, task: None, {}
    s.step()
    seen = agents.seen["meta"][-1]
    assert old["problem"] in seen["inbox/last_plan.yaml"]
    assert "note: 'yes'" in seen["inbox/replies.yaml"] and seen["inbox/replies.yaml"].count("no answer") == 2
    assert "algorithm" in seen["inbox/activity.csv"] and "2,problem,0,0,0,0,,0,0,,,paused" in seen["inbox/activity.csv"]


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
    assert {("algorithm_generator", "# Repair"), ("algorithm_generator", "# After the match of round 3")} <= \
        {(role, head) for role, head, _ in agents.conversations[start:]}
    assert all(len(v) == 1 for v in by_role.values()) and len(set.union(*by_role.values())) == len(by_role) == 3
    assert set.union(*by_role.values()) <= agents.kept
    for side in ("problem", "algorithm"):
        first, *later = [c["task"] for c in agents.seen[f"{side}_generator"] if c["task"].startswith("# Round")]
        assert "## Read" in first and later and all("## Read" not in x and "as before" in x for x in later)


@pytest.mark.parametrize("who", ["meta", "problem", "algorithm"])
def test_an_agent_hands_over_when_its_context_is_full(setup, who):
    """Once its context reaches its limit, an agent writes a handover in its next plan or reflection; a new conversation
    then starts from it with the whole task. The others go on."""
    make, agents = setup
    s = make()
    role = "meta" if who == "meta" else f"{who}_generator"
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
    assert len(asked) == 1 and asked[0].startswith("# Round" if who == "meta" else "# After the match")
    assert (s._home(who) / "kb" / "handover.md").exists()
    agents.context = 10
    play_round(s)
    task = next(c["task"] for c in agents.seen[role] if c["task"].startswith("# Round") and "## Read" in c["task"] and
                "handed over to you in kb/handover.md" in c["task"])
    assert "## Hand over" not in task and s._session(s._home(who)) != session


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
    assert second["task"].startswith("# You stopped") and "verdicts on" in second["task"]
    assert "This was the task" not in second["task"]                     # it goes on in the same conversation
    assert "outbox/plan.json" in second and "meta_again" in rec["agents"]
    fair = [{"id": i, "legitimate": True, "reason": "x"} for side in s.lib for i, c in s.lib[side].cards.items() if i not in s.state["judged"]]
    agents.verdicts = fair
    assert "meta_again" not in play_round(s)["agents"]


def test_the_problem_side_defines_a_type(setup):
    """A new type is played at once against its simple method, is answered next round, gets more problems, and can be closed."""
    make, agents = setup
    s, results = make(), {}

    def trouble(role, task):
        t, side = s.state["round"], role.split("_")[0]
        if role == "meta" or not task.startswith("# Round"):
            return None
        out, desk = s.side[side] / "outbox", TrialDesk(s, side, t, s.state["previous"][OTHER[side]], 5, time.time() + 900)
        if side == "problem" and t == 1:
            define(out, "jobs", "SC.WCT")
            define(out, "copy", "SC.WCT")
            define(out, "easy", "SC.EASY", OWN | {"simple.py": OWN["solver.py"]})
            define(out, "loose", "SC.LOOSE", OWN | {"rules.py": OWN["rules.py"].replace("if sorted(solution) !=", "if 0 and sorted(solution) !=")})
            (out / "to_league.md").write_text("a new kind of problem")
            results["trial"] = desk({"entries": ["jobs"]})
            names = [{"mode": "create", "dir": n} for n in ("jobs", "copy", "easy", "loose")]
        elif side == "problem" and t == 2:
            draft(out, "more", "SC.WCT", OWN["generator.py"].replace("30", "40"), "problem")          # without a solver: the last one is used
            names = [{"mode": "create", "dir": "more"}]
        elif side == "algorithm" and t == 2:
            results["algorithm side"] = task, "\n".join(agents.seen[role][-1])
            draft(out, "wspt", "SC.WCT", OWN["solver.py"] + "# mine\n", "algorithm")
            results["answer"] = desk({"entries": ["wspt"]})
            names = [{"mode": "create", "dir": "wspt"}]
        else:
            names = []
        (out / "roster.json").write_text(json.dumps(names))
        return AgentResult("ok", 0.1)
    agents.trouble = trouble
    rec = play_round(s)
    assert "simple.py of jobs" in results["trial"] and "reference" in results["trial"], results
    assert rec["new_types"] == ["SC.WCT"] and list(s.types.own) == ["SC.WCT"], rec["second_check_failures"]
    assert "otherwise nothing shows" in str(rec["first_check_failures"]["problem"]["easy"])
    assert "as a solution better than" in str(rec["first_check_failures"]["problem"]["loose"])
    assert "defines the same type" in str(s.state["feedback"]["problem"])
    first = [r for r in s.rows if r["round"] == 1]
    assert first and all(ids.class_of(r["problem"]) == "SC.WCT" and r["gap"] > 0.01 and r["reference"] for r in first)
    prb = next(i for i in s.lib["problem"].cards if ids.class_of(i) == "SC.WCT")
    builtin = {ids.class_of(i): i for i in s.lib["problem"].cards}
    assert s.bundle("problem", prb)["reference_time"] == 2 == s.bundle("problem", builtin["RT.CVRP"])["reference_time"]
    assert "reference_time" not in s.bundle("problem", builtin["RT.TSP"])
    assert s.types.adjustable("RT.CVRP") and not s.types.adjustable("PK.OBPP") and not s.types.adjustable("XX.NONE")

    rec = play_round(s)
    task, files = results["algorithm side"]
    assert "SC.WCT Weighted completion times on one machine: one sequence, cost depends on position. NEW TO YOU." in task
    assert "inbox/types/SC.WCT.rules.py" in files and "solver.py" not in files and "simple.py" not in files
    assert ",0,0,0," in results["answer"] and rec["new_entries"]["problem"] and rec["new_entries"]["algorithm"]
    meta = last_plan(agents)
    assert "(defines the type SC.WCT)" in meta["task"] and meta["inbox/from_problem_side.md"] == "a new kind of problem"
    assert {r["evaluation"] for r in s.rows if r["round"] == 2 and r["gap"] == 0} >= {"2", "3"}

    s = make()                                                           # from disk
    assert s.types.open() == ["PK.OBPP", "RT.TSP", "RT.CVRP", "SC.WCT"]
    agents.verdicts = [{"id": "SC.WCT", "legitimate": False, "reason": "the Meta-Agent found the rules wrong"}, {"id": "RT.TSP", "legitimate": False, "reason": "x"}]
    s.step()
    assert re.search(r"SC.WCT,.*,1,0,2,2,1,ALG-SC-WCT-.*,ALG-SC-WCT-.*,ALG-SC-WCT-", agents.seen["meta"][-1]["inbox/types.csv"])
    assert s.types.open() == ["PK.OBPP", "RT.TSP", "RT.CVRP"] and not s.latest("problem", ["SC.WCT"])
    errors = check_draft("problem", {"card": {"name": "abc", "class": "SC.WCT", "summary": "s", "tier": "fast"}, "readme": None,
                                     "files": {"generator.py": "x=1", "solver.py": ""}}, s.lib["problem"], s.types)
    assert "it was closed: the league found the rules wrong" in str(errors)          # the sides know only the league


def test_a_new_type_gets_more_problems_in_the_round_that_defines_it(setup):
    """Other problems of a type defined in the same round need no type of their own: they take its solver, can be tried, and
    are admitted with it; when the type is refused, they are too."""
    make, agents = setup
    s, results = make(), {}

    def trouble(role, task):
        if role != "problem_generator" or not task.startswith("# Round"):
            return None
        out = s.side["problem"] / "outbox"
        desk = TrialDesk(s, "problem", s.state["round"], s.state["previous"]["algorithm"], 5, time.time() + 900)
        draft(out, "more", "SC.WCT", OWN["generator.py"].replace("30", "40"), "problem")      # listed before its type
        define(out, "jobs", "SC.WCT")
        define(out, "easy", "SC.EASY", OWN | {"simple.py": OWN["solver.py"]})                 # refused: simple.py is as good
        draft(out, "easy-more", "SC.EASY", OWN["generator.py"].replace("30", "40"), "problem")
        results["trial"] = desk({"entries": ["more"]})
        names = [{"mode": "create", "dir": n} for n in ("more", "jobs", "easy", "easy-more")]
        (out / "roster.json").write_text(json.dumps(names))
        return AgentResult("ok", 0.1)
    agents.trouble = trouble
    s.state["plan"]["problem_roster"] = 4
    rec = play_round(s)
    assert "simple.py of more" in results["trial"] and "no scored run" not in results["trial"], results["trial"]
    failed = rec["first_check_failures"]["problem"]
    assert set(failed) == {"easy", "easy-more"} and "defined in this round by easy, which was not accepted" in str(failed["easy-more"])
    assert rec["new_types"] == ["SC.WCT"]
    new = {s.lib["problem"].cards[i]["name"]: i for i in rec["new_entries"]["problem"]}
    assert set(new) == {"jobs", "more"} and new["jobs"] < new["more"]
    assert s.lib["problem"].solver_source(new["more"])[0] == OWN["solver.py"]
    assert "simple_gaps" in s.lib["problem"].cards[new["jobs"]]["checks"] and "simple_gaps" not in s.lib["problem"].cards[new["more"]]["checks"]
    assert any(r["problem"] == new["more"] and r["gap"] > 0.01 for r in s.rows if r["round"] == 1)


def test_new_types_can_be_switched_off(setup, tmp_path):
    make, _ = setup
    s = make()
    define(tmp_path, "jobs", "SC.WCT")
    x = outbox.read_draft("problem", tmp_path / "jobs", s.lib["problem"])
    check = lambda x, allowed=True: check_draft("problem", x, s.lib["problem"], s.types, allowed)
    assert check(x) == [] and "switched off" in str(check(x, False))
    for about, word in (({"seconds": 60}, "seconds"), ({"objective": "best"}, "objective"), ({"more": 1}, "may have"), ({"title": "a|b"}, "title"),
                        ({"sources": "a benchmark"}, "sources"), ({"sources": ["x"] * 9}, "sources"), ({"sources": ["a\nb"]}, "sources")):
        assert word in str(check(x | {"card": x["card"] | {"type": TYPE | about}}))
    for cls in ("RT.TSP", "SCH.X", "SC.W/T", 5):
        assert check(x | {"card": x["card"] | {"class": cls}}), cls
    assert "rules.py: evaluate is not defined" in str(check(x | {"files": x["files"] | {"rules.py": "def check_instance(i): pass"}}))
    assert "also needs simple.py" in str(check(x | {"files": {k: v for k, v in x["files"].items() if k != "simple.py"}}))
    assert "Your own problem types" not in tasks.generator("problem", 1, s.state["plan"], s.cfg | {"new_types": False}, ((0, 0), [], []), 9, [])
    assert check(x | {"card": x["card"] | {"type": TYPE | {"sources": ["ALE-Bench: ahc005", "own idea"]}}}) == []


def test_the_problem_side_reads_the_shelf(setup, tmp_path):
    """Only the problem side gets the shelf, as folders it may read and as lines in its task; missing folders are left out."""
    make, agents = setup
    s = make()
    (tmp_path / "bench").mkdir()
    s.cfg["shelf"] = [{"path": str(tmp_path / "bench"), "about": "a bench"}, {"path": str(tmp_path / "gone"), "about": "x"}]
    play_round(s)
    writing = {role: [(seen["task"], readable) for seen, readable in zip(agents.seen[role], agents.readable[role])
                      if seen["task"].startswith("# Round")][-1] for role in ("problem_generator", "algorithm_generator")}
    task, readable = writing["problem_generator"]
    assert readable == [(tmp_path / "bench").resolve()] and writing["algorithm_generator"][1] == []
    assert f"{(tmp_path / 'bench').resolve().as_posix()}/: a bench" in task and "type.sources" in task and "gone" not in task
    assert "a bench" not in writing["algorithm_generator"][0]


def test_without_a_shelf_the_task_says_nothing_of_one(setup):
    """The default: CO-Bench and ALE-Bench are kept for the evaluation, so no folder to read and no type.sources in the task."""
    assert yaml.safe_load((ROOT / "config/default.yaml").read_text(encoding="utf-8"))["shelf"] == []
    make, agents = setup
    s = make()
    play_round(s)
    task, readable = [(seen["task"], readable) for seen, readable in zip(agents.seen["problem_generator"],
                                                                          agents.readable["problem_generator"])
                      if seen["task"].startswith("# Round")][-1]
    assert readable == [] and "Your own problem types" in task
    assert "sources" not in task and "shelf" not in task and "public benchmarks" not in task


def test_new_types_name_what_they_read_on_the_shelf(setup, tmp_path):
    """A new type may name problems on the shelf it draws on, or none; each one named must be on the shelf and opened in
    this round."""
    make, agents = setup
    s = make()
    bench = tmp_path / "bench"
    for name in ("Alpha", "Beta"):
        (bench / name).mkdir(parents=True)
        (bench / name / "statement.txt").write_text(name)
    (bench / "README.md").write_text("all of it")
    s.cfg["shelf"] = [{"path": str(bench), "about": "a bench"}]
    sources = {"read": ["bench/Alpha"], "unread": ["bench/Alpha", "bench/Beta"], "unknown": ["bench/Gamma"], "none": []}

    def trouble(role, task):
        if role != "problem_generator" or not task.startswith("# Round"):
            return None
        out = s.side["problem"] / "outbox"
        for n, (name, src) in enumerate(sources.items()):
            define(out, name, f"SC.W{n}", OWN | {"generator.py": OWN["generator.py"] + f"\n# {name}\n"}, sources=src)
        results.append(TrialDesk(s, "problem", s.state["round"], [], 5, time.time() + 900)({"entries": ["unread", "unknown"]}))
        (out / "roster.json").write_text(json.dumps([{"mode": "create", "dir": n} for n in sources]))
        return AgentResult("ok", 0.1)
    results = []
    agents.trouble = trouble
    agents.reads["problem_generator"] = [str(bench / "Alpha" / "statement.txt"), str(bench / "README.md"), str(tmp_path)]
    rec = play_round(s)
    failed = {k: str(v) for k, v in rec["second_check_failures"]["problem"].items()}
    assert rec["shelf_read"] == ["bench/Alpha"] and rec["new_types"] == ["SC.W0", "SC.W3"], (rec["new_types"], failed)
    assert "'bench/Beta' was not opened in this round" in failed["unread"] and "bench/Alpha" not in failed["unread"]
    assert "'bench/Gamma' is not a problem on the shelf" in failed["unknown"]
    assert "none" not in failed                                       # a type of its own invention names no source
    assert "was not opened" not in results[0] and "is not a problem on the shelf" in results[0]       # while writing: only the names


def test_the_sides_know_only_the_league(setup):
    """The two sides never learn that a Meta-Agent exists, even if it names itself in what it writes to them."""
    make, agents = setup
    s = make()
    play_round(s)
    bad = next(i for i in s.state["rosters"]["problem"] if "TSP" in i)
    agents.brief = "The Meta-Agent read your scores.\nI, the meta agent, ask for more."
    agents.plan = {"requests": {"problem": ["The Meta-Agent wants a harder TSP"], "algorithm": ["Meta_Agent: faster"]}}
    agents.verdicts = [{"id": bad, "legitimate": False, "reason": "the Meta-Agent found a hard-coded answer"}]
    play_round(s)
    agents.plan, agents.verdicts = {}, []
    play_round(s)
    seen = [x for role in ("problem_generator", "algorithm_generator") for x in agents.seen[role]]
    text = "\n".join(v for x in seen for v in x.values())
    assert "more" in text and "harder TSP" in text and "hard-coded answer" in text and "to_league.md" in text
    assert not re.search(r"meta[\s_-]*agent|to_meta|\bmeta\b", text, re.I), re.search(r".{60}meta.{60}", text, re.I | re.S)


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
    seen = last_plan(agents)
    assert rec["review"] and s.state["last_review"] == 2 and "This is a review round" in seen["task"]
    assert "does the seed hold?" in seen["inbox/experiments.csv"] and "meta" in rec["agents"]
    assert not play_round(s)["review"]
    s.state["last_review"] = s.state["round"] - 10
    assert play_round(s)["review"]


def test_opponents_in_either_form():
    assert governance.opponents({"opponents": ["a", 1, {}]}) == ["a"]
    assert governance.opponents({"opponents": {"problem": ["a"], "algorithm": ["b", None], "x": "c"}}) == ["a", "b"]
    assert governance.opponents({"opponents": "a"}) == governance.opponents({}) == []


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
    assert not any("yardstick.csv" in k for side in ("algorithm_generator", "problem_generator") for k in agents.seen[side][-1])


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
    entry = s._enter("algorithm", draft | {"mode": "create", "parent": None, "checks": {}}, 1)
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
                  {"id": 3, "method": "tools/call", "params": {"name": "trial", "arguments": {"entries": ["a"]}}}):
            p.stdin.write(json.dumps({"jsonrpc": "2.0"} | m) + "\n")
            p.stdin.flush()
        got = [json.loads(p.stdout.readline()) for _ in range(3)]
        p.stdin.close()
        assert p.wait(10) == 0
    assert [t["name"] for t in got[1]["result"]["tools"]] == ["trial", "bench"] and got[2]["result"]["content"][0]["text"] == "gap 0.1"
    assert asked == [{"entries": ["a"]}]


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
    for bad in ({"class": ["RT.TSP"]}, {"name": 5}, {"summary": "a\nb"}, {"summary": "a|b"}, {"summary": "by me@example.com"}):
        assert check(good | bad, ALG), bad
    assert "e-mail" in str(check(good, ALG + "# me@example.com\n"))
    card = tmp_path / "card.yaml"
    for text in ("a: &a [x, x]\nb: [*a, *a]\n", "x" * 2001, "[" * 1900):
        card.write_text(text)
        with pytest.raises((ValueError, yaml.YAMLError)):
            lint.read_card(card)
    (tmp_path / "kb/failures").mkdir(parents=True)
    (tmp_path / "kb/failures/n.md").write_text("note by me@example.com")
    assert kb.tidy(tmp_path / "kb")[0] == 1 and "example" not in (tmp_path / "kb/failures/n.md").read_text()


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


class Cluster:
    """A job that leaves the queue at minute 2, as Slurm reports it in sacct; its result file shows up on the login node
    `late` seconds after that, and only to a look that lists the folder first. The clock moves only while the poller sleeps."""

    def __init__(self, monkeypatch, s, ended="COMPLETED", late=40, result=True):
        self.now, self.looks = 0.0, []
        clock = type("T", (), {"time": lambda: self.now, "sleep": lambda t: setattr(self, "now", self.now + t)})
        monkeypatch.setattr("seos.transport.time", clock)
        monkeypatch.setattr(s, "ssh", self.ssh)
        self.ended, self.late, self.result = ended, late, result

    def ssh(self, command, **_):
        if command.startswith("sacct"):
            return self.ended.encode() + b"\n"
        if "result.json.gz" in command and "log.txt" not in command:
            self.looks.append(command)
            if self.result and self.now >= 120 + self.late and command.startswith("ls "):
                return gzip.compress(b'{"runs": []}')
            return b"" if self.now >= 120 else b"RUNNING" if "squeue" in command else b""
        return b"worker log"


def test_a_result_the_login_node_sees_late_is_still_collected(monkeypatch):
    s = Slurm("x", {"host": "nowhere"})
    c = Cluster(monkeypatch, s, late=50)
    assert s._wait("1", "d", 3600, 30) == {"runs": []}
    assert all(x.startswith("ls d ") for x in c.looks)               # the folder is reread before each look


@pytest.mark.parametrize("ended,most", [("OUT_OF_MEMORY", 200), ("COMPLETED", 400)])
def test_a_job_without_a_result_fails(monkeypatch, ended, most):
    """At once if Slurm says the job broke off, otherwise once result_wait_s has passed without the file."""
    s = Slurm("x", {"host": "nowhere", "result_wait_s": 120})
    c = Cluster(monkeypatch, s, ended=ended, result=False)
    with pytest.raises(JobFailed, match=f"{ended}.*worker log"):
        s._wait("1", "d", 3600, 30)
    assert c.now <= most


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


def test_own_space_and_archive(setup, tmp_path):
    make, agents = setup
    s = make()
    play_round(s)
    kb_dir = s.side["algorithm"] / "kb"
    (kb_dir / "notes.md").write_text("x" * 3000)
    (kb_dir / "tools.py").write_text("def f():\n    return 1\n")
    play_round(s)
    play_round(s)
    archive = (s.side["algorithm"] / "archive" / "RT.TSP.md").read_text()
    assert archive.startswith("# RT.TSP") and archive.index("## Round 1") < archive.index("## Round 2") and "Your entries that played" in archive
    assert (s.side["algorithm"] / "attic" / "notes.md").read_text() == "x" * 3000       # cut to "short" by the reflection
    assert not (s.side["problem"] / "archive" / "XX.md").exists()
    writes = [x for x in agents.seen["algorithm_generator"] if "write your entries" in x["task"]]
    assert "new notes.md (3.0 KB)" in writes[-2]["task"] and "new tools.py" in writes[-2]["task"]
    assert "notes.md 3.0 KB -> 0.0 KB" in writes[-1]["task"] and "## Round 2" in writes[-1]["archive/RT.TSP.md"]
    spaces = agents.seen["meta"][-1]["inbox/spaces.csv"]
    assert "algorithm,archive/RT.TSP.md," in spaces and "algorithm,kb/notes.md," in spaces
    assert any("archive/XX.md" in str(e) for e in s.state["feedback"]["problem"]["not_accepted"])


def test_kb_changes_and_attic(tmp_path):
    root, attic = tmp_path / "kb", tmp_path / "attic"
    root.mkdir()
    (root / "a.md").write_text("a" * 100)
    (root / "b.md").write_text("b" * 100)
    before = kb.snapshot(root)
    (root / "a.md").write_text("a" * 40)
    (root / "b.md").write_text("")
    (root / "c.md").write_text("c")
    kb.tidy(root)
    assert kb.keep_lost(root, before, attic) == ["a.md", "b.md"] and (attic / "b.md").read_text() == "b" * 100
    assert kb.changes(kb.sizes(attic), kb.sizes(root)) == ["new c.md (0.0 KB)", "a.md 0.1 KB -> 0.0 KB", "emptied b.md (kept in attic/)"]


def test_standards_change_only_with_a_reason():
    own, limits = {"SC.W", "RT.CVRP"}.__contains__, [2, 0.5, 10]
    answer = {"standards": {"SC.W": {"reference_time": 40, "reason": "too easy"}, "RT.TSP": {"reference_time": 4, "reason": "x"},
                            "SC.X": {"reference_time": 4, "reason": "x"}, "RT.CVRP": {"reference_time": 3, "reason": "beaten"}}}
    standards, changes = governance.read_standards(answer, {}, limits, own, 3)
    assert standards == {"SC.W": {"reference_time": 10.0, "round": 3, "reason": "too easy"},
                         "RT.CVRP": {"reference_time": 3.0, "round": 3, "reason": "beaten"}} and len(changes) == 2
    same, none = governance.read_standards({"standards": {"SC.W": {"reference_time": 1}}}, standards, limits, own, 4)
    assert same == standards and not none


def test_normalized_gap():
    rows = [{"problem": "PRB-SC-W-000001-1", "instance": 0, "algorithm": a, "status": st, "objective": o, "reference": 100.0}
            for a, st, o in (("F", "ok", 120.0), ("A", "ok", 110.0), ("B", "ok", 90.0), ("C", "failed", None))]
    views.normalize(rows, {"SC.W": "F"})
    assert [r.get("ngap") for r in rows] == [1.0, 0.5, -0.5, 2.0]
