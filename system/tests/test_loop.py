"""Whole rounds with scripted agents, trusted code and the local backend."""
import csv
import gzip
import io
import json
import re
import shutil
import subprocess
import tarfile
import time

import pytest
import yaml

from own_type import OWN, TYPE
from scripted import ALG, README, Scripted, define, draft, open_system
from seos import dashboard, ids, kb, lint, loop, outbox, tasks, views
from seos.agents import AgentResult, lab_tool, paths_read, price, read_transcript, this_call
from seos.files import read_jsonl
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
    assert len(s.rows) == 6 and all(r["status"] == "ok" and r["evaluation"] == "seed" for r in s.rows), s.rows
    assert all(r["pool_key"].startswith("score/") for r in s.rows) and all(s.book.get(p) for p in s.lib["problem"].cards)
    rec = play_round(s)
    assert rec["plan"]["focus"] == ["RT.TSP", "PK.OBPP"] and rec["plan_errors"] == []
    assert rec["first_check_failures"]["problem"] == {}                  # windows is not of this round's types: never checked
    assert "tour must be" in str(rec["first_check_failures"]["algorithm"]["broken"])
    assert len(rec["rosters"]["problem"]) == 2 and len(rec["rosters"]["algorithm"]) == 1     # the repaired entry is in
    rows = [r for r in s.rows if r["round"] == 1]
    assert {ids.class_of(r["problem"]) for r in rows} == {"RT.TSP", "PK.OBPP"} and {r["evaluation"] for r in rows} >= {"new", "opponent"}
    for p in {r["problem"] for r in rows}:                               # the same instances for every pair of a problem
        assert len({r["pool_key"] for r in rows if r["problem"] == p}) == 2

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # symmetric visibility, with code
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/opponents/RT.TSP/{opp}.*\.py$", k) for k in seen)
        assert {"inbox/feedback/RT.TSP.csv", "inbox/matrices/RT.TSP.csv", "inbox/types.csv"} <= set(seen)
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {r["seed"] for r in s.rows}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent
    held = [r for r in s.holdout if r["round"] == 1]                     # the new algorithm and the strongest, on held-out instances
    assert held and all(r["pool_key"] == "holdout/0" and r["evaluation"] == "holdout" for r in held)
    assert {r["algorithm"] for r in held} >= set(rec["rosters"]["algorithm"]) and not any(r["pool_key"].startswith("holdout") for r in s.rows)
    assert "holdout/" not in "\n".join(v for calls in agents.seen.values() if calls for files in calls for k, v in files.items()
                                         if not k.startswith("inbox/dashboard"))       # never fed back to the sides
    types = {r["type"]: r for r in csv.DictReader(io.StringIO(dashboard.load(s.store.path)[0]["types"]))}
    assert types["RT.TSP"]["measured_on"] == "holdout" and types["RT.CVRP"]["measured_on"] == "holdout"
    assert all(c["status"] == "active" for c in s.lib["problem"].cards.values())

    s = make()                                                           # from disk; then void one entry
    bad = next(i for i in s.state["rosters"]["problem"] if "TSP" in i)
    verdict = {"id": bad, "legitimate": False, "reason": "test"}
    agents.verdicts = [verdict, {**verdict, "legitimate": True}, {**verdict, "id": "PRB-RT-TSP-000099-X"}, "junk", {"id": 3}]
    rec = play_round(s)
    assert rec["verdicts"] == [verdict]
    new = {i for side in s.lib for i, c in s.lib[side].cards.items() if c["round"] == 1}
    asked = last_plan(agents)["task"].split("## Judge")[1].split("Give a verdict")[0]
    assert all(i in asked for i in new) and new - {*s.state["judged"]} == new - {bad}
    assert s.lib["problem"].cards[bad]["status"] == "rejected"
    assert not any(bad in k for k in agents.seen["algorithm_generator"][-1] if k.startswith("inbox/opponents"))
    assert all(r["problem"] != bad for r in s.rows if r["round"] == 2)
    assert make().state["round"] == 3


def test_feedback_reaches_the_right_agent(setup):
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    seen = {side: agents.seen[f"{side}_generator"][-2]["inbox/feedback.yaml"] for side in s.side}
    assert "accepted after repair" in seen["algorithm"] and "no entry for PK.OBPP" in seen["algorithm"]
    assert "windows: RT.CVRP is not one of this round" in seen["problem"] and "bad or repeated folder name" in seen["problem"]
    feedback = agents.seen["algorithm_generator"][-2]["inbox/feedback/RT.TSP.csv"].splitlines()
    assert feedback[0].startswith("round,entry,opponent,instance,status,regret") and all(",score/" in x for x in feedback[1:])
    assert "inbox/feedback/checks.csv" in agents.seen["problem_generator"][-2]
    assert "inbox/feedback/checks.csv" not in agents.seen["algorithm_generator"][-2]
    play_round(s)
    rows = [r for r in s.rows if r["round"] == 3]
    assert {"sample", "newest", "opponent"} & {r["evaluation"] for r in rows}
    assert {ids.class_of(r["problem"]) for r in rows} <= {"RT.TSP", "PK.OBPP"}


def test_each_side_keeps_its_own_library(setup):
    """Retired entries stay playable; a corrected README replaces the old one; nothing else is touched."""
    make, agents = setup
    s = make()
    play_round(s)
    lib, out = s.lib["algorithm"], s.side["algorithm"] / "outbox"
    old, bad, good = (next(i for i, c in lib.cards.items() if c["mode"] == "seed" and x in i) for x in ("TSP", "OBPP", "CVRP"))
    lib.update(bad, "test", status="rejected")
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
    assert [lib.cards[i]["status"] for i in (old, bad, good)] == ["retired", "rejected", "retired"]
    assert lib.cards[good]["summary"] == "a better line" and s.lib["problem"].cards[prb]["status"] == "active"
    assert "corrected" in (lib.dir(bad) / "README.md").read_text() and "corrected" not in (lib.dir(old) / "README.md").read_text()
    ignored = [e["errors"][0] for e in s.state["feedback"]["algorithm"]["not_accepted"] if e["outcome"] == "ignored"]
    assert len(ignored) == 7 and "no entry for PK.OBPP, one of this round's types" in ignored
    assert lib.playable(old) and old in s._seeds("algorithm", "RT.TSP") and not {bad, good} & set(s.state["judged"])
    s.step()
    s.step()
    assert len(s.store.read("rounds")[-1]["library_changes"]["algorithm"]) == 5
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "README is right now"} for i in (bad, good)]
    s.step()
    assert {bad, good} <= set(s.state["judged"]) and lib.cards[bad]["status"] == "active"
    assert bad in last_plan(agents)["task"].split("## Judge")[1]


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
    ran = agents.trials["ran"]
    assert "broken,PRB-RT-TSP" in ran and ",trial/1,failed,1," in ran and "# good: mean regret" in ran and "Trials left: 11" in ran
    assert all("not counted" in agents.trials[k] for k in ("outside", "foreign", "junk"))
    assert rec["trials"] == {"problem": 0, "algorithm": 1} and not any(r["evaluation"] == "trial" for r in s.rows)

    ledger = read_jsonl(s.store.ledger)
    jobs = [r for r in ledger if r["kind"] != "agent"]
    assert {r["kind"] for r in jobs} == {"check", "trial", "match", "reference"}       # reference jobs too have their core hours
    assert all(0 < r["busy_core_hours"] <= r["core_hours"] * 1.5 for r in jobs)
    files = archived(s, 1)
    calls = {k.split("/")[0] for k in files if "/" in k}
    assert {c[3:] for c in calls} == {"meta", "problem_generator", "algorithm_generator", "algorithm_generator_repair",
                                      "problem_reflect", "algorithm_reflect"}
    assert all(f"{c}/task.md" in files and json.loads(files[f"{c}/result.json"])["status"] == "ok" for c in calls)
    assert {"r00001c1.json", "r00001c2.json", "r00001ta1.json", "r00001m.json"} <= set(files)
    assert "# v2" in files["r00001ta1.json"]                             # the tested draft and its result are kept
    assert [p.name for p in s.store.archive.iterdir() if p.is_dir()] == []
    old = s.store._git("show", "round-00001:meta/outbox/plan.json")
    assert json.loads(old)["reasons"] == "test"                          # what agents wrote stays in the history


def test_versions_and_forks(setup, tmp_path):
    """Each round leaves a tag; a new run can start from any of them, with the references known then."""
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    assert {"round-00001", "round-00002"} <= set(s.store._git("tag").split()) and "hour-" not in s.store._git("tag")
    store = Store(tmp_path / "forked")
    store.fork(s.store, "round-00001")
    old = open_system(tmp_path / "forked", agents)
    assert old.state["round"] == 2 and len(old.lib["algorithm"].cards) == 4 and old.book.problems()     # as round 1 left it
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 3 == s.state["round"]


def test_meta_agent_steers_the_round(setup):
    """Its focus, opponents and requests take effect, and the sides' answers come back to it."""
    make, agents = setup
    s = make()
    play_round(s)
    old = {side: next(i for i, c in s.lib[side].cards.items() if c["mode"] == "seed" and "TSP" in i) for side in s.lib}
    agents.focus = ["RT.TSP", "RT.CVRP"]
    agents.plan = {"opponents": {"RT.TSP": {"problem": [old["problem"]], "algorithm": [old["algorithm"]]},
                                 "RT.CVRP": {"problem": [i for i in s.lib["problem"].cards if "CVRP" in i],
                                             "algorithm": [i for i in s.lib["algorithm"].cards if "CVRP" in i]}},
                   "requests": {"algorithm": ["beat the first algorithm", " ", 7], "problem": []}}

    def trouble(role, task):
        if role == "algorithm_generator" and task.startswith("# Round"):
            assert "1. beat the first algorithm" in task and "RT.CVRP" in task
            (s.side["algorithm"] / "outbox/replies.json").write_text(json.dumps([{"request": 1, "done": True, "note": "yes"}, 3]))
    agents.trouble = trouble
    rec = play_round(s)
    assert rec["plan"]["focus"] == ["RT.TSP", "RT.CVRP"] and rec["plan"]["requests"]["algorithm"] == ["beat the first algorithm"]
    assert rec["plan_errors"] == [], rec["plan_errors"]                  # blank and non-text requests are dropped, not sent back
    rows = [r for r in s.rows if r["round"] == 2]
    assert {ids.class_of(r["problem"]) for r in rows} <= {"RT.TSP", "RT.CVRP"}
    assert any(r["problem"] == old["problem"] and r["evaluation"] == "opponent" for r in rows)
    assert any(k.startswith(f"inbox/opponents/RT.TSP/{old['problem']}") for k in agents.seen["algorithm_generator"][-2])
    agents.trouble, agents.plan, agents.focus = lambda role, task: None, {}, ["RT.TSP", "PK.OBPP"]
    s.step()
    seen = agents.seen["meta"][-1]
    assert old["problem"] in seen["inbox/last_plan.json"] and "note: 'yes'" in seen["inbox/replies.yaml"]
    assert {"inbox/dashboard/types.csv", "inbox/dashboard/states.csv", "inbox/dashboard/reminders.md",
            "inbox/health/algorithm.md"} <= set(seen)


def test_a_type_changes_state_only_with_evidence(setup):
    make, agents = setup
    s = make()
    play_round(s)
    agents.plan = {"states": [{"type": "RT.CVRP", "to": "closed", "evidence": "beaten for good"}, {"type": "PK.OBPP", "to": "plateau"}]}
    rec = play_round(s)
    assert s.state["type_states"]["RT.CVRP"] == "closed" and s.state["type_states"]["PK.OBPP"] == "open"
    assert any("needs evidence" in e for e in rec["plan_errors"]) and "RT.CVRP" not in s.open_types()
    play_round(s)
    assert re.search(r"(?m)^RT\.CVRP,closed", agents.seen["meta"][-1]["inbox/dashboard/states.csv"]), agents.seen["meta"][-1]["inbox/dashboard/states.csv"]


def test_kb_skeleton_health_and_scratch(setup):
    """Each side keeps its kb/ in the skeleton; code reports what is outside it, too long or unused, and moves untouched
    scratch to the attic."""
    make, agents = setup
    s = make()
    play_round(s)
    kb_dir = s.side["algorithm"] / "kb"
    (kb_dir / "scratch").mkdir(parents=True, exist_ok=True)
    (kb_dir / "scratch" / "try.py").write_text("x = 1\n")
    (kb_dir / "methods").mkdir(exist_ok=True)
    (kb_dir / "methods" / "long.md").write_text("line\n" * 200)
    play_round(s)
    health = (s.side["algorithm"] / "inbox" / "health.md").read_text()
    assert "notes.md" in health and "methods/long.md" in health and "README.md" in health
    for _ in range(s.cfg["kb"]["scratch_rounds"] + 1):
        play_round(s)
    assert (s.side["algorithm"] / "attic" / "scratch" / "try.py").exists() and not (kb_dir / "scratch" / "try.py").exists()
    assert "health/algorithm.md" in str(agents.seen["meta"][-1].keys())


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
    """A new type, when the league asks for one, is played at once against its simple method, is answered next round, and can
    be closed. A second definition in the same round is refused."""
    make, agents = setup
    s, results = make(), {}

    def trouble(role, task):
        t, side = s.state["round"], role.split("_")[0]
        if role == "meta" or not task.startswith("# Round"):
            return None
        out, desk = s.side[side] / "outbox", TrialDesk(s, side, t, [], 5, time.time() + 900)
        if side == "problem" and t == 1:
            define(out, "jobs", "SC.WCT")
            define(out, "copy", "SC.WCU")
            (out / "to_league.md").write_text("a new kind of problem")
            results["trial"] = desk({"entries": ["jobs"]})
            names = [{"mode": "create", "dir": n} for n in ("jobs", "copy")]
        elif side == "algorithm" and t == 2:
            results["algorithm side"] = task, "\n".join(agents.seen[role][-1])
            draft(out, "wspt", "SC.WCT", OWN["solver.py"] + "# mine\n", "algorithm")
            results["answer"] = desk({"entries": ["wspt"]})
            names = [{"mode": "create", "dir": "wspt"}]
        else:
            names = []
        (out / "roster.json").write_text(json.dumps(names))
        return AgentResult("ok", 0.1)
    agents.trouble, agents.plan = trouble, {"new_type": {"open": True, "reason": "x"}}
    rec = play_round(s)
    assert "simple.py of jobs" in results["trial"], results
    assert "entry,opponent,instance,status,regret," in results["trial"] and "# jobs: headroom check: the strongest opponent here, simple.py of jobs" in results["trial"]
    assert "# jobs: interval check: your solver with 2 times the algorithms' time gains" in results["trial"], results["trial"]
    assert rec["new_types"] == ["SC.WCT"] and list(s.types.own) == ["SC.WCT"], rec
    assert "another entry defines one" in str(s.state["feedback"]["problem"])
    prb = next(i for i in s.lib["problem"].cards if ids.class_of(i) == "SC.WCT")
    first = [r for r in s.rows if r["round"] == 1 and r["problem"] == prb]
    assert first and all(r["status"] == "ok" for r in first) and s.book.get(prb)
    assert s.state["type_states"]["SC.WCT"] == "open"
    builtin = {ids.class_of(i): i for i in s.lib["problem"].cards}
    assert s.bundle("problem", prb)["reference_time"] == 2 == s.bundle("problem", builtin["RT.CVRP"])["reference_time"]
    assert "reference_time" not in s.bundle("problem", builtin["RT.TSP"])

    agents.plan, agents.focus = {"new_type": {"open": False, "reason": "x"}}, ["SC.WCT", "RT.TSP"]
    rec = play_round(s)
    task, files = results["algorithm side"]
    assert "SC.WCT Weighted completion times on one machine: one sequence, cost depends on position. NEW TO YOU." in task
    assert "rules.py" in files and "solver.py" not in files and "simple.py" not in files
    assert "regret" in results["answer"] and rec["new_entries"]["algorithm"]
    meta = last_plan(agents)
    assert meta["inbox/from_problem_side.md"] == "a new kind of problem"

    s = make()                                                           # from disk
    assert "SC.WCT" in s.open_types()
    agents.verdicts = [{"id": "SC.WCT", "legitimate": False, "reason": "the Meta-Agent found the rules wrong"},
                       {"id": "RT.TSP", "legitimate": False, "reason": "x"}]
    agents.focus = ["RT.TSP", "PK.OBPP"]
    s.step()
    assert "SC.WCT" not in s.open_types() and not s.latest("problem", ["SC.WCT"])
    errors = check_draft("problem", {"card": {"name": "abc", "class": "SC.WCT", "summary": "s", "tier": "fast"}, "readme": None,
                                     "files": {"generator.py": "x=1", "solver.py": ""}}, s.lib["problem"], s.types)
    assert "it was closed: the league found the rules wrong" in str(errors)          # the sides know only the league


def test_a_type_too_easy_or_too_loose_is_refused(setup):
    """A type whose simple method is as good as its solver shows nothing; rules that let a wrong solution through are found."""
    make, agents = setup
    s = make()
    drafts = {1: ("easy", "SC.EASY", OWN | {"simple.py": OWN["solver.py"]}),
              2: ("loose", "SC.LOOSE", OWN | {"rules.py": OWN["rules.py"].replace("if sorted(solution) !=", "if 0 and sorted(solution) !=")})}

    def trouble(role, task):
        if role != "problem_generator" or not task.startswith("# Round"):
            return None
        out = s.side["problem"] / "outbox"
        name, cls, files = drafts[s.state["round"]]
        define(out, name, cls, files)
        (out / "roster.json").write_text(json.dumps([{"mode": "create", "dir": name}]))
        return AgentResult("ok", 0.1)
    agents.trouble, agents.plan = trouble, {"new_type": {"open": True, "reason": "x"}}
    rec = play_round(s)
    assert "otherwise nothing shows" in str(rec["first_check_failures"]["problem"]["easy"])
    rec = play_round(s)
    assert "as a solution better than" in str(rec["first_check_failures"]["problem"]["loose"])
    assert not s.types.own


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
    assert "## Defining a new type" not in tasks.generator("problem", 1, s.state["plan"], s.cfg | {"new_types": False}, ((0, 0), [], []), 9, [])
    assert "## Defining a new type" in tasks.generator("problem", 1, s.state["plan"], s.cfg, ((0, 0), [], []), 9, [])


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
    lib.set_evidence({i: {"runs": 1, "mean_regret": 1 - k / 100} for k, i in enumerate(reversed(made))})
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


def test_a_shorter_time_is_one_means_never_the_only_one(setup):
    """The problem side may give a problem less time than its type's own, but at most 30% of a type's problems; a type's own
    time is that of its seed, or the standard one in a type of its own."""
    make, _ = setup
    s = make()
    lib = s.lib["problem"]
    assert lint.type_tier(lib, "RT.TSP") == "standard" and lint.type_tier(lib, "PK.OBPP") == "fast" and lint.type_tier(lib, "SC.WCT") == "standard"
    assert lint.short_time(lib, "RT.TSP", "standard") == lint.short_time(lib, "PK.OBPP", "fast") == []
    assert "0 of the 1 problems of RT.TSP" in lint.short_time(lib, "RT.TSP", "fast")[0]   # 1 of 2 would be 50%
    seed = next(c for c in lib.cards.values() if c["class"] == "RT.TSP")
    for n in (1, 2):                                                     # two more problems at the type's own time
        lib.cards[f"PRB-RT-TSP-00009{n}-X"] = seed | {"id": f"PRB-RT-TSP-00009{n}-X", "mode": "create"}
    assert lint.short_time(lib, "RT.TSP", "fast") == []                  # 1 of 4 is 25%
    lib.cards["PRB-RT-TSP-000091-X"]["tier"] = "fast"
    errors = lint.short_time(lib, "RT.TSP", "fast")
    assert "1 of the 3 problems of RT.TSP already run with less time" in errors[0] and "at most 30%" in errors[0]
    assert "never the only one" in errors[0]
    task = tasks.generator("problem", 1, s.state["plan"], s.cfg, ((0, 0), [], []), 9, [])
    assert "tier (fast | standard | extended" in task and "At most 30% of a type's problems" in task
