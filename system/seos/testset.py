"""E2 on a test set posed after the run (../paper/主张与实验.md, section 2): the problem agent of the last version poses
problems of old types and of new ones; those that pass the checks are frozen, with the run's libraries at that version, into
a library of their own; then the algorithm agents of several versions design for them (E2), and each version's library is
scored on them as it stands (no agent).

  <pose-name>/work/<agent>/<task>/   one posed problem: space/, calls/, answer.json, scores.json (the checks)
  <pose-name>/test_set.csv           the frozen problems, chosen in task order within each group of the settings
  <pose-name>/frozen/                both libraries at the last version, with the test problems (and their types) added
  <e2-name>/                         as Evaluation.e2, with test_set.csv as its problem set
  <lib-name>/library.csv             each version's newest algorithm of the type, and the type's first algorithm, on the fixed instances
"""
import csv
import json
import logging
import shutil

from . import export, ids, lint
from .catalogue import Catalogue
from .classes import REGISTRY
from .evaluation import RUN_FIELDS, Evaluation, parse_agent, read_json, write_csv
from .files import empty_dir, write
from .library import CODE_FILE, SIDES, Library, code_hash
from .loop import draft_bundle, entry_bundle

log = logging.getLogger("seos")
FROZEN = "frozen"
SET_FIELDS = ["tier", "problem", "class", "round", "task", "type_born", "median_gap"]


def old_task(task, cls, title, minutes):
    return f"""# Task {task}: pose a hard problem of {cls}
Pose one problem of the existing type {cls} ({title}) that is as hard as you can make it for strong solvers, through
structure they could exploit, not through size or noise. It goes into a fixed test set on which algorithms from every stage
of the league are compared, so make it a fair, well-made problem of the type, not a trap for one particular algorithm.
It must be new: not a problem of your library, nor the generator of one with other parameters, since the algorithms were
tuned on those. Write it to outbox/problem/; its class must be {cls}. You have {minutes:.0f} minutes.
"""


def new_task(task, structure, existing, minutes):
    return f"""# Task {task}: define a new problem type and pose a problem of it
Define a new problem type, unlike every type of the league so far ({', '.join(existing)}) and not a variant of one of them
under another name, and pose one problem of it that is hard for strong solvers through structure, not through size or noise.
Its structure: {structure}. Its instances must come from a space far too large to compute or store the answers in advance.
It goes into a fixed test set on which algorithms from every stage of the league are compared: your solver.py is the
reference there, so make it as strong as you can. Write it to outbox/problem/. You have {minutes:.0f} minutes.
"""


class TestSet(Evaluation):
    """Evaluation whose final version is the frozen library of a posed test set, once there is one."""

    def __init__(self, run, name, settings, agents, transport, final=None, testset=None):
        super().__init__(run, name, settings, agents, transport, final)
        self.posed = self.root / (testset or name)
        if testset:
            if not (self.posed / FROZEN / "done").exists():
                raise ValueError(f"no frozen test set in {self.posed}: pose it first")
            self.final = FROZEN

    def at(self, version):
        if version != FROZEN:
            return super().at(version)
        if version not in self._at:
            d = self.posed / FROZEN
            lib = {s: Library(d / f"{s}_side/library", s) for s in SIDES}
            self._at[version] = lib, Catalogue(lib["problem"].root)
        return self._at[version]

    def problem_set(self, lib, types):
        with open(self.posed / "test_set.csv", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    # ---------- posing ----------
    def tasks(self, types):
        c, out = self.cfg["pose"], []
        for group in ("old_early", "old_late"):
            for n, cls in enumerate(c[group], 1):
                out.append({"id": f"{group.replace('_', '-')}-{n:02d}", "group": group, "class": cls})
        for n, structure in enumerate(c["new"], 1):
            out.append({"id": f"new-{n:02d}", "group": "new", "structure": structure})
        return out

    def pose(self, agent):
        """agent: the problem agent that poses, normally that of the run's last version."""
        self.kind("pose")
        version = parse_agent(agent)[0]
        folder = self.export(agent, "problem")
        _, types = self.at(version)
        tasks = self.tasks(types)
        existing = sorted(set(REGISTRY) | set(types.own))
        todo = [t for t in tasks if not (self.task_dir(agent, t["id"]) / "answer.json").exists()]
        self.calls([lambda t=t: self._pose_one(folder, self.task_dir(agent, t["id"]), t, types, existing) for t in todo])
        self._check_posed(agent, folder, tasks)
        self._repair(agent, folder, tasks, types, existing)
        self._check_posed(agent, folder, tasks)
        self._freeze(agent, version, folder, tasks)

    def _repair(self, agent, folder, tasks, types, existing):
        """One repair, as in the league, of the problems that failed in a group that has too few: the agent sees its errors."""
        keep, todo = self.cfg["pose"]["keep"], []
        for group in ("old_early", "old_late", "new"):
            mine = [(t, self.task_dir(agent, t["id"])) for t in tasks if t["group"] == group]
            status = {t["id"]: (read_json(d / "scores.json") or {}) for t, d in mine}
            if sum(s.get("status") == "ok" for s in status.values()) >= keep[group]:
                continue
            todo += [(t, d, status[t["id"]].get("errors") or []) for t, d in mine
                     if status[t["id"]].get("status") in ("refused", "check_failed") and not (d / "repaired").exists()]
        minutes = self.cfg["pose"]["repair_minutes"]

        def fix(t, d, errors):
            text = (self._task_text(t, types, existing) + "\n# Repair\nWhat you wrote to outbox/problem/ for this task was not accepted:\n"
                    + "\n".join(f"- {e}" for e in errors) + f"\nFix it in place. You have {minutes:.0f} minutes.\n")
            self.call(folder, d, text, minutes * 60, 2, first=True)
            (d / "scores.json").unlink(missing_ok=True)
            (d / "repaired").touch()
        self.calls([lambda t=t, d=d, e=e: fix(t, d, e) for t, d, e in todo])

    def _pose_one(self, folder, d, t, types, existing):
        empty_dir(d)
        export.workspace(folder, d / "space")
        info = self.call(folder, d, self._task_text(t, types, existing), self.cfg["pose"]["minutes"] * 60, 1)
        write(d / "answer.json", json.dumps(info | {"task": t}))

    def _task_text(self, t, types, existing):
        minutes = self.cfg["pose"]["minutes"]
        return old_task(t["id"], t["class"], types.title(t["class"]), minutes) if t["group"] != "new" else \
            new_task(t["id"], t["structure"], existing, minutes)

    def _check_posed(self, agent, folder, tasks):
        """Local checks, then the contract test on the cluster, of every posed problem not checked yet."""
        ready, done = {}, {}
        for t in tasks:
            d = self.task_dir(agent, t["id"])
            if not (d / "answer.json").exists() or (d / "scores.json").exists():
                continue
            found, done[d] = self._read_problem(folder, d)
            if not found:
                continue
            x, ty, lib = found
            cls, new = x["card"]["class"], "type" in x["card"]
            wrong = (f"the task asked for a problem of {t['class']}, not {cls}" if t["group"] != "new" and (new or cls != t["class"]) else
                     "the task asked for a new type" if t["group"] == "new" and not new else None)
            copy = lib.find_hash(code_hash(*lint.draft_code("problem", x)))
            if wrong or copy:
                done[d] = {"status": "refused", "class": cls, "errors": [wrong or f"a copy of {copy}"]}
                continue
            readme = d / "space/outbox/problem/README.md"
            ready[d] = (x | {"readme": readme.read_text(encoding="utf-8") if readme.exists() else ""}, ty)
        if ready:
            bundles = {d: draft_bundle("problem", x, ty, self.reference_time) for d, (x, ty) in ready.items()}
            res = self.job("posec", {"mode": "check", "seeds": self.seeds[:2],
                                     "entries": [{"key": str(n), "side": "problem"} | b for n, b in enumerate(bundles.values())]})
            checks = res["checks"] if res else {}
            for n, (d, (x, _)) in enumerate(ready.items()):
                check = checks.get(str(n), {"status": "failed", "error": "the check job broke down"})
                done[d] = {"class": x["card"]["class"], "name": x["card"]["name"], "new_type": "type" in x["card"], "check": check,
                           "status": "ok" if check["status"] == "ok" else "check_failed",
                           "errors": [] if check["status"] == "ok" else [check.get("error", "")]}
                if check["status"] == "ok":
                    write(d / "draft.json", json.dumps({k: x[k] for k in ("card", "files", "readme", "modules")} | {"checks": check.get("info", {})}))
        for d, s in done.items():
            write(d / "scores.json", json.dumps(s))

    def _freeze(self, agent, version, folder, tasks):
        """The first problems that passed in each group, up to the settings' numbers, into a copy of the libraries at version."""
        frozen = self.posed / FROZEN
        if (frozen / "done").exists():
            log.info("%s is frozen already", frozen)
            return
        keep, chosen = self.cfg["pose"]["keep"], []
        for group in ("old_early", "old_late", "new"):
            ok = [t for t in tasks if t["group"] == group and (read_json(self.task_dir(agent, t["id"]) / "scores.json") or {}).get("status") == "ok"]
            if len(ok) < keep[group]:
                log.warning("%s: only %d of %d problems passed", group, len(ok), keep[group])
            chosen += ok[:keep[group]]
        src = self.root / "versions" / version
        self.at(version)                                           # extracts the libraries at version
        if frozen.exists():
            shutil.rmtree(frozen)
        for s in SIDES:
            shutil.copytree(src / f"{s}_side/library", frozen / f"{s}_side/library")
        lib = {s: Library(frozen / f"{s}_side/library", s) for s in SIDES}
        types = Catalogue(lib["problem"].root)
        rnd = int(version.split("-")[1]) + 1 if version.startswith("round-") else 0
        born = {c: t["round"] for c, t in types.own.items()}
        rows = []
        for t in chosen:
            x = read_json(self.task_dir(agent, t["id"]) / "draft.json")
            card, files = x["card"], x["files"]
            cls = card["class"]
            if "type" in card:
                types.add(cls, card["type"], files["statement.md"], files["rules.py"], rnd)
                lib["algorithm"].add({"name": "simple-method", "class": cls, "summary": "Simple method that came with the type"},
                                     files["simple.py"], f"# The first algorithm for {cls}\n\nThe simple method that came with the type.\n",
                                     rnd, "seed", None, {})
            pid = lib["problem"].add(card, files[CODE_FILE["problem"]], x["readme"], rnd, "create", None, x["checks"],
                                     files.get("solver.py"), x.get("modules"))
            rows.append({"tier": t["group"], "problem": pid, "class": cls, "round": rnd, "task": t["id"],
                         "type_born": born.get(cls, 0 if cls not in types.own else rnd), "median_gap": ""})
        for s in SIDES:
            lib[s].rebuild_index()
        write_csv(self.posed / "test_set.csv", SET_FIELDS, rows)
        (frozen / "done").touch()
        log.info("froze %d problems in %s", len(rows), frozen)

    # ---------- the libraries as they stand ----------
    def libraries(self, versions):
        """Each version's newest algorithm of each test problem's type (where it has one), and the type's first algorithm,
        on the same fixed instances."""
        self.kind("lib")
        final, types = self.at(self.final)
        fixed = self.problem_set(None, None)
        problems, algorithms, pairs = {}, {}, []
        for p in fixed:
            pid, cls = p["problem"], p["class"]
            problems[pid] = entry_bundle(final["problem"], types, pid, self.reference_time)
            first = self.first(final["algorithm"], cls)
            algorithms[first] = entry_bundle(final["algorithm"], types, first, self.reference_time)
            pairs.append(["first", pid, first])
            for v in versions:
                lib = self.at(parse_agent(v)[0])[0]["algorithm"]
                i = self.newest(lib, cls)
                if i:
                    algorithms[f"{v}/{i}"] = entry_bundle(lib, types, i, self.reference_time)
                    pairs.append([v, pid, f"{v}/{i}"])
        rows = self.match("lib", problems, algorithms, pairs, self.seeds)
        tier = {p["problem"]: p["tier"] for p in fixed}
        write_csv(self.dir / "library.csv", ["version", "tier", "problem", "class", "algorithm", *RUN_FIELDS],
                  [{"version": r["evaluation"], "tier": tier[r["problem"]], "class": ids.class_of(r["problem"]),
                    "algorithm": r["algorithm"].split("/")[-1]} | r for r in rows])
        log.info("library scores: %d runs", len(rows))
