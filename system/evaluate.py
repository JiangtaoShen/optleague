"""Agents of a run's snapshots, exported and evaluated on their own (../reports/评估方案v4.md E1 and E2; ../paper/主张与实验.md E7, E8).

  python evaluate.py RUN export VERSION problem|algorithm [DEST] [--memory M]   one side's agent at a version, in a folder of its own
  python evaluate.py ask FOLDER TASK.md WORK [--inbox DIR] [--model X]         one call of an exported agent; its answer is in WORK/outbox/
  python evaluate.py RUN e1 [--versions V ...] [--memory M ...] [--models X ...] [--name e1]   the problem agents pose the same problems
  python evaluate.py RUN e2 [--versions V ...] [--memory M ...] [--models X ...] [--name e2]   the algorithm agents solve the same problems
  python evaluate.py RUN pose --versions V --name T --config C   the problem agent of V poses a test set, frozen in
                                                             evaluations/T/; C has a pose section (config/evaluation_demo.yaml)
  python evaluate.py RUN e2 --testset T ...                  E2 on that test set instead of problems of the run
  python evaluate.py RUN lib --testset T --versions V ...    each version's library on the test set as it stands, no agent

Versions are tags of runs/RUN/history.git: round 0, every tenth round and the last one by default. Every version is evaluated with every memory variant
(config/evaluation.yaml, full by default: E7 leaves out parts of the memory) and on every model (the run's by default: E8
gives the memory to another model). --final (default: the last round) fixes the libraries that score. Results:
runs/RUN/evaluations/NAME/*.csv, with the agents of every command under that name. The same command continues an
evaluation that stopped.
"""
import argparse
import logging
import pathlib
import shutil
import sys

import yaml

import run as league
from seos import children, export
from seos.agents import ClaudeAgents
from seos.evaluation import Evaluation, agent_name
from seos.testset import TestSet
from seos.store import Store
from seos.transport import Local, Slurm

ROOT = pathlib.Path(__file__).resolve().parent
log = logging.getLogger("seos")


def default_versions(tags, every=10):
    """round-00000, every tenth round and the last round: the versions of a run that are compared by default."""
    rounds = sorted(v for v in tags if v.startswith("round-"))
    return sorted({v for v in rounds if int(v[6:]) % every == 0} | set(rounds[-1:]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("first", help="RUN, or ask")
    ap.add_argument("what", help="export, e1 or e2; for ask, the exported FOLDER")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--versions", nargs="+")
    ap.add_argument("--memory", nargs="+", default=["full"], help="memory variants of config/evaluation.yaml")
    ap.add_argument("--models", nargs="+", help="other models than the run's")
    ap.add_argument("--model", help="ask: another model than the agent's")
    ap.add_argument("--final")
    ap.add_argument("--name")
    ap.add_argument("--testset", help="e2, lib: the name of a posed and frozen test set")
    ap.add_argument("--config", default=ROOT / "config" / "evaluation.yaml")
    ap.add_argument("--inbox", help="ask: a folder whose files become the call's inbox/")
    ap.add_argument("--minutes", type=float, default=15, help="ask: time limit of the call")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if a.first == "ask":
        if len(a.rest) != 2:
            sys.exit("ask FOLDER TASK.md WORK")
        folder, work = pathlib.Path(a.what), pathlib.Path(a.rest[1])
        export.workspace(folder, work)
        if a.inbox:
            shutil.copytree(a.inbox, work / "inbox", dirs_exist_ok=True)
        children.end_with_me()
        res = export.ask(ClaudeAgents(export.agents_config(folder), folder), folder, work, pathlib.Path(a.rest[0]).read_text(encoding="utf-8"),
                         work.with_name(work.name + "_call"), a.minutes * 60, model=a.model)
        print(f"{res.status}, {res.seconds:.0f} s, ${res.usd:.2f} {res.error}")
        return
    store = Store(ROOT / "runs" / a.first)
    if not store.exists():
        sys.exit(f"there is no run {a.first}")
    if a.what not in ("export", "e1", "e2", "pose", "lib"):
        sys.exit(f"unknown command {a.what}")
    settings = yaml.safe_load(pathlib.Path(a.config).read_text(encoding="utf-8"))
    if a.what == "pose" and "pose" not in settings:
        sys.exit(f"{a.config} has no pose section, which lists the types of the run to pose for: "
                 "see config/evaluation_demo.yaml, and give --config")
    unknown = set(a.memory) - set(settings["memory"])
    if unknown:
        sys.exit(f"unknown memory variants {' '.join(sorted(unknown))}; config/evaluation.yaml has {' '.join(settings['memory'])}")
    if a.what == "export":
        if len(a.rest) not in (2, 3) or a.rest[1] not in export.ROLE or len(a.memory) != 1:
            sys.exit("RUN export VERSION problem|algorithm [DEST] [--memory M]")
        version, side, memory = *a.rest[:2], a.memory[0]
        dest = pathlib.Path(a.rest[2]) if len(a.rest) == 3 else \
            store.path / "evaluations" / "exports" / (f"{version}-{side}" + ("" if memory == "full" else f"+{memory}"))
        print(export.export(store.path, version, side, dest, settings["memory"][memory]))
        return
    name = a.name or a.what
    (store.path / "evaluations" / name).mkdir(parents=True, exist_ok=True)
    lock = league.hold(store.path / "evaluations" / name / "lock")
    children.end_with_me()
    logging.getLogger().addHandler(logging.FileHandler(store.path / "evaluations" / name / "evaluation.log", encoding="utf-8"))
    cfg = store.settings()
    roles = {"pose" if a.what == "pose" else "e1": "problem_generator", "e2": "algorithm_generator"}
    agents = ClaudeAgents({role: cfg["agents"][role] | {"max_usd": settings[e]["max_usd"]} for e, role in roles.items()}
                          | {"prices": cfg["agents"].get("prices") or {}}, store.setup / "prompts")
    transport = Slurm(f"{a.first}-eval-{name}", cfg["hpc"]) if cfg["backend"] == "slurm" else Local()
    transport.prepare()
    transport.ready()
    versions = a.versions or default_versions(store.versions())
    named = [agent_name(v, m, x) for v in versions for m in a.memory for x in a.models or [None]]
    if a.what == "lib" and not a.testset:
        sys.exit("lib needs --testset")
    if a.what in ("pose", "lib") or a.testset:
        ev = TestSet(store.path, name, settings, agents, transport, a.final, a.testset)
    else:
        ev = Evaluation(store.path, name, settings, agents, transport, a.final)
    log.info("%s of %s: agents %s, scored with the libraries of %s", name, a.first, " ".join(named), ev.final)
    if a.what == "pose":
        if len(named) != 1:
            sys.exit("pose takes one version, that of the agent that poses")
        ev.pose(named[0])
    else:
        getattr(ev, {"lib": "libraries"}.get(a.what, a.what))(named)
    lock.close()


if __name__ == "__main__":
    main()
