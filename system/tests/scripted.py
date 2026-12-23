"""Scripted agents and a run that uses them instead of the model.

  python tests/scripted.py RUN_DIR local|slurm ROUNDS [hang:ROLE]     play rounds; with hang, ROLE never answers
"""
import csv
import json
import os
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
SEEDS = {"RT.TSP": "tsp", "RT.CVRP": "cvrp"}
ALG = "def solve(instance, budget_s, seed, report):\n    return list(range(len(instance['coords'])))\n"
BETTER = (ROOT / "seeds/types/tsp/simple.py").read_text().replace("def solve(", "def start(") + """

def solve(instance, budget_s, seed, report):
    c, t, moves = np.array(instance['coords'], float), list(start(instance, budget_s / 4, seed, report)), MOVES
    d = np.hypot(*(c[:, None] - c[None]).transpose(2, 0, 1))
    for city in range(len(t)):                          # moves one city elsewhere, so many times
        k = t.index(city)
        rest = t[:k] + t[k + 1:]
        after = np.roll(rest, -1)
        cost = d[rest, city] + d[city, after] - d[rest, after]
        if moves and cost.min() < d[t[k - 1], city] + d[city, t[(k + 1) % len(t)]] - d[t[k - 1], t[(k + 1) % len(t)]] - 1e-9:
            t, moves = rest[:cost.argmin() + 1] + [city] + rest[cost.argmin() + 1:], moves - 1
    return t
"""                          # the simple method and then so many moves: the more, the better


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
    (d / "card.yaml").write_text(yaml.safe_dump({"name": name, "class": cls, "summary": "test entry"}))
    (d / "README.md").write_text(README[side])
    (d / ("generator.py" if side == "problem" else "algorithm.py")).write_text(code)


def iterate(desk, out, name):
    """All trials of a round, on a draft whose code gets another comment each time. Returns what the tool said."""
    code, said = next(f for f in (out / name / "algorithm.py", out / name / "generator.py") if f.exists()), []
    for n in range(desk.need):
        code.write_text(code.read_text() + f"# trial {n}\n")
        said.append(desk({"entry": name, "change": f"change {n}"}))
    return said


def merged(plan, change):
    """A plan with what a test wants different; of a side it need only name what differs."""
    return plan | {k: plan[k] | v if isinstance(v, dict) and k in plan else v for k, v in change.items()}


class Scripted:
    """Plays every role and records what each agent could see. `trouble` is called before a role acts."""

    def __init__(self):
        self.seen, self.verdicts, self.publish, self.trials, self.calls, self.reads = {}, [], [], {}, [], {}
        self.skills, self.writable = {}, {}     # role -> the kb/skills of each call; the folders it may write to
        self.readable = {}                                               # role -> the folders of every call it may read
        self.plan, self.plan_back = {}, {}                               # added to plan.json; added when it comes back
        self.type, self.new = "RT.TSP", False                            # what the Meta-Agent plans
        self.tool, self.home = {}, {}                                    # role -> the tools and the folder of its last call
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
        self.tool[role], self.home[role] = tool, cwd
        self.conversations.append((role, task.split("\n")[0], session))
        self.kept.add(session)
        self.turns[session] = self.turns.get(session, 0) + 1
        self.budgets.append((role, context))
        self.readable.setdefault(role, []).append(list(readable))
        self.skills.setdefault(role, []).append(skills)
        self.writable.setdefault(role, []).append(tuple(writable))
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
                head, *lines = csv.reader(open(cwd / f"inbox/table/{self.type}.csv"))
                problems = [x for x in lines if not x[0].startswith("(")]
                (out / "plan.json").write_text(json.dumps(merged({
                    "algorithm": {"type": self.type, "metric": {x[0]: {"weight": 1} for x in problems[:1]}, "trials": 2, "reason": "the first one"},
                    "problem": {"type": "new", "trials": 2, "reason": "test"} if self.new else
                               {"type": self.type, "metric": {[x for x in head if x.startswith("ALG")][-1]: {"weight": 1}}, "trials": 2, "reason": "the newest one"},
                    "verdicts": self.verdicts}, self.plan)))
            elif self.plan_back:
                (out / "plan.json").write_text(json.dumps(merged(json.loads((out / "plan.json").read_text()), self.plan_back)))
        elif task.startswith("# After the match"):
            (cwd / "kb" / "types" / "RT.TSP").mkdir(parents=True, exist_ok=True)
            (cwd / "kb" / "types" / "RT.TSP" / "card.md").write_text(f"lesson of call {len(self.calls)}")
            (cwd / "kb" / "notes.md").write_text("short")
        elif task.startswith("# Repair"):
            if role == "algorithm_generator":
                (out / "good/README.md").write_text(README["algorithm"])
        elif role == "problem_generator" and task.startswith("# Round"):
            draft(out, "small", "RT.TSP", TSP % 60 + f"# {len(self.calls)}\n", "problem")
            self.said = iterate(tool["trial"], out, "small")
        elif role == "algorithm_generator" and task.startswith("# Round"):
            moves, trial = 2 * int(re.match(r"# Round (\d+)", task)[1]), tool["trial"]
            draft(out, "good", "RT.TSP", BETTER.replace("MOVES", str(moves - 1)), "algorithm")
            (out / "good/README.md").write_text("to be repaired")
            self.trials = {"first": trial({"entry": "good", "change": "one more move"}), "same": trial({"entry": "good", "change": "nothing"}),
                           "outside": trial({"entry": "../inbox", "change": "x"}), "junk": trial("x")}
            draft(out, "good", "RT.TSP", BETTER.replace("MOVES", str(moves)), "algorithm")
            (out / "good/README.md").write_text("to be repaired")
            self.trials["last"] = trial({"entry": "good", "change": "one more move again"})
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
                code = OWN["solver.py"] if cls[1] not in SEEDS else (ROOT / "seeds/types" / SEEDS[cls[1]] / "simple.py").read_text()
                draft(out, "algorithm", cls[1], code, "algorithm")
        elif "pose a hard problem" in task and "open-01" in task:
            define(out, "problem", "SC.NEW")
        else:
            cls = re.search(r"is an algorithm of (\S+):", task)
            draft(out, "problem", cls[1] if cls else "RT.TSP", TSP % 30, "problem")


SMALL = {"instances": {"pools": {"score": 2, "trial": 2}, "minutes": 0.05, "seeds": 1}, "match": {"cores": 8},
         "governance": {"trials": [2, 3]}, "trial": {"confidence": 0.5, "instances": 2}}


def small_config():
    """The settings of a run, with small pools and short runs of the solvers: a test that wants more says so."""
    cfg = yaml.safe_load((ROOT / "config/default.yaml").read_text(encoding="utf-8"))
    for k, v in SMALL.items():
        cfg[k] = cfg[k] | v
    path = pathlib.Path(tempfile.gettempdir()) / f"seos_test_config_{os.getpid()}.yaml"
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
