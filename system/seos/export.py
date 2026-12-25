"""One side's agent as it was at a version of a run, in a folder of its own, to be called on its own outside the league.

<folder>/
  prompt.md               its role, from the run's frozen setup/prompts/ at that version
  library/ kb/            its side's library and own space at that version, its skills in kb/skills/
  types/                  the statement and the rules of every type
  agent.yaml              where it comes from (run, version, commit, round, running hours), its model, effort and prices,
                          and the parts of its memory it was exported without

Its memory has three parts: library/, kb/skills/ (the skills, with what it knows of methods) and the rest of kb/ (type
cards and code modules, "notes" for short). An export can leave out any of them, for the ablations of E7; what is left out is an empty folder, and the context of a call does not
mention it.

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
from .skills import PLUGIN
from .store import Store
from .tasks import OWN_TYPES, SOLVE

ROLE = {"problem": "problem_generator", "algorithm": "algorithm_generator"}
OWN = ("library", "kb")
PARTS = ("library", "skills", "notes")


def export(run, version, side, dest, without=()):
    """The agent of one side ("problem" or "algorithm") at a version of the run in folder run, such as round-00050.
    without: parts of its memory (PARTS) it is exported without."""
    if set(without) - set(PARTS):
        raise ValueError(f"unknown parts of memory {sorted(set(without) - set(PARTS))}; the parts are {', '.join(PARTS)}")
    store, dest = Store(run), pathlib.Path(dest)
    commit = store.commit_of(version)
    with tempfile.TemporaryDirectory() as tmp:
        at = pathlib.Path(tmp)
        store.extract(version, at, [f"{side}_side", "problem_side/library", "system/setup", "system/state.json"])
        empty_dir(dest)
        for d in OWN:
            src = at / f"{side}_side" / d
            shutil.copytree(src, dest / d) if src.is_dir() and d not in without else (dest / d).mkdir()
        kb = dest / "kb"
        if "skills" in without:
            shutil.rmtree(kb / "skills", ignore_errors=True)
        if "notes" in without:
            for p in kb.iterdir():
                if p.name != "skills":
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
        shutil.copy(at / "system/setup/prompts" / f"{ROLE[side]}.md", dest / "prompt.md")
        Catalogue(at / "problem_side/library").export(dest / "types")
        cfg = yaml.safe_load((at / "system/setup/config.yaml").read_text(encoding="utf-8"))
        state = json.loads((at / "system/state.json").read_text(encoding="utf-8"))
    write_yaml(dest / "agent.yaml", {"run": store.path.name, "version": version, "commit": commit, "side": side, "role": ROLE[side],
                                     "round": state["round"], "hours": round(state["elapsed_s"] / 3600, 2),
                                     "new_types": cfg.get("new_types", True), "agent": cfg["agents"][ROLE[side]],
                                     "prices": cfg["agents"].get("prices") or {}, "without": [p for p in PARTS if p in without]})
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


def context(folder, side, new_types=True, without=()):
    """What every task of an exported agent begins with: where its experience is and how to hand in an answer. Parts of
    its memory it was exported without are not mentioned."""
    folder = pathlib.Path(folder).resolve().as_posix()
    if side == "problem":
        write_out = f"""outbox/problem/ with
  card.yaml     name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters)
  README.md     the idea, why it is hard, its limits
  generator.py  generate(seed) -> instance
  solver.py     your best solver for it, which runs long to give the reference; without one, your last one of the type is used
{OWN_TYPES if new_types else ""}"""
    else:
        write_out = f"""outbox/algorithm/ with
  card.yaml     name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters)
  README.md     the idea, what it works well on, its weaknesses
  {CODE_FILE[side]}
{SOLVE}"""
    kept = [line for part, line in (("library", "- library/: your library (index.md)"),) if part not in without]
    kb = {(): "kb/ here is a copy of your own space: use it, and change it if that helps this task; entries may import its modules as\n"
              "before, and your skills in kb/skills/ are there to be called up as before.",
          ("skills",): "kb/ here is a copy of your own space: use it, and change it if that helps this task; entries may import its\n"
                       "modules as before.",
          ("notes",): "kb/ here holds a copy of your skills, in kb/skills/: they are there to be called up as before.",
          ("notes", "skills"): "kb/ here is yours to use for this task."}[tuple(p for p in ("notes", "skills") if p in without)]
    guide = " Begin with kb/guide.md, what you know across types." if (pathlib.Path(folder) / "kb/guide.md").is_file() else ""
    return f"""# On your own
You are called on your own, outside the league, for one task: there is no match, no other side and no trial tool this time.
What there is of your time in the league is in {folder}/, to read:
{chr(10).join([*kept, "- types/: the statement and the rules of every type, as they were when you left the league"])}
{kb}{guide} inbox/ holds the material of the task. At the time limit you are stopped from outside and what is saved counts.

## What you write
{write_out}
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/. Python 3.12, one core, 4 GB memory, no files,
no network.
"""


def ask(agents, folder, work, task, log_dir, seconds, readable=(), session=None, first=True, model=None):
    """One call of an exported agent in its workspace work. Returns the AgentResult. session: an id to go on in one
    conversation over several calls; without one the call keeps nothing. first: the conversation's first call, which
    begins with the context; later ones get only the task. model: another model than the run's, for E8."""
    folder, a = pathlib.Path(folder).resolve(), about(folder)
    pathlib.Path(log_dir).mkdir(parents=True, exist_ok=True)
    task = context(folder, a["side"], a["new_types"], a.get("without", ())) + "\n" + task if first else task
    return agents.call(a["role"], work, task, log_dir, seconds,
                       writable=("outbox", "kb"), readable=[folder, *readable],
                       system=(folder / "prompt.md").read_text(encoding="utf-8"), session=session,
                       skills=pathlib.Path(work) / "kb" / "skills", model=model)


def skills_called(transcript):
    """The skills a call called up, in order, as its transcript shows them (the Skill tool, kb:<name>)."""
    found = []
    try:
        lines = pathlib.Path(transcript).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") != "assistant" or not isinstance(d.get("message"), dict):
            continue
        for c in d["message"].get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Skill" and isinstance(c.get("input"), dict):
                name = c["input"].get("skill") or c["input"].get("command")
                if isinstance(name, str) and name:
                    found.append(name.removeprefix("/").removeprefix(f"{PLUGIN}:"))
    return found


def agents_config(folder, max_usd=None):
    """The settings ClaudeAgents needs to call the exported agent; max_usd replaces its spending cap per call."""
    a = about(folder)
    return {a["role"]: a["agent"] | ({"max_usd": max_usd} if max_usd else {}), "prices": a["prices"]}
