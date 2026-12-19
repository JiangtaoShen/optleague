"""One side's agent as it was at a version of a run, in a folder of its own, to be called on its own outside the league.

<folder>/
  prompt.md               its role, from the run's frozen setup/prompts/ at that version
  library/ archive/ kb/   its side's library, append-only archive and own space at that version, its skills in kb/skills/
  types/                  the statements of the types, as its inbox showed them in the league
  agent.yaml              where it comes from (run, version, commit, round, running hours) and its model, effort and prices

A call works in a workspace of its own: a copy of kb/, an inbox with the task's material, an empty outbox. It reads the
rest where it lies, so the folder stays as it was exported and every task starts from the same agent.
"""
import json
import pathlib
import shutil
import tempfile

import yaml

from .catalogue import Catalogue
from .files import empty_dir, write_yaml
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS
from .store import Store
from .tasks import OWN_TYPES, SOLVE

ROLE = {"problem": "problem_generator", "algorithm": "algorithm_generator"}
OWN = ("library", "archive", "kb")


def export(run, version, side, dest):
    """The agent of one side ("problem" or "algorithm") at a version of the run in folder run, such as hour-024."""
    store, dest = Store(run), pathlib.Path(dest)
    commit = store.commit_of(version)
    with tempfile.TemporaryDirectory() as tmp:
        at = pathlib.Path(tmp)
        store.extract(version, at, [f"{side}_side", "problem_side/library", "system/setup", "system/state.json"])
        empty_dir(dest)
        for d in OWN:
            src = at / f"{side}_side" / d
            shutil.copytree(src, dest / d) if src.is_dir() else (dest / d).mkdir()
        shutil.copy(at / "system/setup/prompts" / f"{ROLE[side]}.md", dest / "prompt.md")
        Catalogue(at / "problem_side/library").export(dest / "types", own=side == "algorithm")
        cfg = yaml.safe_load((at / "system/setup/config.yaml").read_text(encoding="utf-8"))
        state = json.loads((at / "system/state.json").read_text(encoding="utf-8"))
    write_yaml(dest / "agent.yaml", {"run": store.path.name, "version": version, "commit": commit, "side": side, "role": ROLE[side],
                                     "round": state["round"], "hours": round(state["elapsed_s"] / 3600, 2),
                                     "new_types": cfg.get("new_types", True), "agent": cfg["agents"][ROLE[side]],
                                     "prices": cfg["agents"].get("prices") or {}})
    return dest


def about(folder):
    return yaml.safe_load((pathlib.Path(folder) / "agent.yaml").read_text(encoding="utf-8"))


def workspace(folder, work):
    """A fresh place for one task: a copy of the agent's kb/, an empty inbox/ for the task's material, an empty outbox/."""
    work = pathlib.Path(work)
    empty_dir(work)
    shutil.copytree(pathlib.Path(folder) / "kb", work / "kb")
    for d in ("inbox", "outbox"):
        (work / d).mkdir()
    return work


def context(folder, side, new_types=True):
    """What every task of an exported agent begins with: where its experience is and how to hand in an answer."""
    folder = pathlib.Path(folder).resolve().as_posix()
    if side == "problem":
        write_out = f"""outbox/problem/ with
  card.yaml     name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters),
                tier (fast | standard | extended = 0.1x, 1x, 10x the standard time limit; extended not in a type of your own)
  README.md     the idea, why it is hard, its limits
  generator.py  generate(seed) -> instance
  solver.py     in a type you defined, your best solver for it; without one, your last one of the type is used
{OWN_TYPES.replace("inbox/types.csv", "types/ and your library") if new_types else ""}"""
        types = f"{folder}/types/: the statements of the types the league started with; the types you defined are in your library"
    else:
        write_out = f"""outbox/algorithm/ with
  card.yaml     name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters)
  README.md     the idea, what it works well on, its weaknesses
  {CODE_FILE[side]}
{SOLVE}"""
        types = f"{folder}/types/: the statements of the types as they were when you left the league"
    return f"""# On your own
You are called on your own, outside the league, for one task: there is no match, no other side and no trial tool this time.
What you built up in the league is in {folder}/, to read:
- library/: your library (index.md by type; all.md beside each index lists every entry)
- archive/<type>.md: what you recorded after each match in that type
- {types}
kb/ here is a copy of your own space: use it, and change it if that helps this task; entries may import its modules as
before, and your skills in kb/skills/ are there to be called up as before. inbox/ holds the material of the task. At the time limit you are stopped from outside and what is saved counts.

## What you write
{write_out}
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/. Python 3.12, one core, 4 GB memory, no files,
no network.
"""


def ask(agents, folder, work, task, log_dir, seconds, readable=(), session=None, first=True):
    """One call of an exported agent in its workspace work. Returns the AgentResult. session: an id to go on in one
    conversation over several calls; without one the call keeps nothing. first: the conversation's first call, which
    begins with the context; later ones get only the task."""
    folder, a = pathlib.Path(folder).resolve(), about(folder)
    pathlib.Path(log_dir).mkdir(parents=True, exist_ok=True)
    task = context(folder, a["side"], a["new_types"]) + "\n" + task if first else task
    return agents.call(a["role"], work, task, log_dir, seconds,
                       writable=("outbox", "kb"), readable=[folder, *readable],
                       system=(folder / "prompt.md").read_text(encoding="utf-8"), session=session,
                       skills=pathlib.Path(work) / "kb" / "skills")


def agents_config(folder, max_usd=None):
    """The settings ClaudeAgents needs to call the exported agent; max_usd replaces its spending cap per call."""
    a = about(folder)
    return {a["role"]: a["agent"] | ({"max_usd": max_usd} if max_usd else {}), "prices": a["prices"]}
