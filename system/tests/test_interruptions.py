"""Every way a run can be interrupted must leave it as if the interrupted stage had never started."""
import os
import shutil
import subprocess
import sys
import time

import pytest

import run
from scripted import ROOT, Scripted, open_system
from seos import loop
from seos.agents import AgentResult
from seos.files import read_jsonl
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


def check_complete(s, rounds):
    """No gaps, no duplicates, nothing left over."""
    assert [r["round"] for r in s.store.read("rounds")] == list(range(rounds))
    keys = [(r["round"], r["problem"], r["algorithm"], r["instance"]) for r in s.rows]
    assert len(keys) == len(set(keys)) and {k[0] for k in keys} == set(range(rounds))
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
        kind = {"c": "check", "m": "match", "t": "trial"}[key[6]]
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
    s, left = make(), [4]

    def trouble(role, task):
        if role.endswith("_generator") and left[0]:
            left[0] -= 1
            return AgentResult("unavailable", 1.0, error="usage limit")
    agents.trouble = trouble
    run.play(s, 1, tmp_path / "STOP")
    assert agents.calls.count("meta") == 1 and s.store.read("rounds")[-1]["agents"]["problem_generator"]["status"] == "ok"
    check_complete(s, 2)
    assert sum(r.get("status") == "unavailable" for r in read_jsonl(s.store.ledger)) == 4
    assert sum("unavailable" in v for k, v in archived(s, 1).items() if k.endswith("result.json")) == 4


def test_curators_away(setup, tmp_path):
    """The match does not depend on the curators; they come back the next round."""
    make, agents = setup
    s = make()
    agents.trouble = lambda role, task: AgentResult("unavailable", 1.0) if "curator" in role else None
    run.play(s, 1, tmp_path / "STOP")
    assert s.state["last_curation"] == 0 and "curation" not in s.store.read("rounds")[-1]
    check_complete(s, 2)
    agents.trouble = lambda role, task: None
    run.play(s, 1, tmp_path / "STOP")
    assert s.state["last_curation"] == 2 and all(c["status"] == "reviewed" for c in s.lib["problem"].cards.values())


def test_cluster_away(setup, tmp_path):
    """During checks and match: the stage waits and repeats, generators are not called again and not blamed."""
    make, agents = setup
    s = make()
    s.transport = Flaky({("trial", 1): ClusterUnavailable, ("check", 1): ClusterUnavailable, ("check", 3): ClusterUnavailable,
                         ("match", 1): ClusterUnavailable, ("match", 2): ClusterUnavailable})
    run.play(s, 1, tmp_path / "STOP")
    assert "not counted: the cluster" in agents.trials["ran"] and "Trials left: 4" in agents.trials["junk"]
    assert agents.calls.count("problem_generator") - agents.calls.count("problem_generator_repair") >= 2
    assert sum(t["task"].startswith("# Round") for t in agents.seen["problem_generator"]) == 1
    assert agents.calls.count("problem_curator") == 1                    # its work survived the repeated match
    tries = {k: v for k, v in archived(s, 1).items() if k.startswith("r00001m")}
    assert len(tries) == 3 and sum('"ClusterUnavailable"' in v for v in tries.values()) == 2
    rec = s.store.read("rounds")[-1]
    assert list(rec["first_check_failures"]["problem"]) == ["windows"] and rec["curation"]["problem"]
    check_complete(s, 2)


def test_broken_job(setup, tmp_path):
    """A job that dies is tried again at once; a match that dies twice gives no scores but the run goes on."""
    make, _ = setup
    s = make()
    s.transport = Flaky({("check", 1): JobFailed, ("match", 1): JobFailed, ("match", 2): JobFailed})
    run.play(s, 1, tmp_path / "STOP")
    rows = [r for r in s.rows if r["round"] == 1]
    assert rows and {r["status"] for r in rows} == {"not_run"} and s.state["rounds_without_scores"] == 1
    assert list(s.store.read("rounds")[-1]["first_check_failures"]["problem"]) == ["windows"]
    check_complete(s, 2)
    s.transport = Flaky({("match", n): JobFailed for n in range(1, 9)})
    with pytest.raises(loop.NoScores):
        run.play(s, 5, tmp_path / "STOP")
    assert make().state["round"] == 3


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


@pytest.mark.parametrize("role", ["meta", "algorithm_generator", "problem_curator"])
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
    assert s.state["round"] == 1 and s.state["stage"] == {"meta": "plan", "algorithm_generator": "write"}.get(role, "play")
    play_round(s)
    check_complete(s, 2)
    assert any('"interrupted"' in v for v in archived(s, 1).values())
    assert sum(r.get("status") == "interrupted" for r in read_jsonl(s.store.ledger)) >= 1     # the cut line costs no other
    assert sum(r["kind"] != "agent" and r["round"] == 1 for r in read_jsonl(s.store.ledger)) == \
        sum(k.startswith("r0") for k in archived(s, 1)) > jobs
    lock.close()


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
