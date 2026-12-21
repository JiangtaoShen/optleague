"""Scripted agents and a run that uses them instead of the model.

  python tests/scripted.py RUN_DIR local|slurm ROUNDS [hang:ROLE]     play rounds; with hang, ROLE never answers
"""
import json
import pathlib
import re
import sys
import tempfile
import threading
import time

import yaml

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from own_type import OWN, TYPE
from seos import children
from seos.agents import AgentResult
from seos.loop import System
from seos.store import Store
from seos.transport import Local, Slurm

README = {"problem": "## Idea\nx\n## Why it is hard\nx\n## Limits\nx\n",
          "algorithm": "## Idea\nx\n## Works well on\nx\n## Weaknesses\nx\n## Usage\nx\n"}
TSP = ("import numpy as np\ndef generate(seed):\n"
       "    return {'coords': np.random.default_rng(seed).uniform(0, 9, (%d, 2)).tolist()}\n")
SEEDS = {"PK.OBPP": "obpp_bestfit", "RT.TSP": "tsp_nn2opt", "RT.CVRP": "cvrp_savings"}
ALG = "def solve(instance, budget_s, seed, report):\n    return list(range(len(instance['coords'])))\n"


def define(out, name, cls, files=OWN, **about):
    """A folder that defines a new problem type."""
    draft(out, name, cls, files["generator.py"], "problem")
    for f, text in files.items():
        (out / name / f).write_text(text)
    card = yaml.safe_load((out / name / "card.yaml").read_text()) | {"type": TYPE | about}
    (out / name / "card.yaml").write_text(yaml.safe_dump(card))


def draft(out, name, cls, code, side):
    d = out / name
    d.mkdir(parents=True, exist_ok=True)
    card = {"name": name, "class": cls, "summary": "test entry"} | ({"tier": "fast" if cls == "PK.OBPP" else "standard"} if side == "problem" else {})
    (d / "card.yaml").write_text(yaml.safe_dump(card))
    (d / "README.md").write_text(README[side])
    (d / ("generator.py" if side == "problem" else "algorithm.py")).write_text(code)


def playable(readable):
    """{side: {type: [ids]}} of the entries in the libraries a call may read, oldest first."""
    out = {"problem": {}, "algorithm": {}}
    for root in map(pathlib.Path, readable):
        for card in sorted(root.glob("*/*/*/card.yaml")):
            c = yaml.safe_load(card.read_text())
            if c["status"] != "rejected":
                out["problem" if c["id"].startswith("PRB") else "algorithm"].setdefault(c["class"], []).append(c["id"])
    return out


class Scripted:
    """Plays every role and records what each agent could see. `trouble` is called before a role acts."""

    def __init__(self):
        self.seen, self.verdicts, self.publish, self.trials, self.calls, self.reads = {}, [], [], {}, [], {}
        self.skills = {}                # role -> the kb/skills of each call
        self.readable = {}                                               # role -> the folders of every call it may read
        self.plan, self.plan_back, self.brief = {}, {}, "hello problems"    # added to plan.json; added when it comes back
        self.focus = ["RT.TSP", "PK.OBPP"]
        self.trouble = lambda role, task: None
        self.up = lambda: True                                           # the answer to the question whether the service works
        self.conversations, self.kept = [], set()                        # (role, first line of the task, session); sessions kept
        self.turns, self.snapshots = {}, {}                              # session: calls in it; folder: (label, {session: calls})
        self.context = 0                                                 # tokens each call reports, or role -> tokens
        self.budgets = []                                                # (role, context) each call was given

    def has_session(self, session):
        return session in self.kept

    def forget(self, session):
        self.kept.discard(session)
        self.turns.pop(session, None)

    def keep(self, sessions, folder, label):
        self.snapshots[str(folder)] = (label, {x: self.turns.get(x, 0) for x in sessions if x in self.kept})

    def label_of(self, folder):
        return self.snapshots.get(str(folder), (None, {}))[0]

    def put_back(self, sessions, folder):
        saved = self.snapshots.get(str(folder), (None, {}))[1]
        for x in sessions:
            self.forget(x)
            if x in saved:
                self.kept.add(x)
                self.turns[x] = saved[x]

    def call(self, role, cwd, task, log_dir, seconds, writable=("outbox", "kb"), readable=(), tool=None, system=None, session=None,
             context=0, skills=None):
        cwd, out = pathlib.Path(cwd), pathlib.Path(cwd) / "outbox"
        if task.startswith("Reply"):
            return AgentResult("ok" if self.up() else "unavailable", 0.1)
        self.calls.append(role)
        self.conversations.append((role, task.split("\n")[0], session))
        self.kept.add(session)
        self.turns[session] = self.turns.get(session, 0) + 1
        self.budgets.append((role, context))
        self.readable.setdefault(role, []).append(list(readable))
        self.skills.setdefault(role, []).append(skills)
        (log_dir / "task.md").write_text(task, encoding="utf-8")
        self.seen.setdefault(role, []).append(
            {p.relative_to(cwd).as_posix(): p.read_text(encoding="utf-8") for p in cwd.rglob("*") if p.is_file()}
            | {"task": task})
        result = self.trouble(role, task)
        if result:
            result.read = self.reads.get(role, [])
            return result
        if "## Hand over" in task:
            (cwd / "kb").mkdir(exist_ok=True)
            (cwd / "kb" / "handover.md").write_text(f"what {role} was doing")
        if role.startswith("meta"):
            if task.startswith("# Round"):
                entries = playable(readable)
                focus = [c for c in self.focus if c in entries["problem"]]
                (out / "plan.json").write_text(json.dumps({
                    "focus": [{"type": c, "reason": "test"} for c in focus],
                    "opponents": {c: {side: entries[side].get(c, [])[:6] for side in entries} for c in focus},
                    "revisit": None, "new_type": {"open": False, "reason": "test"}, "states": [],
                    "requests": {"problem": ["a request"], "algorithm": []},
                    "reasons": "test", "verdicts": self.verdicts} | self.plan))
                (out / "to_problem_side.md").write_text(self.brief)
            elif self.plan_back:
                (out / "plan.json").write_text(json.dumps(json.loads((out / "plan.json").read_text()) | self.plan_back))
        elif task.startswith("# After the match"):
            (cwd / "kb" / "types" / "RT.TSP").mkdir(parents=True, exist_ok=True)
            (cwd / "kb" / "types" / "RT.TSP" / "card.md").write_text(f"lesson of call {len(self.calls)}")
            (cwd / "kb" / "notes.md").write_text("short")
        elif task.startswith("# Repair"):
            if role == "algorithm_generator":
                draft(out, "broken", "RT.TSP", ALG + f"# {len(self.calls)}\n", "algorithm")      # new code every round
        elif role == "problem_generator":
            draft(out, "small", "RT.TSP", TSP % 30 + f"# {len(self.calls)}\n", "problem")
            draft(out, "windows", "RT.CVRP", "import os\n" + TSP % 9, "problem")
            first = sorted(p.name for p in (cwd / "library").glob("PK/OBPP/PRB*"))[0]
            (out / "roster.json").write_text(json.dumps([
                {"mode": "create", "dir": "small"}, {"mode": "create", "dir": "windows"},
                {"mode": "select", "id": first}, {"mode": "create", "dir": "../x"}]))
        elif role == "algorithm_generator":
            draft(out, "broken", "RT.TSP", "def solve(i, b, s, r):\n    return [0]\n", "algorithm")
            (out / "roster.json").write_text(json.dumps([{"mode": "create", "dir": "broken"}]))
            own = sorted(p.name for p in (cwd / "library").glob("RT/TSP/ALG*"))[0]
            draft(out, "good", "RT.TSP", ALG + "# v2\n", "algorithm")
            self.trials = {k: tool["trial"](v) for k, v in {
                "ran": {"entries": ["broken", "good", own]}, "outside": {"entries": ["../inbox"]},
                "foreign": {"entries": ["good"], "opponents": ["PRB-RT-TSP-000099-X"]}, "junk": "x"}.items()}
        context = self.context(role) if callable(self.context) else self.context
        return AgentResult("ok", 0.1, usd=0.01, read=self.reads.get(role, []), context=context, window=1000)


class Expert:
    """Plays exported agents on their own (evaluate.py). answer(role, workspace, task) writes the answer; by default a problem
    of the type the task names, or a new type, or an algorithm."""

    def __init__(self, answer=None):
        self.calls, self.forgotten, self.answer = [], [], answer or self.default
        self.lock = threading.Lock()

    def forget(self, session):
        self.forgotten.append(session)

    def call(self, role, cwd, task, log_dir, seconds, writable=("outbox", "kb"), readable=(), tool=None, system=None, session=None,
             context=0, skills=None, model=None):
        """Calls up every skill it has, as Claude Code's transcript would show it."""
        cwd = pathlib.Path(cwd)
        with self.lock:
            self.calls.append({"role": role, "task": task, "session": session, "readable": list(readable), "system": system, "skills": skills,
                               "model": model, "writable": writable,
                               "files": sorted(p.relative_to(cwd).as_posix() for p in cwd.rglob("*") if p.is_file())})
        uses = [{"type": "tool_use", "name": "Skill", "input": {"skill": f"kb:{f.parent.name}"}} for f in sorted(pathlib.Path(skills).glob("*/SKILL.md"))] \
            if skills else []
        pathlib.Path(log_dir, "transcript.jsonl").write_text(
            json.dumps({"type": "system", "subtype": "init"}) + "\n" + json.dumps({"type": "assistant", "message": {"content": uses}}) + "\n")
        self.answer(role, cwd, task)
        return AgentResult("ok", 0.1, usd=0.01, read=[])

    @staticmethod
    def default(role, cwd, task):
        out = cwd / "outbox"
        if role == "algorithm_generator":
            cls = re.search(r"is a problem of type (\S+):", task)
            if cls:                                                      # the first attempt; later ones keep it
                code = OWN["solver.py"] if cls[1] not in SEEDS else (ROOT / "seeds/algorithms" / SEEDS[cls[1]] / "algorithm.py").read_text()
                draft(out, "algorithm", cls[1], code, "algorithm")
        elif "pose a hard problem" in task and "open-01" in task:
            define(out, "problem", "SC.NEW")
        else:
            cls = re.search(r"is an algorithm of (\S+):", task)
            draft(out, "problem", cls[1] if cls else "RT.TSP", TSP % 30, "problem")


SMALL = {"references": {"pools": {"score": 3, "trial": 2, "holdout": 1}, "minutes": 0.02, "seeds": 1, "extend_minutes": 0.04,
                        "extend_seeds": 1, "cores": 2},
         "match": {"instances": 2, "holdout": 1, "sample": 1, "max_runs": 60}}


def small_config():
    """The settings of a run, with small pools and short references: a test that wants more says so."""
    cfg = yaml.safe_load((ROOT / "config/default.yaml").read_text(encoding="utf-8"))
    for k, v in SMALL.items():
        cfg[k] = cfg[k] | v
    path = pathlib.Path(tempfile.gettempdir()) / "seos_test_config.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def new_store(path):
    store = Store(path)
    store.create(small_config())
    return store


def open_system(path, agents, transport=None):
    """Create the run if needed, else return to its last commit: what run.py does."""
    store = Store(path)
    if store.exists():
        store.restore()
    else:
        store = new_store(path)
    s = System(store, agents, transport or Local(8))
    if s.state is None:
        s.seed(ROOT / "seeds")
    return s


if __name__ == "__main__":
    import run
    path, backend, rounds = pathlib.Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
    path.mkdir(parents=True, exist_ok=True)
    lock = run.hold(path / "lock")
    children.end_with_me()
    run.logging.basicConfig(level="INFO", format="%(asctime)s %(message)s")
    agents = Scripted()
    if len(sys.argv) > 4:
        hang = sys.argv[4].split(":")[1]
        agents.trouble = lambda role, task: time.sleep(600) if role == hang else None
    cfg = yaml.safe_load((ROOT / "config/default.yaml").read_text(encoding="utf-8"))
    s = open_system(path, agents, Slurm(path.name, cfg["hpc"]) if backend == "slurm" else None)
    run.play(s, rounds, path / "STOP")
