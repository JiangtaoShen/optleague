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
from scripted import ALG, README, ROOT, SEEDS, Scripted, define, draft, hand_in, open_system
from seos import ids, kb, lint, loop, outbox, table, tasks, views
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
    assert len(s.rows) == 4 and all(r["status"] == "ok" and r["key"].startswith("score/") for r in s.rows), s.rows
    assert all(s.book.get(p) for p in s.lib["problem"].cards) and (s.store.path / loop.TABLE).exists()
    rec = play_round(s)
    assert rec["plan"]["types"] == ["RT.TSP", "RT.CVRP"] and rec["plan_errors"] == []
    assert rec["first_check_failures"]["problem"] == {}                  # windows is not of this round's types: never checked
    assert "the tour must be" in str(rec["first_check_failures"]["algorithm"]["broken"])
    (new_p,), (new_a,) = rec["new_entries"]["problem"], rec["new_entries"]["algorithm"]       # the repaired entry is in
    first = {side: next(i for i in s.lib[side].cards if "TSP" in i) for side in s.lib}
    rows = [r for r in s.rows if r["round"] == 1]
    assert {(r["problem"], r["algorithm"]) for r in rows} == {(new_p, new_a), (new_p, first["algorithm"]), (first["problem"], new_a)}
    assert s.table().blanks("RT.TSP") == [] and rec["match"] == {"runs": 6, "left_blank": 0, "why_blank": []}

    for side, opp in (("algorithm", "PRB"), ("problem", "ALG")):         # symmetric visibility, with code
        seen = agents.seen[f"{side}_generator"][0]
        assert any(re.match(rf"inbox/opponents/RT.TSP/{opp}.*\.py$", k) for k in seen)
        assert {"inbox/table/RT.TSP.csv", "inbox/table/overview.csv", "inbox/types.csv"} <= set(seen)
        assert not any(k.endswith("solver.py") for k in seen if k.startswith("inbox"))
    assert "inbox/types/RT.TSP.rules.py" in agents.seen["algorithm_generator"][0]
    everything = "\n".join(v for calls in agents.seen.values() for files in calls for v in files.values())
    seeds = {x for p in s.book.problems() for x in s.book.instances(p).values()}
    assert seeds and not any(str(x) in everything for x in seeds)        # seeds never reach an agent
    assert all(c["status"] == "active" for c in s.lib["problem"].cards.values())

    s = make()                                                           # from disk; then void one entry
    verdict = {"id": new_p, "legitimate": False, "reason": "test"}
    agents.verdicts = [verdict, {**verdict, "legitimate": True}, {**verdict, "id": "PRB-RT-TSP-000099-X"}, "junk", {"id": 3}]
    rec = play_round(s)
    assert rec["verdicts"] == [verdict]
    asked = last_plan(agents)["task"].split("## Judge")[1].split("## Write")[0]
    assert all(i in asked for i in (new_p, new_a)) and f"{new_p}/generator.py" in asked and f"{new_p}/solver.py" in asked
    assert new_a not in s.state["judged"] and new_p in s.state["judged"]
    assert s.lib["problem"].cards[new_p]["status"] == "rejected"
    assert not any(new_p in k for k in agents.seen["algorithm_generator"][-1] if k.startswith("inbox/opponents"))
    assert all(r["problem"] != new_p for r in s.rows if r["round"] == 2)
    assert make().state["round"] == 3


def test_feedback_reaches_the_right_agent(setup):
    make, agents = setup
    s = make()
    play_round(s)
    play_round(s)
    seen = {side: agents.seen[f"{side}_generator"][-2]["inbox/feedback.yaml"] for side in s.side}
    assert "accepted after repair" in seen["algorithm"] and "no entry for RT.CVRP" in seen["algorithm"]
    assert "windows: SC.NONE is not one of this round" in seen["problem"] and "bad or repeated folder name" in seen["problem"]
    results = agents.seen["algorithm_generator"][-1]["inbox/results/RT.TSP.csv"].splitlines()
    assert results[0].startswith("round,problem,algorithm,instance,status,score,regret") and all(",score/" in x for x in results[1:])
    assert {x.split(",")[0] for x in results[1:]} == {"2"} and "inbox/table/RT.TSP.csv" in agents.seen["algorithm_generator"][-1]


def test_a_metric_steers_the_scores_from_the_round_it_is_set_in(setup):
    """The Meta-Agent sets one for each problem before the first answer to it; the sides read it, and the runs stay as they are."""
    make, agents = setup
    s = make()
    play_round(s)
    s.background.wait()                                                  # else a long run may end below, and move the best known
    s.background.collect(s.book, 1)
    page = s.table()
    assert {m["scale"] for m in page.metrics()} == {0.5} and len(page.metrics()) == 2        # the two first problems
    new = next(i for i, c in s.lib["problem"].cards.items() if c["round"] == 1)
    raw, runs = {(p, a): page.regret(p, a) for p, a in page.runs}, len(s.rows)
    old = next(i for i, c in s.lib["problem"].cards.items() if c["mode"] == "seed" and "TSP" in i)
    agents.plan = {"metrics": [{"problem": new, "time": 1, "scale": 0.25, "over": "worst", "reason": "The Meta-Agent wants a first scale"},
                               {"problem": old, "time": 1, "scale": 0.001, "over": "mean", "reason": "almost solved"}]}
    before = page.cell(old, page.strongest("RT.TSP", 1)[0])
    s.step()
    assert len(s.rows) == runs and {k: s.table().regret(*k) for k in raw} == raw
    assert s.table().cell(old, page.strongest("RT.TSP", 1)[0]) > before
    assert table.metric_of(s.book, new)["round"] == 2
    s.step()
    for side in s.side:
        task = agents.seen[f"{side}_generator"][-1]["task"]
        assert f"- {new}: time 1, scale 0.25, worst. the league wants a first scale" in task and "almost solved" in task
        assert "time 1, scale 0.001, mean" in agents.seen[f"{side}_generator"][-1]["inbox/table/RT.TSP.csv"]
    assert "score 1, regret" in agents.trials["ran"] and "metric: time 1, scale 0.001, mean" in agents.trials["ran"]
    while s.state["round"] == 2:
        s.step()
    agents.plan = {"metrics": []}
    rec = play_round(s)
    assert any("has none yet" in e for e in rec["plan_errors"])          # the problem of round 2 needs one
    assert s.lib["problem"].cards[new]["evidence"]["score"] == s.table().first_answer(new)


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
    monkeypatch.setattr(s, "_match", lambda blanks: [r | {"status": "not_run", "error": "late"} if n % 2 else r for n, r in enumerate(whole(blanks))])
    rec = play_round(s)
    assert rec["match"] == {"runs": 3, "left_blank": 3, "why_blank": ["not_run: late"]} and s.table().blanks("RT.TSP")
    monkeypatch.setattr(s, "_match", whole)
    play_round(s)
    keys = [(r["problem"], r["algorithm"], r["key"]) for r in s.rows]
    assert s.table().blanks("RT.TSP") == [] and len(keys) == len(set(keys))


def test_the_report_names_the_entries_and_the_card_the_parent(setup):
    """Folders the report does not name are drafts. The parent is the entry of the side's own library that card.yaml names."""
    make, agents = setup
    s = make()
    first = {x: next(i for i in s.lib["algorithm"].cards if x in i) for x in ("TSP", "CVRP")}

    def trouble(role, task):
        if role == "algorithm_generator" and task.startswith("# Round"):
            out = s.side["algorithm"] / "outbox"
            for name, cls, parent in (("better", "RT.TSP", first["TSP"]), ("orphan", "RT.CVRP", "ALG-RT-CVRP-000099-X"), ("only-a-draft", "RT.TSP", None)):
                code = (ROOT / "seeds/types" / SEEDS[cls] / "simple.py").read_text()
                draft(out, name, cls, code + f"# {name}\n", "algorithm")
                card = yaml.safe_load((out / name / "card.yaml").read_text()) | {"parent": parent}
                (out / name / "card.yaml").write_text(yaml.safe_dump(card))
            hand_in(out, "better", "orphan")
            return AgentResult("ok", 0.1)
    agents.trouble = trouble
    rec = play_round(s)
    new = {c["name"]: c for i, c in s.lib["algorithm"].cards.items() if i in rec["new_entries"]["algorithm"]}
    assert {n: (c["mode"], c["parent"]) for n, c in new.items()} == {"better": ("refine", first["TSP"]), "orphan": ("create", None)}
    told = s.state["feedback"]["algorithm"]["not_accepted"]
    assert len(told) == 1 and "counts as one without a parent" in told[0]["errors"][0]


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
    assert "broken,PRB-RT-TSP" in ran and ",trial/1,failed,1,1," in ran and "# good on PRB-RT-TSP" in ran and "Trials left: 11" in ran and "Trials left: 8" in agents.trials["junk"]
    assert "time_s,compile_s,note" in ran and "numba compiled" not in ran
    assert all("Not run: " in agents.trials[k] for k in ("outside", "foreign", "junk"))
    assert rec["trials"] == {"problem": 0, "algorithm": 4} and not any(r["key"].startswith("trial") for r in s.rows)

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
    assert json.loads(old)["requests"]["problem"] == ["a request"]                          # what agents wrote stays in the history


def test_a_desk_takes_so_many_requests(setup):
    """Every request counts, whatever becomes of it."""
    make, _ = setup
    desk = TrialDesk(make(), "algorithm", 1, 2, time.time() + 900)
    said = [desk({"entries": ["../inbox"]}) for _ in range(3)]
    assert "neither a folder" in said[1] and "Trials left: 0" in said[1] and said[2].startswith("Not run: no trials left")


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
    assert old.state["round"] == 2 and len(old.lib["algorithm"].cards) == 3 and old.book.problems()     # as round 1 left it
    assert old.store.spent()["usd"] == 0
    play_round(old)
    assert old.state["round"] == 3 == s.state["round"]


def test_meta_agent_steers_the_round(setup):
    """Its types and requests take effect, and the sides' answers come back to it."""
    make, agents = setup
    s = make()
    play_round(s)
    agents.plan = {"requests": {"algorithm": ["beat the first algorithm", " ", 7], "problem": []}}

    def trouble(role, task):
        if role == "algorithm_generator" and task.startswith("# Round"):
            assert "1. beat the first algorithm" in task and "RT.CVRP" in task
            hand_in(s.side["algorithm"] / "outbox", requests=[{"request": 1, "done": True, "note": "yes"}, 3])
            return AgentResult("ok", 0.1)
    agents.trouble = trouble
    rec = play_round(s)
    assert rec["plan"]["requests"]["algorithm"] == ["beat the first algorithm"]
    assert all(e.startswith('"verdicts"') for e in rec["plan_errors"]), rec["plan_errors"]     # blank and non-text requests are dropped, not sent back
    agents.trouble, agents.plan = lambda role, task: None, {"types": [{"type": "RT.TSP", "reason": "x"}]}
    agents.verdicts = [{"id": i, "legitimate": True, "reason": "x"} for lib in s.lib.values() for i in lib.cards]
    agents.plan_back = {"types": [{"type": c, "reason": "x"} for c in ("RT.CVRP", "RT.TSP")]}
    s.step()
    seen = [c for c in agents.seen["meta"] if c["task"].startswith("# Round")][-1]
    assert "beat the first" in seen["inbox/last_plan.json"] and "note: 'yes'" in seen["inbox/reports.yaml"]
    assert {"inbox/table/overview.csv", "inbox/table/RT.CVRP.csv", "inbox/table/metrics.csv", "inbox/types.csv", "inbox/health/algorithm.md"} <= set(seen)
    assert "must name 2 different types" in agents.seen["meta"][-1]["task"] and s.state["plan"]["types"] == ["RT.CVRP", "RT.TSP"]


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
    (kb_dir / "types/RT.CVRP/card.md").write_text("line\n" * 200)
    play_round(s)
    health = (s.side["algorithm"] / "inbox" / "health.md").read_text()
    assert "notes.md" in health and "types/RT.CVRP/card.md: 201 lines, at most 40" in health and "README.md" in health
    assert [x[0] for x in s.state["kb_lines"]["algorithm"]] == [1, 2] and s.state["kb_lines"]["algorithm"][1][1:] == [1, 1]    # its card, rewritten
    assert "- lines without scratch/: " in health and " removed since the start" in health
    for _ in range(s.cfg["kb"]["scratch_rounds"] + 1):
        play_round(s)
    assert not (kb_dir / "scratch" / "try.py").exists() and s.store._git("show", "round-00002:algorithm_side/kb/scratch/try.py") == "x = 1\n"
    assert any(r["scratch_deleted"]["algorithm"] == ["scratch/try.py"] for r in s.store.read("rounds"))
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
    assert second["task"].startswith("# Your plan did not pass") and '"verdicts": none on' in second["task"]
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
    s.cfg["governance"]["iterations"] = 0

    def trouble(role, task):
        t, side = s.state["round"], role.split("_")[0]
        if role == "meta" or not task.startswith("# Round"):
            return None
        out, desk = s.side[side] / "outbox", TrialDesk(s, side, t, 5, time.time() + 900)
        if side == "problem" and t == 1:
            define(out, "jobs", "SC.WCT")
            define(out, "copy", "SC.WCU")
            results["trial"] = desk({"entries": ["jobs"]})
            names = ["jobs", "copy"]
        elif side == "algorithm" and t == 2:
            results["algorithm side"] = task, "\n".join(agents.seen[role][-1])
            draft(out, "wspt", "SC.WCT", OWN["solver.py"] + "# mine\n", "algorithm")
            results["answer"] = desk({"entries": ["wspt"]})
            names = ["wspt"]
        else:
            names = []
        hand_in(out, *names, message="a new kind of problem" if side == "problem" else None)
        return AgentResult("ok", 0.1)
    agents.trouble, agents.types = trouble, ["new", "RT.TSP"]
    rec = play_round(s)
    assert "simple.py of jobs" in results["trial"], results
    assert "problem,algorithm,instance,status,regret," in results["trial"] and "# jobs: the strongest algorithm here, simple.py of jobs, leaves" in results["trial"]
    assert "your solver.py, after 240 s, 0, and 0 after the algorithms' time" in results["trial"], results["trial"]
    assert rec["new_types"] == ["SC.WCT"] and s.types.open() == ["RT.CVRP", "RT.TSP", "SC.WCT"] and rec["plan"]["types"] == ["RT.TSP"], rec
    assert "another entry defines one" in str(s.state["feedback"]["problem"])
    prb = next(i for i in s.lib["problem"].cards if ids.class_of(i) == "SC.WCT")
    first = [r for r in s.rows if r["round"] == 1 and r["problem"] == prb]
    assert first and all(r["status"] == "ok" for r in first) and s.book.get(prb)
    assert s.table().iterations("SC.WCT") == 0

    agents.types = ["SC.WCT", "RT.TSP"]
    rec = play_round(s)
    task, files = results["algorithm side"]
    assert "SC.WCT Weighted completion times on one machine: one sequence, cost depends on position. NEW TO YOU." in task
    assert "SC.WCT.rules.py" in files and "/solver.py" not in files and "simple.py" not in files
    assert "regret" in results["answer"] and rec["new_entries"]["algorithm"]
    assert s.table().iterations("SC.WCT") == 1 and s.table().first_answer(prb) == 0
    meta = last_plan(agents)
    assert "type/rules.py" in meta["task"] and "ALG-SC-WCT-" in meta["task"]        # what defines the type is judged with it
    assert "message: a new kind of problem" in meta["inbox/reports.yaml"]

    s = make()                                                           # from disk
    assert "SC.WCT" in s.types.open()
    agents.verdicts = [{"id": "SC.WCT", "legitimate": False, "reason": "the Meta-Agent found the rules wrong"},
                       {"id": "SC.NONE", "legitimate": False, "reason": "x"}]
    agents.types = ["SC.WCT", "RT.CVRP"]
    s.step()
    assert "SC.WCT" not in s.types.open() and not s.lib["problem"].playable(prb) and s.round_types() == ["RT.CVRP"]
    errors = check_draft("problem", {"card": {"name": "abc", "class": "SC.WCT", "summary": "s"}, "readme": None,
                                     "files": {"generator.py": "x=1", "solver.py": ""}}, s.lib["problem"], s.types)
    assert "it was closed: the league found the rules wrong" in str(errors)          # the sides know only the league


def test_a_type_too_easy_or_too_loose_is_refused(setup):
    """A type whose simple method is as good as its solver shows nothing; rules that let a wrong solution through are found."""
    make, agents = setup
    s = make()
    s.cfg["governance"]["iterations"] = 0
    drafts = {1: ("easy", "SC.EASY", OWN | {"simple.py": OWN["solver.py"]}),
              2: ("loose", "SC.LOOSE", OWN | {"rules.py": OWN["rules.py"].replace("if sorted(solution) !=", "if 0 and sorted(solution) !=")})}

    def trouble(role, task):
        if role != "problem_generator" or not task.startswith("# Round"):
            return None
        out = s.side["problem"] / "outbox"
        name, cls, files = drafts[s.state["round"]]
        define(out, name, cls, files)
        hand_in(out, name)
        return AgentResult("ok", 0.1)
    agents.trouble, agents.types = trouble, ["new", "RT.TSP"]
    rec = play_round(s)
    assert "otherwise nothing shows" in str(rec["first_check_failures"]["problem"]["easy"])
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
    assert "## Defining a new type" not in tasks.generator("problem", 1, s.state["plan"], s.cfg | {"new_types": False}, ((0, 0), [], []), 9, [])
    assert "## Defining a new type" in tasks.generator("problem", 1, s.state["plan"], s.cfg, ((0, 0), [], []), 9, [])


def test_the_sides_know_only_the_league(setup):
    """The two sides never learn that a Meta-Agent exists, even if it names itself in what it writes to them."""
    make, agents = setup
    s = make()
    play_round(s)
    bad = next(i for i, c in s.lib["problem"].cards.items() if c["round"] == 1)
    agents.brief = "The Meta-Agent read your scores.\nI, the meta agent, ask for more."
    agents.plan = {"requests": {"problem": ["The Meta-Agent wants a harder TSP"], "algorithm": ["Meta_Agent: faster"]}}
    agents.verdicts = [{"id": bad, "legitimate": False, "reason": "the Meta-Agent found a hard-coded answer"}]
    play_round(s)
    agents.plan, agents.verdicts = {}, []
    play_round(s)
    seen = [x for role in ("problem_generator", "algorithm_generator") for x in agents.seen[role]]
    text = "\n".join(v for x in seen for v in x.values())
    assert "more" in text and "harder TSP" in text and "hard-coded answer" in text and "report.json" in text
    assert not re.search(r"meta[\s_-]*agent|to_meta|\bmeta\b", text, re.I), re.search(r".{60}meta.{60}", text, re.I | re.S)


def test_only_english_goes_from_one_agent_to_another(setup):
    """Lines in another script are left out of briefs and messages, and a verdict needs a reason in English."""
    make, agents = setup
    s, foreign = make(), "\u66f4\u96be\u7684\u9898"
    play_round(s)
    new = [i for lib in s.lib.values() for i, c in lib.cards.items() if c["round"] == 1]
    agents.brief = f"harder instances\n{foreign}\nand larger ones"
    agents.verdicts = [{"id": i, "legitimate": True, "reason": foreign} for i in new]

    def trouble(role, task):
        if role != "meta" and task.startswith("# Round"):
            hand_in(s.side[role.split("_")[0]] / "outbox", message=f"done\n{foreign}\n")
            return AgentResult("ok", 0.1)
    agents.trouble = trouble
    rec = play_round(s)
    assert not set(new) & set(s.state["judged"]) and any("in English" in e for e in rec["plan_errors"])
    wrote = [x for x in agents.seen["problem_generator"] if x["task"].startswith("# Round")][-1]
    assert wrote["inbox/brief.md"] == "harder instances\nand larger ones"
    assert {side: x["message"] for side, x in s.state["reports"].items()} == {"problem": "done\n", "algorithm": "done\n"}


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


def test_large_classes_stay_readable(setup):
    """The index an agent reads every round has a fixed size; nothing drops out of the complete list."""
    make, _ = setup
    lib = make().lib["algorithm"]
    made = [lib.add({"name": f"n{i}", "class": "RT.TSP", "summary": f"entry {i}"}, f"# {i}", "", 1, "create", None, {})
            for i in range(80)]
    lib.set_evidence({i: {"runs": 1, "score": 1 - k / 100, "regret": 0.1} for k, i in enumerate(reversed(made))})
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


def test_rounds_without_a_blank_are_not_a_fault(setup, monkeypatch):
    make, _ = setup
    s = make()
    monkeypatch.setattr(type(s.table()), "blanks", lambda self, *classes: [])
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


def test_lines_added_and_removed():
    before = {"a.md": b"one\ntwo\n\nthree\n", "b.md": b"four\n"}
    assert kb.line_changes(before, {"a.md": b"one\ntwo\nfour\n", "c.md": b"new\n", "scratch/x.py": b"x = 1\n"}) == (1, 1)
    assert kb.line_changes({}, before) == (4, 0) and kb.line_changes(before, before) == (0, 0)


def test_kb_changes(tmp_path):
    (tmp_path / "a.md").write_text("a" * 100)
    (tmp_path / "b.md").write_text("b" * 100)
    before = kb.digests(kb.snapshot(tmp_path))
    (tmp_path / "a.md").write_text("a" * 40)
    (tmp_path / "b.md").write_text("")
    (tmp_path / "c.md").write_text("c")
    kb.tidy(tmp_path)
    assert kb.changes(before, kb.digests(kb.snapshot(tmp_path))) == ["new c.md (0.0 KB)", "a.md 0.1 KB -> 0.0 KB", "deleted b.md"]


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
    text = {side: tasks.generator(side, 1, s.state["plan"], s.cfg, ((0, 0), [], []), 9, [("RT.TSP", "Euclidean TSP", "one sequence.", False)]) for side in s.side}
    text["meta"] = tasks.meta(1, s.cfg, {"problem": "p", "algorithm": "a"}, {"PRB-1": ["p/x.py"]}, s.league(), 7, ((0, 0), [], []))
    for name, x in text.items():
        assert not re.search(r"\btier\b|plateau|headroom|holdout|held.out|focus|dashboard|matri|attic|roster|kb/methods|to_league|retire", x), (name, re.search(r".{40}(\btier\b|plateau|headroom|holdout|held.out|focus|dashboard|matri).{40}", x, re.S))
        assert "{" + "cfg" not in x and "The score is the regret at that time divided by scale" in x
    assert "LKH" in text["problem"] and "LKH" not in text["algorithm"] and "- PRB-1: p/x.py" in text["meta"]
    assert "No new type this round: every open type needs 3 iterations first; RT.CVRP has 0, RT.TSP has 0," in text["meta"]
    assert "Without one: PRB-" in text["meta"] and "At most 30% of a type's problems" in text["meta"]
