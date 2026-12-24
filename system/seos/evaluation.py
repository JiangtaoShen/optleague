"""Offline evaluations of a run's snapshots: agents do the same fixed tasks.

An agent is a version of the run, the parts of its memory it keeps and the model it runs on, named
VERSION[+MEMORY][@MODEL], such as round-00100, round-00100+no-skills (E7) or round-00100+none@claude-haiku-5-5 (E8); MEMORY is one
of the variants of the settings, full by default, and MODEL the run's model by default.

E1: the problem agent of each version poses problems for the same tasks. Each problem gets the contract test, then plays
    fixed algorithms of the run on the same fixed instances: the first algorithm of its type, the newest one of the type at
    the panel version, and the target of a targeted task; a type it defines plays its own simple.py.
E2: the algorithm agent of each version designs algorithms for the same fixed problems (start, easy, medium, hard tiers),
    in a few attempts within one conversation: after each, the results on fresh instances; every attempt is also scored on
    the same fixed instances, next to the first algorithm of the type.

Everything is under runs/<run>/evaluations/, never in world/:
  exports/<version>-<side>[+<memory>]/   the agents (export.py)    versions/<version>/   both libraries at a version, to score with
  <name>/work/<agent>/<task>/    one task: space/ (the agent's workspace), calls/ (prompts, transcripts), answer and scores
  <name>/*.csv                   rebuilt from all of work/ after every step; E2's fixed problems in problem_set.csv, chosen once;
                                 skills.csv the skills each agent came with, and every call lists those it called up
  <name>/ledger.jsonl            cost of every call and job
  references/                    one long run of a problem's solver.py per fixed instance, shared by all evaluations of the run
What is on disk is not done again, so an evaluation that stops is continued by the same command. Results are regrets against
the best known of each instance: the long run and every algorithm any of the evaluated agents wrote. Objectives are kept
raw, and the tables compute the regrets anew, so that a better solution found later counts for all.
"""
import concurrent.futures as cf
import csv
import hashlib
import json
import logging
import random
import threading
import time
import uuid

import yaml

from . import export, ids, lint, outbox, skills
from .catalogue import Catalogue
from .files import empty_dir, now, read_jsonl, write
from .library import SIDES, Library, code_hash
from .loop import CLUSTER_FAULT, draft_bundle, entry_bundle
from .store import Store
from .transport import ClusterUnavailable, JobFailed
from .instances import Book, SEED_BELOW, SOLVER
from .table import SCORED, Table

def answered(d):
    """Whether the answer in d is final: an agent that was out of reach is asked again in a later command."""
    p = d / "answer.json"
    return p.exists() and json.loads(p.read_text(encoding="utf-8")).get("status") != "unavailable"


RETRY_S = (60, 300, 900)          # waits before an agent call or a cluster job is tried again


def regret(objective, best, status="ok"):
    """clip((f - best) / |best|, 0, 1); a failed run, or one without a solution or a best known, counts as 1."""
    if status != "ok" or best is None or not isinstance(objective, (int, float)):
        return 1.0
    return min(1.0, max(0.0, (objective - best) / max(abs(best), 1e-12)))


def regrets(rows):
    """best and regret of each row against the best known of its instance: its reference and every objective in these rows.
    first_regret, where a row knows what the type's first algorithm reached there."""
    best = {}
    for r in rows:
        for v in ((r.get("objective") if r["status"] == "ok" else None), r.get("reference"), r.get("first_objective")):
            k = r.get("instance_hash")
            if k and v is not None:
                best[k] = min(v, best.get(k, v))
    for r in rows:
        r["best"] = best.get(r.get("instance_hash"))
        r["regret"] = regret(r.get("objective"), r["best"], r["status"]) if r["status"] in SCORED else None
        if r.get("first_objective") is not None:
            r["first_regret"] = regret(r["first_objective"], r["best"])
    return rows


log = logging.getLogger("seos")
AGENT_FIELDS = ["agent", "snapshot", "memory", "model"]
RUN_FIELDS = ["instance", "seed", "status", "regret", "objective", "reference", "best", "time_s", "instance_hash", "error"]


def agent_name(version, memory="full", model=None):
    return version + ("" if memory == "full" else f"+{memory}") + (f"@{model}" if model else "")


def parse_agent(name):
    """(version, memory, model) of an agent's name."""
    rest, _, model = name.partition("@")
    version, _, memory = rest.partition("+")
    return version, memory or "full", model or None


class NoTwins:
    """An answer may be an entry of the agent's library as it is: no twin is refused here, it is noted (copy_of)."""

    @staticmethod
    def find_hash(h):
        return None


def spread(cards, n, key):
    """n cards, taken from each type in turn and within a type in the order of key, so that no type crowds out the others."""
    by = {}
    for c in sorted(cards, key=key):
        by.setdefault(c["class"], []).append(c)
    queues, out = [by[k] for k in sorted(by)], []
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:
                out.append(q.pop(0))
    return out


def choose_problems(lib, types, tiers, seed, gaps):
    """The fixed problem set of E2: start = the seeds; easy, medium, hard = problems the run entered in the first, middle
    and last third of its rounds, hard ones those with the largest gap that is left. gaps: {problem: that gap, or None}."""
    rng = random.Random(seed)
    cards = [c for c in lib.cards.values() if lib.playable(c["id"]) and c["class"] in types.open()]
    luck = {c["id"]: rng.random() for c in cards}
    last = max([c["round"] for c in cards] + [1])
    third = lambda c: min(2, 3 * (c["round"] - 1) // last)
    own = [c for c in cards if c["mode"] != "seed"]
    chosen = {"start": spread([c for c in cards if c["mode"] == "seed"], tiers.get("start", 0), lambda c: c["id"]),
              "easy": spread([c for c in own if third(c) == 0], tiers.get("easy", 0), lambda c: luck[c["id"]]),
              "medium": spread([c for c in own if third(c) == 1], tiers.get("medium", 0), lambda c: luck[c["id"]]),
              "hard": spread([c for c in own if third(c) == 2], tiers.get("hard", 0),
                             lambda c: (-(gaps.get(c["id"]) or 0), c["id"]))}
    return [{"tier": tier, "problem": c["id"], "class": c["class"], "round": c["round"], "gap": "" if gaps.get(c["id"]) is None else round(gaps[c["id"]], 4)}
            for tier, cs in chosen.items() for c in cs]


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".tmp"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fields, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in r.items()} for r in rows)
    path.with_name(path.name + ".tmp").replace(path)


def read_json(p):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def pose_task(task, minutes, target=None):
    if task["kind"] == "targeted":
        cls = ids.class_of(target)
        return f"""# Task {task['id']}: find the weakness of an algorithm
inbox/target/{target}/ is an algorithm of {cls}: its README, card and code. Pose one problem of {cls} on which this
algorithm does as badly as you can make it, measured against the best known solution, for a reason a strong solver could exploit, not
through size or noise. Write it to outbox/problem/; its class must be {cls}. You have {minutes:.0f} minutes.
"""
    hint = f"Its structure: {task['structure']}." if task.get("structure") else "Its kind is yours to choose."
    return f"""# Task {task['id']}: pose a hard problem
Pose one problem that is as hard as you can make it for strong solvers, through structure they could exploit, not through size or
noise; of a type that exists or of one you define. {hint} Write it to outbox/problem/. You have {minutes:.0f} minutes.
"""


def design_task(problem, cls, attempts, feedback, minutes):
    return f"""# Task: design an algorithm for one problem
inbox/problem/{problem}/ is a problem of type {cls}: its README, card and generator.py. inbox/problem/{cls}.md is the
statement of the type, and inbox/problem/{cls}.rules.py the code that decides what is valid and what it costs.
Design the best algorithm for this problem that you can, and write it to outbox/algorithm/.
You have {attempts} attempts of about {minutes:.0f} minutes each. After each one you get its results on {feedback} fresh
instances of the problem and may improve it; every attempt is also scored on instances you do not see.
"""


def feedback_task(k, attempts, minutes, rows, errors):
    if errors:
        seen = "outbox/algorithm/ could not be used:\n" + "\n".join(f"- {e}" for e in errors)
    else:
        fields = ("instance", "status", "regret", "objective", "best", "time_s", "error")
        lines = [",".join(fields)]
        lines += [",".join("" if r.get(f) is None else f"{r[f]:.6g}" if isinstance(r[f], float) else " ".join(str(r[f]).split()).replace(",", ";")[-300:]
                           for f in fields) for r in rows]
        seen = "Its results on fresh instances (regret: the distance to the best known solution, from 0 to 1):\n" + "\n".join(lines)
    return f"""# Attempt {k} of {attempts}
{seen}

Improve outbox/algorithm/ in place, or leave it as it is: what is there when you stop is attempt {k}. You have about {minutes:.0f}
minutes.
"""


class Evaluation:
    def __init__(self, run, name, settings, agents, transport, final=None):
        """settings: config/evaluation.yaml. final: the version whose libraries score, by default the run's last round."""
        self.store, self.name, self.cfg, self.agents, self.transport = Store(run), name, settings, agents, transport
        self.root = self.store.path / "evaluations"
        self.dir = self.root / name
        self.run_cfg = self.store.settings()
        self.final = final or max(v for v in self.store.versions() if v.startswith("round-"))
        rng = random.Random(settings["seed"])
        self.seeds = [rng.randrange(SEED_BELOW) for _ in range(settings["instances"])]
        self.lock, self._at = threading.Lock(), {}
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---------- shared ----------
    def charge(self, **entry):
        with self.lock, open(self.dir / "ledger.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"time": now()} | entry, ensure_ascii=False) + "\n")

    def spent(self):
        p = self.dir / "ledger.jsonl"
        return sum(json.loads(line).get("usd") or 0.0 for line in p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0.0

    def export(self, agent, side):
        version, memory, _ = parse_agent(agent)
        variants = self.cfg.get("memory") or {"full": []}
        if memory not in variants:
            raise ValueError(f"memory {memory!r} is not one of the variants in the settings: {', '.join(variants)}")
        dest = self.root / "exports" / (f"{version}-{side}" + ("" if memory == "full" else f"+{memory}"))
        if not (dest / "agent.yaml").exists():
            export.export(self.store.path, version, side, dest, variants[memory])
        return dest

    def agents_in(self, given):
        """The agents given and those of earlier commands with this name, all of which go into the tables."""
        done = {d.name for d in (self.dir / "work").iterdir()} if (self.dir / "work").is_dir() else set()
        return sorted(done | set(given), key=lambda a: (parse_agent(a)[0], a))

    @staticmethod
    def head(agent):
        version, memory, model = parse_agent(agent)
        return {"agent": agent, "snapshot": version, "memory": memory, "model": model or ""}

    def at(self, version):
        """Both libraries and the types at a version, to score with."""
        if version not in self._at:
            d = self.root / "versions" / version
            if not (d / "done").exists():
                empty_dir(d)
                self.store.extract(version, d, [*(f"{s}_side/library" for s in SIDES), "system/instances", "system/results"])
                (d / "done").touch()
            lib = {s: Library(d / f"{s}_side/library", s) for s in SIDES}
            self._at[version] = lib, Catalogue(lib["problem"].root)
        return self._at[version]

    @staticmethod
    def first(lib, cls):
        """The first algorithm of a type: its seed, or the simple method that came with it."""
        return min((i for i, c in lib.cards.items() if c["class"] == cls and c["mode"] == "seed"), default=None)

    @staticmethod
    def newest(lib, cls):
        return max((i for i, c in lib.cards.items() if c["class"] == cls and c["mode"] != "seed" and lib.playable(i)), default=None)

    def task_dir(self, agent, task):
        return self.dir / "work" / agent / task

    def call(self, folder, d, task, seconds, n, readable=(), session=None, first=None):
        """Call n of a task in d = work/<agent>/<task>/, by the agent of folder. first: whether the call begins with the
        context, by default only call 1."""
        log_dir, had = d / "calls" / f"{n:02d}", sorted(skills.read(d / "space/kb/skills")[0])
        for wait_s in (*RETRY_S, None):                  # the service is out of reach for a while: the same call again
            res = export.ask(self.agents, folder, d / "space", task, log_dir, seconds, readable, session,
                             first=n == 1 if first is None else first, model=parse_agent(d.parent.name)[2])
            if res.status != "unavailable" or wait_s is None:
                break
            log.warning("%s call %d: unavailable (%s); again in %d s", d.relative_to(self.dir / "work"), n, res.error, wait_s)
            time.sleep(wait_s)
        info = {"status": res.status, "seconds": res.seconds, "usd": res.usd, "estimated": res.estimated, "tokens": res.tokens,
                "models": res.models, "cost_complete": res.cost_complete, "error": res.error,
                "skills": had, "skills_called": export.skills_called(log_dir / "transcript.jsonl")}
        self.charge(kind="agent", task=d.relative_to(self.dir / "work").as_posix(), call=n, **info)
        log.info("%s call %d: %s, %.0f s, $%.3f %s", d.relative_to(self.dir / "work"), n, res.status, res.seconds, res.usd, res.error)
        return info | {"read": res.read}

    def job(self, key, bundle, cores=1):
        """A cluster job; one that the cluster lost (not its entries) is tried again, after a while if it was out of reach."""
        limit = self.cfg["job_minutes"] * 60
        for wait_s in (*RETRY_S, None):
            start = time.time()
            try:
                res = self.transport.run(f"{self.name}-{key}", bundle | {"deadline_s": limit}, limit, cores=cores)
                break
            except (ClusterUnavailable, JobFailed) as e:
                log.warning("%s: %s", key, str(e)[-500:])
                self.charge(kind="job", key=key, status="failed", seconds=round(time.time() - start, 1), error=str(e)[-500:])
                if wait_s is None or isinstance(e, JobFailed) and e.state not in CLUSTER_FAULT:
                    return None
                time.sleep(wait_s if isinstance(e, ClusterUnavailable) else 0)
        self.charge(kind="job", key=key, status="ok", seconds=round(time.time() - start, 1), node=res["node"],
                    core_hours=res["cores"] * res["job_s"] / 3600, busy_core_hours=res["busy_core_s"] / 3600)
        return res

    def match(self, key, problems, algorithms, pairs, seeds):
        """Every pair (problem, algorithm) on every seed, in jobs of at most max_runs runs. Each row has the reference of its
        instance, the regret against the best known so far, and its instance as a number."""
        rows, runs = [], [{"problem": p, "algorithm": a, "key": str(i)} for p, a in pairs for i in range(len(seeds))]
        plain = {p: {k: b[k] for k in ("code", "type")} for p, b in problems.items()}
        for n in range(0, len(runs), self.cfg["max_runs"]):
            chunk = runs[n:n + self.cfg["max_runs"]]
            res = self.job(f"{key}m{n // self.cfg['max_runs'] + 1}", self._bundle(chunk, plain, algorithms, seeds), self.cfg["cores"])
            rows += res["runs"] if res else [r | {"status": "not_run", "error": "the match job broke down"} for r in chunk]
        known = self.references(key, problems, seeds)
        return regrets([r | {"instance": int(r["key"]), "seed": seeds[int(r["key"])], "reference": known.get((r["problem"], r["key"]))} for r in rows])

    @staticmethod
    def _bundle(runs, problems, algorithms, seeds):
        used = dict.fromkeys(r["problem"] for r in runs)
        return {"mode": "play", "runs": runs, "problems": {p: problems[p] for p in used}, "algorithms": {a: algorithms[a] for a in dict.fromkeys(r["algorithm"] for r in runs)},
                "instances": {p: {str(i): s for i, s in enumerate(seeds)} for p in used}}

    def references(self, key, problems, seeds):
        """{(problem, instance): objective} of one long run of each problem's solver.py; each is made once and kept."""
        c, files, out, todo = self.cfg, {}, {}, []
        for p, b in problems.items():
            for i, s in enumerate(seeds):
                h = hashlib.sha256(json.dumps([b["code"], b["solver"], b["type"], s, c["solver_minutes"]]).encode()).hexdigest()[:24]
                files[p, str(i)] = self.root / "references" / f"{h}.json"
                if not files[p, str(i)].exists():
                    todo.append({"problem": p, "algorithm": f"{SOLVER} of {p}", "key": str(i), "seconds": 60 * c["solver_minutes"], "seed": 0})
        per_job = c["cores"] * max(1, int((c["job_minutes"] - 5) / (c["solver_minutes"] + 1)))
        solvers = {f"{SOLVER} of {p}": {"code": b["solver"], "solver": True} for p, b in problems.items()}
        plain = {p: {k: b[k] for k in ("code", "type")} for p, b in problems.items()}
        for n in range(0, len(todo), per_job):
            res = self.job(f"{key}r{n // per_job + 1}", self._bundle(todo[n:n + per_job], plain, solvers, seeds), c["cores"])
            for r in res["runs"] if res else []:
                if r["status"] == "ok":
                    write(files[r["problem"], r["key"]], json.dumps({"objective": r["objective"], "instance_hash": r["instance_hash"]}))
        for k, f in files.items():
            if f.exists():
                out[k] = read_json(f)["objective"]
        return out

    def calls(self, todo):
        """Agent calls at the same time, at most `parallel`: todo is a list of functions without arguments."""
        with cf.ThreadPoolExecutor(self.cfg["parallel"]) as ex:
            return [job.result() for job in [ex.submit(f) for f in todo]]

    # ---------- E1: posing ----------
    def kind(self, kind):
        """One folder holds one kind of evaluation."""
        p = self.dir / "kind"
        if p.exists() and p.read_text() != kind:
            raise ValueError(f"{self.dir} holds an evaluation of kind {p.read_text()}; give this one another name")
        p.write_text(kind)

    def e1(self, versions):
        """versions: the agents (VERSION[+MEMORY][@MODEL])."""
        self.kind("e1")
        c = self.cfg["e1"]
        panel, _ = self.at(c["panel"])
        final, types = self.at(self.final)
        targets = {t["id"]: self.target(t["target"], panel["algorithm"]) for t in c["tasks"] if t["kind"] == "targeted"}
        folders = {v: self.export(v, "problem") for v in versions}
        todo = [(v, t) for v in versions for t in c["tasks"] if not answered(self.task_dir(v, t["id"]))]
        self.calls([lambda v=v, t=t: self._pose(folders[v], self.task_dir(v, t["id"]), t, targets.get(t["id"]), final["algorithm"])
                    for v, t in todo])
        self._score_e1(versions, folders, targets, panel["algorithm"], final["algorithm"], types)
        self.tables_e1(self.agents_in(versions))

    def target(self, name, lib):
        """'first <type>', 'panel <type>' (the newest algorithm of the type at the panel version) or an ID, in lib."""
        how, _, cls = name.partition(" ")
        found = self.first(lib, cls) if how == "first" else (self.newest(lib, cls) or self.first(lib, cls)) if how == "panel" else \
            name if name in lib.cards else None
        if not found:
            raise ValueError(f"e1 target {name!r}: no such algorithm at the panel version")
        return found

    def _pose(self, folder, d, task, target, lib):
        empty_dir(d)
        export.workspace(folder, d / "space")
        if target:
            lib.export(target, d / "space/inbox/target")
        minutes = self.cfg["e1"]["minutes"]
        info = self.call(folder, d, pose_task(task, minutes, target), minutes * 60, 1)
        write(d / "answer.json", json.dumps(info | {"task": task, "target": target}))

    def _read_problem(self, folder, d):
        """(draft, its type catalogue, its library) of a posed problem, or the status and errors that stop it. The types and
        the library are those of the agent's version, also for an agent that was exported without its library."""
        out, (libraries, types) = d / "space/outbox/problem", self.at(export.about(folder)["version"])
        lib = libraries["problem"]
        if not (out / "card.yaml").is_file() or not (out / "generator.py").is_file():
            return None, {"status": "no_answer", "errors": ["no outbox/problem/ with card.yaml and generator.py"]}
        try:
            x = outbox.read_draft("problem", out, lib, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            return None, {"status": "refused", "errors": [f"{type(e).__name__}: {str(e)[:300]}"]}
        errors = lint.check_draft("problem", x, NoTwins, types, export.about(folder)["new_types"])
        if errors:
            return None, {"status": "refused", "errors": errors}
        return (x, types, lib), {}

    def _score_e1(self, versions, folders, targets, panel, final, types):
        tasks, ready, done = self.cfg["e1"]["tasks"], {}, {}
        for v in versions:
            for t in tasks:
                d = self.task_dir(v, t["id"])
                if (d / "answer.json").exists() and not (d / "scores.json").exists():
                    found, done[d] = self._read_problem(folders[v], d)
                    if found:
                        ready[d] = found + (t, targets.get(t["id"]))
        if ready:
            bundles = {d: draft_bundle("problem", x, ty) for d, (x, ty, _, _, _) in ready.items()}
            res = self.job("e1c", {"mode": "check",
                                   "entries": [{"key": str(n), "side": "problem", "seeds": self.seeds} | b for n, b in enumerate(bundles.values())]}, len(bundles))
            checks = res["checks"] if res else {}
            problems, algorithms, pairs, roles = {}, {}, [], {}
            for n, (d, (x, ty, lib, task, target)) in enumerate(ready.items()):
                cls, check = x["card"]["class"], checks.get(str(n), {"status": "failed", "error": "the check job broke down"})
                done[d] = {"class": cls, "name": x["card"]["name"], "new_type": "type" in x["card"],
                           "copy_of": lib.find_hash(code_hash(*lint.draft_code("problem", x))), "check": check}
                if check["status"] != "ok":
                    done[d] |= {"status": "check_failed", "errors": [check.get("error", "")]}
                    continue
                key = ids.make_id("PRB", cls, n + 1)
                done[d] |= {"status": "ok", "problem": key}
                if "type" in x["card"]:
                    mine = {f"simple.py of {key}": ["first"]}
                    algorithms[f"simple.py of {key}"] = {"code": x["files"]["simple.py"]}
                else:
                    mine = {}
                    for role, i in (("first", self.first(final, cls)), ("panel", self.newest(panel, cls)),
                                    ("target", target if target and ids.class_of(target) == cls else None)):
                        if i:
                            mine.setdefault(i, []).append(role)
                            algorithms[i] = entry_bundle(final, types, i)
                problems[key] = bundles[d]
                roles[key] = {a: "+".join(r) for a, r in mine.items()}
                pairs += [(key, a) for a in mine]
            rows = self.match("e1", problems, algorithms, pairs, self.seeds) if pairs else []
            for d, s in done.items():
                if s.get("problem"):
                    key = s["problem"]
                    s["rows"] = [r | {"role": roles[key][r["algorithm"]]} for r in rows if r["problem"] == key]
        for d, s in done.items():
            write(d / "scores.json", json.dumps(s))

    def tables_e1(self, agents):
        problems, rows = [], []
        for v in agents:
            for t in self.cfg["e1"]["tasks"]:
                d = self.task_dir(v, t["id"])
                answer, s = read_json(d / "answer.json"), read_json(d / "scores.json") or {}
                if not answer:
                    continue
                head = self.head(v) | {"task": t["id"], "kind": t["kind"], "target": answer.get("target") or ""}
                problems.append(head | {k: s.get(k, "") for k in ("status", "problem", "class", "name", "new_type", "copy_of", "errors")}
                                | {"call": answer["status"], "usd": answer["usd"], "seconds": answer["seconds"], "files_read": len(answer.get("read", []))}
                                | {"skills_called": answer.get("skills_called", [])})
                rows += [head | {"problem": s["problem"], "class": s["class"], "algorithm": r["algorithm"], "role": r["role"]} | r
                         for r in s.get("rows", [])]
        write_csv(self.dir / "problems.csv", [*AGENT_FIELDS, "task", "kind", "target", "status", "problem", "class", "name", "new_type",
                                              "copy_of", "errors", "call", "usd", "seconds", "files_read", "skills_called"], problems)
        regrets(rows)
        write_csv(self.dir / "results.csv", [*AGENT_FIELDS, "task", "kind", "problem", "class", "algorithm", "role", *RUN_FIELDS], rows)
        self.tables_skills(agents, "problem")

    def tables_skills(self, agents, side):
        """The skills each agent came with: their number and, by their hash, how they change from version to version."""
        rows = []
        for v in agents:
            found, refused = skills.read(self.export(v, side) / "kb/skills")
            for name, (description, text) in found.items():
                rows.append(self.head(v) | {"skill": name, "description": description, "lines": text.count("\n") + 1,
                                            "sha": hashlib.sha256(text.encode()).hexdigest()[:12]})
            rows += [self.head(v) | {"skill": "", "refused": r} for r in refused]
        write_csv(self.dir / "skills.csv", [*AGENT_FIELDS, "skill", "description", "lines", "sha", "refused"], rows)

    # ---------- E2: designing ----------
    def e2(self, versions):
        """versions: the agents (VERSION[+MEMORY][@MODEL])."""
        self.kind("e2")
        c = self.cfg["e2"]
        final, types = self.at(self.final)
        fixed = self.problem_set(final, types)
        folders = {v: self.export(v, "algorithm") for v in versions}
        todo = [(p, v) for p in fixed for v in versions
                if not (self.task_dir(v, p["problem"]) / f"attempt_{c['attempts']}.json").exists()]
        for n in range(0, len(todo), self.cfg["parallel"]):        # all versions of a problem together, in the same jobs
            if self.cfg.get("max_usd") and self.spent() >= self.cfg["max_usd"]:
                log.warning("stopped: $%.2f spent, the settings allow $%s", self.spent(), self.cfg["max_usd"])
                break
            self._design(todo[n:n + self.cfg["parallel"]], folders, final, types)
        self.tables_e2(self.agents_in(versions), fixed)

    def problem_set(self, lib, types):
        """Fixed once chosen: the file can be edited by hand before the first designs."""
        p = self.dir / "problem_set.csv"
        if not p.exists():
            write_csv(p, ["tier", "problem", "class", "round", "gap"], choose_problems(lib["problem"], types, self.cfg["e2"]["tiers"], self.cfg["seed"], self.gaps(lib, types)))
        with open(p, encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def gaps(self, lib, types):
        """{problem: the gap of its best algorithm}, from the table of the final version."""
        d = self.root / "versions" / self.final / "system"
        t = Table(lib, Book(d / "instances"), types, [r for p in sorted((d / "results").glob("round_*.jsonl")) for r in read_jsonl(p)])
        return {p: t.best(p, t.entries("algorithm", c)) for c in types.open() for p in t.entries("problem", c)}

    def _design(self, batch, folders, final, types):
        c = self.cfg["e2"]
        attempts, minutes, f = c["attempts"], c["minutes"], c["feedback_instances"]
        work = {}
        for p, v in batch:
            d, pid, cls = self.task_dir(v, p["problem"]), p["problem"], p["class"]
            empty_dir(d)
            export.workspace(folders[v], d / "space")
            final["problem"].export(pid, d / "space/inbox/problem")
            for name, text in types.files(cls).items():
                write(d / "space/inbox/problem" / name, text)
            work[pid, v] = {"d": d, "session": str(uuid.uuid4()), "task": design_task(pid, cls, attempts, f, minutes)}
        for k in range(1, attempts + 1):
            infos = self.calls([lambda w=w, v=v: self.call(folders[v], w["d"], w["task"], minutes * 60, k, session=w["session"])
                                for (_, v), w in work.items()])
            seeds = [random.Random(f"{self.cfg['seed']}/feedback/{k}").randrange(SEED_BELOW) for _ in range(f)] + self.seeds
            problems, algorithms, pairs = {}, {}, []
            for ((pid, v), w), info in zip(work.items(), infos):
                w["info"], cls = info, ids.class_of(pid)
                x, w["errors"] = self._read_algorithm(w["d"] / "space/outbox/algorithm", types)
                if x:
                    w["key"] = f"{v}/{pid}/a{k}"
                    algorithms[w["key"]] = draft_bundle("algorithm", x, types)
                    pairs.append((pid, w["key"]))
                first = self.first(final["algorithm"], cls)
                if first and pid not in problems:
                    algorithms[first] = entry_bundle(final["algorithm"], types, first)
                    pairs.append((pid, first))
                problems[pid] = entry_bundle(final["problem"], types, pid)
            rows = self.match(f"e2{k}", problems, algorithms, pairs, seeds) if any(w.get("key") for w in work.values()) else []
            by_class = {ids.class_of(pid): self.first(final["algorithm"], ids.class_of(pid)) for pid, _ in work}
            for (pid, v), w in work.items():
                mine = [r for r in rows if r["problem"] == pid]
                firsts = {r["instance"]: r for r in mine if r["algorithm"] == by_class[ids.class_of(pid)]}
                own = [r | {"split": "feedback" if r["instance"] < f else "fixed", "instance": r["instance"] - (r["instance"] >= f) * f,
                            "first_objective": firsts.get(r["instance"], {}).get("objective")}
                       for r in mine if r["algorithm"] == w.get("key")]
                status = "ok" if w.get("key") else "no_answer" if not (w["d"] / "space/outbox/algorithm").exists() else "refused"
                write(w["d"] / f"attempt_{k}.json", json.dumps({"attempt": k, "status": status, "errors": w["errors"], "call": w["info"], "rows": own}))
                w["task"] = feedback_task(k + 1, attempts, minutes, [r for r in own if r["split"] == "feedback"], w["errors"])
                w.pop("key", None)
        for w in work.values():
            self.agents.forget(w["session"])

    @staticmethod
    def _read_algorithm(out, types):
        if not (out / "card.yaml").is_file() or not (out / "algorithm.py").is_file():
            return None, ["no outbox/algorithm/ with card.yaml and algorithm.py"]
        try:
            x = outbox.read_draft("algorithm", out, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            return None, [f"{type(e).__name__}: {str(e)[:300]}"]
        errors = lint.check_draft("algorithm", x, NoTwins, types)
        return (None, errors) if errors else (x, [])

    def tables_e2(self, agents, fixed):
        attempts, rows = [], []
        known = {v: {c["class"] for c in self.at(v)[0]["algorithm"].cards.values()} for v in {parse_agent(a)[0] for a in agents}}
        for p in fixed:
            for v in agents:
                d = self.task_dir(v, p["problem"])
                seen = p["class"] in known[parse_agent(v)[0]]     # the type existed at that version
                head = self.head(v) | {"tier": p["tier"], "problem": p["problem"], "class": p["class"], "seen_type": seen}
                for k in range(1, self.cfg["e2"]["attempts"] + 1):
                    a = read_json(d / f"attempt_{k}.json")
                    if not a:
                        break
                    attempts.append(head | {"attempt": k, "status": a["status"], "errors": a["errors"], "call": a["call"]["status"],
                                            "usd": a["call"]["usd"], "seconds": a["call"]["seconds"], "files_read": len(a["call"].get("read", [])),
                                            "skills_called": a["call"].get("skills_called", [])})
                    rows += [head | {"attempt": k} | r for r in a["rows"]]
        regrets(rows)
        for a in attempts:
            mine = [r["regret"] for r in rows if (r["agent"], r["problem"], r["attempt"]) == (a["agent"], a["problem"], a["attempt"])
                    and r["split"] == "fixed" and r["regret"] is not None]
            a["regret"] = sum(mine) / len(mine) if mine else ""
        write_csv(self.dir / "attempts.csv", [*AGENT_FIELDS, "tier", "problem", "class", "seen_type", "attempt", "status", "regret", "errors",
                                              "call", "usd", "seconds", "files_read", "skills_called"], attempts)
        write_csv(self.dir / "results.csv", [*AGENT_FIELDS, "tier", "problem", "class", "seen_type", "attempt", "split", *RUN_FIELDS,
                                             "first_objective", "first_regret"], rows)
        self.tables_skills(agents, "algorithm")
