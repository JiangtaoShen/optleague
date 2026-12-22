"""Every way a run can be interrupted must leave it as if the interrupted stage had never started."""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

import run
from scripted import ROOT, TSP, Scripted, draft, open_system, small_config
from seos import loop
from seos.agents import AgentResult
from seos import kb
from seos.files import read_json, read_jsonl
from seos.store import Store
from seos.transport import ClusterUnavailable, JobFailed, Local
from test_loop import archived, play_round, seeded, setup  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(run, "WAIT_S", (0, 0))
    monkeypatch.setattr(loop, "RETRY_AGENT_S", 0)


def tree(s):
    """The versioned state, without times."""
    return {"round": s.state["round"], "stage": s.state["stage"], "rows": len(s.rows), "records": [r["round"] for r in s.store.read("rounds")],
            "cards": {side: {i: c["status"] for i, c in s.lib[side].cards.items()} for side in s.lib}}


def check_complete(s, rounds, played=None):
    """No gaps, no duplicates, nothing left over."""
    assert [r["round"] for r in s.store.read("rounds")] == list(range(rounds))
    keys = [(r["problem"], r["algorithm"], r["key"]) for r in s.rows]                          # each run once in the whole league
    assert len(keys) == len(set(keys)) and {r["round"] for r in s.rows} == set(range(played or rounds))
    for lib in s.lib.values():
        numbers = sorted(int(i.split("-")[3]) for i in lib.cards)
        assert numbers == list(range(1, len(numbers) + 1))               # no number lost to an undone entry
        assert (lib.root / "CHANGELOG.md").read_text().count("added ") == len(numbers)
    assert s.store._git("status", "--porcelain") == ""


class Flaky(Local):
    """Fails on the calls listed as (kind of job, nth job of that kind)."""

    def __init__(self, faults):
        super().__init__(8)
        self.faults, self.count = faults, {}

    def run(self, key, bundle, *a, **k):
        kind = {"c": "check", "m": "match", "t": "trial", "-": "reference"}[key[6]]
        self.count[kind] = self.count.get(kind, 0) + 1
        fault = self.faults.get((kind, self.count[kind]))
        if fault:
            raise fault("test")
        return super().run(key, bundle, *a, **k)


@pytest.mark.parametrize("role", ["meta", "problem_generator", "algorithm_generator"])
def test_crash_while_an_agent_works(setup, role, tmp_path):
    """A fault inside a stage, after the agent already changed files."""
    make, agents = setup
    s, left = make(), [2]

    def trouble(r, task):
        if r == role and left[0]:
            left[0] -= 1
            (s.store.world / "problem_side/library/index.md").write_text("half written")
            (s.meta / "kb/junk.md").write_text("x")
            raise OSError("disk")
    agents.trouble = trouble
    run.play(s, 1, tmp_path / "STOP")
    assert not (s.meta / "kb/junk.md").exists()
    check_complete(s, 2)
    assert tree(make()) == tree(s)


def test_model_service_away(setup, tmp_path):
    """Both generators lose the service: the plan is kept, nobody is blamed, the attempts stay on the books."""
    make, agents = setup
    s, left, checks = make(), [4], []

    def trouble(role, task):
        if role.endswith("_generator") and left[0]:
            left[0] -= 1
            return AgentResult("unavailable", 1.0, error="usage limit")
    agents.trouble, agents.up = trouble, lambda: checks.append(1) or len(checks) > 2
    run.play(s, 1, tmp_path / "STOP")
    assert agents.calls.count("meta") == 1 and s.store.read("rounds")[-1]["agents"]["problem_generator"]["status"] == "ok"
    check_complete(s, 2)
    lost = [r for r in read_jsonl(s.store.ledger) if r.get("status") == "unavailable" and "generator" in r["name"]]
    assert len(lost) == 4
    assert sum("unavailable" in v for k, v in archived(s, 1).items() if k.endswith("generator/result.json")) == 4


def test_no_stage_is_paid_while_the_service_is_away(setup, tmp_path):
    make, agents = setup
    s, checks = make(), []
    agents.trouble = lambda role, task: AgentResult("unavailable", 1.0) if role == "meta" and len(checks) < 5 else None
    agents.up = lambda: checks.append(1) or len(checks) >= 5
    run.play(s, 1, tmp_path / "STOP")
    assert agents.calls.count("meta") == 3 and len(checks) == 5          # tried twice, then only asked, then done
    check_complete(s, 2)


def test_one_agent_that_always_fails_does_not_stop_the_league(setup, tmp_path):
    """The service works, but one side's call breaks every time: the round goes on and the other side's work counts."""
    make, agents = setup
    s = make()
    agents.trouble = lambda role, task: AgentResult("unavailable", 1.0, error="prompt is too long") if role == "algorithm_generator" else None
    run.play(s, 1, tmp_path / "STOP")
    rec = s.store.read("rounds")[-1]
    assert rec["agents"]["algorithm_generator"]["status"] == "cut" and "too long" in rec["agents"]["algorithm_generator"]["error"]
    assert rec["new_entries"]["problem"] and agents.calls.count("problem_generator") == 2      # wrote, reflected: nothing to repair
    check_complete(s, 2)


def test_cluster_away(setup, tmp_path):
    """During checks and match: the stage waits and repeats, generators are not called again and not blamed."""
    make, agents = setup
    s = make()
    s.transport = Flaky({("trial", 1): ClusterUnavailable, ("check", 1): ClusterUnavailable, ("check", 3): ClusterUnavailable,
                         ("match", 1): ClusterUnavailable, ("match", 2): ClusterUnavailable})
    run.play(s, 1, tmp_path / "STOP")
    assert "not counted: the cluster" in agents.trials["ran"] and f"Trials left: {s.cfg['trial']['per_round']}" in agents.trials["junk"]
    assert agents.calls.count("problem_generator") - agents.calls.count("problem_generator_repair") >= 2
    assert sum(t["task"].startswith("# Round") for t in agents.seen["problem_generator"]) == 1
    tries = {k: v for k, v in archived(s, 1).items() if k.startswith("r00001m")}
    assert len(tries) == 3 and sum('"ClusterUnavailable"' in v for v in tries.values()) == 2
    rec = s.store.read("rounds")[-1]
    assert list(rec["first_check_failures"]["algorithm"]) == ["broken"]
    check_complete(s, 2)


def test_broken_job(setup, tmp_path):
    """A job that dies is tried again at once; a match that dies twice gives no scores but the run goes on."""
    make, _ = setup
    s = make()
    s.transport = Flaky({("check", 1): JobFailed, ("match", 1): JobFailed, ("match", 2): JobFailed})
    run.play(s, 1, tmp_path / "STOP")
    assert not [r for r in s.rows if r["round"] == 1] and s.state["rounds_without_scores"] == 1
    assert s.store.read("rounds")[-1]["match"] == {"runs": 0, "left_blank": 6, "why_blank": ["not_run: the match job broke down"]}
    assert list(s.store.read("rounds")[-1]["first_check_failures"]["algorithm"]) == ["broken"]
    check_complete(s, 2, played=1)
    s.transport = Flaky({("match", n): JobFailed for n in range(1, 9)})
    with pytest.raises(loop.NoScores):
        run.play(s, 5, tmp_path / "STOP")
    assert make().state["round"] == 3


def test_the_second_attempt_fits_into_the_round(setup, tmp_path):
    """A match job that dies after some minutes is repeated with the time that is left."""
    make, _ = setup
    s = make()
    s.cfg["minutes"]["match_longest"] = 99                               # only the round's end counts here
    limits = []

    class Dies(Local):
        def run(self, key, bundle, limit, **k):
            if key.endswith("m"):
                limits.append((limit, bundle["deadline_s"]))
                if len(limits) == 1:
                    s.deadline -= limit / 2                              # half of its time has passed
                    raise JobFailed("node failure")
            return super().run(key, bundle, limit, **k)
    s.transport = Dies()
    run.play(s, 1, tmp_path / "STOP")
    (a, a2), (b, b2) = limits
    assert a == a2 and b == b2 and 0.4 * a < b < 0.6 * a
    assert {r["status"] for r in s.rows if r["round"] == 1} == {"ok"}


@pytest.mark.parametrize("state,counted,says", [("", False, "not counted: the cluster lost the trial job"),
                                                 ("COMPLETED", False, "not counted: the cluster lost the trial job"),
                                                 ("OUT_OF_MEMORY", True, "broke off without a result: the job as a whole ran out of memory")])
def test_a_trial_job_that_breaks_off(setup, tmp_path, state, counted, says):
    """The side learns why, but not the cluster's log; it pays for the trial only if the job itself broke off."""
    make, agents = setup
    s = make()
    s.transport = Flaky({("trial", 1): lambda message: JobFailed("slurmstepd: node log", state)})
    run.play(s, 1, tmp_path / "STOP")
    ran = agents.trials["ran"]
    assert says in ran and "node log" not in ran and f"Trials left: {s.cfg['trial']['per_round'] - counted}" in agents.trials["junk"]


def test_a_failed_restore_is_waited_for(setup, tmp_path, monkeypatch):
    """Going back to the last commit fails a few times: the run waits and tries again, as for an outage."""
    make, agents = setup
    s, restore, left = make(), type(make().store).restore, [4]

    def failing(store):
        if left[0]:
            left[0] -= 1
            raise RuntimeError("git reset: unable to write")
        restore(store)
    monkeypatch.setattr(type(s.store), "restore", failing)
    first = [1]
    agents.trouble = lambda role, task: AgentResult("unavailable", 1.0) if role == "meta" and first and first.pop() else None
    s.transport = Flaky({("match", 1): ClusterUnavailable})
    run.play(s, 1, tmp_path / "STOP")
    assert left == [0]
    check_complete(s, 2)


def test_malformed_output_costs_only_itself(setup, tmp_path):
    """Everything an agent may get wrong in its files. The same output would come again, so it must never be a crash."""
    make, agents = setup
    s = make()
    half = '"\\ud83d rocket"'                                             # JSON and YAML escape of half a character

    def trouble(role, task):
        out = {"meta": s.meta}.get(role) or s.side[role.split("_")[0]]
        if role == "problem_generator":
            names = []
            for i, card in enumerate(("class: [RT.TSP]", "class: RT.TSP\nname: {a: 1}", f"class: RT.TSP\nsummary: {half}",
                                      "a: &a [1]\nclass: *a", "- 1", "", "{" * 500, "class: RT.TSP\nname: 2024-01-01")):
                draft(out / "outbox", f"d{i}", "RT.TSP", TSP % 9 + f"# {i}", "problem")
                (out / "outbox" / f"d{i}" / "card.yaml").write_text(card)
                names.append(f"d{i}")
            (out / "outbox/d5/generator.py").write_text("x = " + "(" * 5000)
            roster = [{"mode": "create", "dir": n} for n in [*names, "a\0b", "..", "", None, ["x"], "nope", "d1/../d2"]]
            roster += [{"mode": "refine", "dir": "d1", "parent": ["x"]}, {"mode": "select", "id": {}}, 5, None]
            (out / "outbox/roster.json").write_text(json.dumps(roster))
            return AgentResult("ok", 1.0)
        if role == "algorithm_generator":
            i = next(iter(s.lib["algorithm"].cards))
            (out / "outbox/library.json").write_text(json.dumps([
                {"id": [i], "retire": "x"}, {"id": i, "retire": ["x"]}, {"id": i, "summary": "a\nb"}, {"id": i}, 7, None]))
            (out / "outbox/replies.json").write_text('{"request": 1}')
            (out / "outbox/roster.json").write_text("{")
            return AgentResult("ok", 1.0)
    agents.trouble = trouble
    run.play(s, 1, tmp_path / "STOP")
    rec = s.store.read("rounds")[-1]
    assert rec["new_entries"]["problem"] == []
    assert rec["library_changes"]["algorithm"] == [] and len(s.state["feedback"]["algorithm"]["not_accepted"]) == 6 + 2     # and no entry for either type
    check_complete(s, 2, played=1)                                       # nothing was fielded, so nothing was blank
    assert s.state["rounds_without_scores"] == 0
    assert tree(make()) == tree(s)


def test_spending_and_time_limit(setup, tmp_path):
    make, _ = setup
    s = make()
    run.play(s, 0, tmp_path / "STOP", max_usd=s.store.spent()["usd"] + 0.005)
    assert s.state["stage"] == "write" and s.state["round"] == 1         # stopped after the first call
    run.play(s, 0, tmp_path / "STOP", hours=s.state["elapsed_s"] / 3600 + 1e-6)
    assert s.state["stage"] == "admit" and s.state["round"] == 1         # the stage that reached the limit is complete


def test_killed_between_commit_and_tag(setup):
    make, _ = setup
    s = make()
    s.store.commit("x", ["round-00099", "hour-099"])
    s.store._git("tag", "-d", "round-00099")
    make()
    assert {"round-00099", "hour-099"} <= set(s.store._git("tag").split())


def test_killed_while_being_created(tmp_path):
    """What an unfinished creation left behind must not be in the way."""
    for _ in range(2):
        store = Store(tmp_path / "new")
        store.create(small_config())
        store._git("add", "-A")


def test_stop_and_repeated_crash(setup, tmp_path):
    make, agents = setup
    s = make()

    def trouble(role, task):
        raise OSError("always")
    agents.trouble = trouble
    with pytest.raises(OSError):
        run.play(s, 1, tmp_path / "STOP")
    (tmp_path / "STOP").touch()
    run.play(s, 0, tmp_path / "STOP")
    assert tree(make()) == tree(s) and s.state["round"] == 1


@pytest.mark.parametrize("role", ["meta", "algorithm_generator"])
def test_killed_process(seeded, tmp_path, role):  # noqa: F811
    """The real thing: the process is killed, its lock and its children go with it, and the run continues."""
    path = tmp_path / "run"
    shutil.copytree(seeded, path)
    env = os.environ | {"SEOS_SANDBOX": "none"}
    p = subprocess.Popen([sys.executable, str(ROOT / "tests/scripted.py"), str(path), "local", "1", f"hang:{role}"], env=env)
    end = time.time() + 120
    while not list((path / "archive/round_00001").glob(f"*_{role}/task.md")):
        assert time.time() < end and p.poll() is None
        time.sleep(0.2)
    with pytest.raises(SystemExit):
        run.hold(path / "lock")                                          # still running: no second process
    time.sleep(0.5)
    p.kill()
    p.wait()
    (path / "history.git/index.lock").touch()                            # as if it died inside git
    jobs = len(list((path / "archive/round_00001").glob("*.json")))
    with open(path / "ledger.jsonl", "a") as fh:
        fh.write('{"cut')
    lock = run.hold(path / "lock")
    s = open_system(path, Scripted())
    assert s.state["round"] == 1 and s.state["stage"] == {"meta": "plan", "algorithm_generator": "write"}[role]
    play_round(s)
    check_complete(s, 2)
    assert any('"interrupted"' in v for v in archived(s, 1).values())
    assert sum(r.get("status") == "interrupted" for r in read_jsonl(s.store.ledger)) >= 1     # the cut line costs no other
    assert sum(r["kind"] not in ("agent", "reference") and r["round"] == 1 for r in read_jsonl(s.store.ledger)) == \
        sum(k.startswith("r0") for k in archived(s, 1)) > jobs
    lock.close()


CHILD = """
import subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from seos import children
children.end_with_me()
c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], **children.group())
print(c.pid, flush=True)
time.sleep(600)
"""


def test_children_die_with_the_run():
    """An agent outlives nothing: when the run is killed outright, the processes it started are killed too."""
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(ROOT)], stdout=subprocess.PIPE, text=True)
    child = int(p.stdout.readline())
    p.kill()
    p.wait()
    end = time.time() + 10
    while alive(child):
        assert time.time() < end, "the child outlived the run"
        time.sleep(0.1)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] != "Z"


def test_nothing_an_agent_writes_stops_the_run(tmp_path):
    """JSON nested thousands deep is no JSON; what an agent cuts twice is kept twice in attic/."""
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 100_000 + "]" * 100_000)
    assert read_json(deep, "default") == "default"
    kb_dir, attic = tmp_path / "kb", tmp_path / "attic"
    kb_dir.mkdir()
    for text in ("first notes", "second notes"):
        (kb_dir / "notes.md").write_text(text)
        before = kb.snapshot(kb_dir)
        (kb_dir / "notes.md").write_text("")
        kb.keep_lost(kb_dir, before, attic)
    assert sorted(p.read_text() for p in attic.iterdir()) == ["first notes", "second notes"]


def test_agent_cannot_touch_the_history(setup):
    """Git files an agent writes are dropped, and an ignore file hides nothing."""
    make, _ = setup
    s = make()
    (s.meta / "kb").mkdir(parents=True, exist_ok=True)
    (s.meta / "kb/.gitignore").write_text("*")
    (s.meta / "kb/.git").mkdir()
    (s.meta / "kb/.git/config").write_text("[core]\nhooksPath = x\n")
    (s.meta / "kb/note.md").write_text("kept")
    s.store.commit("test")
    s.store.restore()
    assert (s.meta / "kb/note.md").exists() and not list(s.store.world.rglob(".git*"))
