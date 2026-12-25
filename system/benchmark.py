"""A control experiment on public problems the run never had: the algorithm agent with what it accumulated against the same agent without.

  python benchmark.py RUN VERSION screen      one attempt of the agent without memory per candidate; writes problems.csv, the problems used
  python benchmark.py RUN VERSION design      every agent designs an algorithm for every problem, several times
  python benchmark.py RUN VERSION score       when all designs are finished: every attempt plays the test instances
  python benchmark.py RUN VERSION report      tables and statistics

Both agents have the same model, prompt, time, attempts and trial instances, and work at the same time; only the memory differs
(library, skills, notes). The problems and instances are those of CO-Bench (cobench.py). Of a design the attempt with the best mean score
on the trial instances is its entry, and only that is compared on the test instances, which no agent and no choice ever saw before.
Settings: config/benchmark.yaml. Results: runs/RUN/evaluations/<--name>/. The same command continues what stopped.
"""
import argparse
import concurrent.futures as cf
import csv
import hashlib
import itertools
import json
import logging
import math
import pathlib
import random
import statistics
import sys
import time
import uuid

import yaml

import cobench
import run as league
from seos import children, export, lint
from seos.agents import AgentsUnavailable, ClaudeAgents
from seos.evaluation import Evaluation, NoTwins, read_json, write_csv
from seos.files import empty_dir, write
from seos.outbox import read_draft
from seos.store import Store
from seos.transport import ClusterUnavailable, Slurm

ROOT = pathlib.Path(__file__).resolve().parent
log = logging.getLogger("seos")
SEEN = ("ok", "failed", "na")       # what a run says about the algorithm; anything else is a fault of ours
PAUSE_S = 900                       # before what was out of reach is tried again
PASSES = 60


class OnlyType:
    """The one type a draft may be of."""
    own = {}

    def __init__(self, code):
        self.code = code

    def open(self):
        return [self.code]


def first_task(t, attempts, minutes):
    return f"""# Task: design an algorithm for one kind of problem
inbox/problem/{t.code}.md is the statement of the problem and inbox/problem/{t.code}.rules.py the code that decides what is valid and
what it costs. inbox/problem/example.json is one instance. The class in your card.yaml is {t.code}.
Design the best algorithm for this kind of problem that you can, and write it to outbox/algorithm/.
You have {attempts} attempts of at most {minutes:.0f} minutes each. After each one you get its results on {len(t.trial)} trial instances and may improve it
or write it anew. The attempt with the lowest mean gap there is your entry; it is then judged on other instances of the same
collection, which you do not see.
"""


def next_task(k, attempts, minutes, scores, errors):
    if errors:
        seen = "outbox/algorithm/ could not be used, so this attempt has the gap 1 everywhere:\n" + "\n".join(f"- {e}" for e in errors)
    else:
        lines = ["instance,status,gap,value,time_s,error"]
        lines += [f"{s['case']},{s['status']},{1 - s['score']:.5f},{'' if s['value'] is None else format(s['value'], '.8g')},{s['time_s'] or 0:.1f},"
                  f"{' '.join(str(s['error'] or '').split()).replace(',', ';')[-300:]}" for s in scores]
        seen = ("Its results on the trial instances (gap: the distance to the best known value or bound, 0 is best; 1 for a run without a\n"
                "valid solution; value: what evaluate() returned):\n" + "\n".join(lines) + f"\nMean gap: {1 - mean(s['score'] for s in scores):.5f}")
    return f"""# Attempt {k} of {attempts}
{seen}

Improve outbox/algorithm/ or write it anew: what is there when you stop is attempt {k}. You have at most {minutes:.0f} minutes.
"""


def repair_task(k, attempts, errors):
    return f"""# Attempt {k} of {attempts}, not yet made
outbox/algorithm/ does not pass the check of its form:
""" + "\n".join(f"- {e}" for e in errors) + """
Mend this. It does not count as an attempt.
"""


def mean(xs):
    return statistics.fmean(list(xs))


class Benchmark(Evaluation):
    def __init__(self, run, version, name, settings, agents, transport):
        super().__init__(run, name, settings, agents, transport, version)
        self.version, self.kinds = version, {}

    def task(self, code):
        with self.lock:
            if code not in self.kinds:
                c = self.cfg
                self.kinds[code] = cobench.Tours(c["seed"], c["trial_instances"], 2 * c["test_instances"], self.at(self.version)[1]) if code == "RT.TSP" \
                    else cobench.Task(code, c["seed"], c["trial_instances"], c["test_instances"])
            return self.kinds[code]

    def play(self, key, t, which, codes):
        """{key of a code: [score, status, value ... per case]} on the trial or the test instances."""
        cases = getattr(t, which)
        runs = [{"problem": t.code, "algorithm": a, "key": str(i)} for i in range(len(cases)) for a in codes]
        rows, size = [], self.cfg["max_runs"]
        for n in range(0, len(runs), size):
            chunk = runs[n:n + size]
            bundle = {"mode": "play", "runs": chunk, "problems": {t.code: {"code": t.generator(which), "type": t.type()}},
                      "algorithms": {a: {"code": codes[a]} for a in dict.fromkeys(r["algorithm"] for r in chunk)},
                      "instances": {t.code: {str(i): i for i in range(len(cases))}}}
            res = self.job(f"{key}-{n // size + 1}", bundle, min(len(chunk), self.cfg["cores"]))
            bad = [r for r in res["runs"] if r["status"] not in SEEN] if res else ["no result"]
            if bad:
                raise ClusterUnavailable(f"{key}: {len(bad)} runs were not done: {str(bad[0])[-300:]}")
            rows += res["runs"]
        out, sign = {a: [None] * len(cases) for a in codes}, -1 if t.objective == "maximize" else 1
        for r in rows:
            i = int(r["key"])
            value = sign * r["objective"] if r["status"] == "ok" else None
            score = t.score(value, cases[i]) if value is not None else 0.0
            out[r["algorithm"]][i] = {"case": i, "from": f"{cases[i]['file']}:{cases[i]['number']}", "status": r["status"], "value": value,
                                      "score": score or 0.0, "time_s": r.get("time_s"), "error": r.get("error") or r.get("note")}
        return out

    def design(self, agent, code, rep, attempts):
        """One design: a conversation of several attempts, each played on the trial instances."""
        t, d, c = self.task(code), self.task_dir(agent, f"{code}-{rep}"), self.cfg
        if (d / "done.json").exists():
            return
        folder, session = self.export(agent, "algorithm"), str(uuid.uuid4())
        empty_dir(d)
        export.workspace(folder, d / "space")
        write(d / f"space/inbox/problem/{code}.md", t.statement)
        write(d / f"space/inbox/problem/{code}.rules.py", t.rules)
        write(d / "space/inbox/problem/example.json", json.dumps(min(t.trial, key=lambda x: x["size"])["instance"]))
        calls = itertools.count(1)
        task, short = first_task(t, attempts, c["minutes"]), hashlib.sha256(f"{agent}/{code}/{rep}".encode()).hexdigest()[:6]
        try:
            for k in range(1, attempts + 1):
                infos = []
                for _ in range(1 + c["repairs"]):
                    infos.append(self.call(folder, d, task, c["minutes"] * 60, next(calls), session=session))
                    if infos[-1]["status"] == "unavailable":
                        raise AgentsUnavailable(infos[-1]["error"])
                    text, errors = self.read(d / "space/outbox/algorithm", code)
                    if not errors:
                        break
                    task = repair_task(k, attempts, errors)
                info = infos[-1] | {"calls": len(infos), "usd": sum(i["usd"] for i in infos), "seconds": sum(i["seconds"] for i in infos),
                                    "read": [p for i in infos for p in i["read"]], "skills_called": [p for i in infos for p in i["skills_called"]]}
                scores = self.play(f"{short}{k}", t, "trial", {f"{short}{k}": text})[f"{short}{k}"] if text else []
                write(d / f"attempt_{k}.json", json.dumps({"attempt": k, "errors": errors, "call": info, "scores": scores, "code": text,
                                                           "mean": mean(s["score"] for s in scores) if scores else 0.0}))
                task = next_task(k + 1, attempts, c["minutes"], scores, errors)
        finally:
            self.agents.forget(session)
        write(d / "done.json", json.dumps({"attempts": attempts}))

    @staticmethod
    def read(out, code):
        """(the code of the draft with its modules, errors)"""
        if not (out / "card.yaml").is_file() or not (out / "algorithm.py").is_file():
            return None, ["no outbox/algorithm/ with card.yaml and algorithm.py"]
        try:
            x = read_draft("algorithm", out, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            return None, [f"{type(e).__name__}: {str(e)[:300]}"]
        errors = lint.check_draft("algorithm", x, NoTwins, OnlyType(code))
        return (None, errors) if errors else (lint.draft_code("algorithm", x)[0], [])

    def all(self, todo, attempts):
        """Designs [(agent, code, rep)] side by side. What was out of reach is done again later, from its start."""
        for agent in dict.fromkeys(x[0] for x in todo):
            self.export(agent, "algorithm")                      # before the designs share it
        for n in range(PASSES):
            left = [x for x in todo if not (self.task_dir(x[0], f"{x[1]}-{x[2]}") / "done.json").exists()]
            if not left:
                return
            log.info("pass %d: %d designs to do", n + 1, len(left))
            with cf.ThreadPoolExecutor(self.cfg["parallel"]) as ex:
                jobs = {ex.submit(self.design, *x, attempts): x for x in left}
                failed = 0
                for j in cf.as_completed(jobs):
                    if j.exception():
                        failed += 1
                        log.error("%s: %s: %s", jobs[j], type(j.exception()).__name__, str(j.exception())[-400:])
            if failed:
                time.sleep(PAUSE_S if failed > len(left) / 2 else 60)
        raise RuntimeError("some designs could not be finished")

    # ---------- the steps ----------
    def screen(self):
        """Which candidates have room for a difference, judged by the agent without memory alone, on trial instances, by one attempt that is
        not used again. This cannot favour either agent: the designs that are compared are made afresh."""
        agent = f"{self.version}+none"
        self.all([(agent, code, "screen") for code in cobench.PROBLEMS], 1)
        rows = []
        for code, (folder, family, _) in cobench.PROBLEMS.items():
            a = read_json(self.task_dir(agent, f"{code}-screen") / "attempt_1.json")
            gap = mean(max(0.0, 1 - s["score"]) for s in a["scores"]) if a["scores"] else 1.0      # some best known values are easily beaten
            rows.append({"code": code, "problem": folder, "family": family, "screen_gap": round(gap, 5), "valid": sum(s["status"] == "ok" for s in a["scores"]),
                         "used": gap >= self.cfg["least_gap"]})
        rows.append({"code": "RT.TSP", "problem": "Travelling salesman problem (500 cities)", "family": "mastered type", "screen_gap": "", "valid": "", "used": True})
        write_csv(self.dir / "problems.csv", list(rows[0]), rows)

    def problems(self):
        with open(self.dir / "problems.csv", encoding="utf-8") as fh:
            return [r for r in csv.DictReader(fh) if r["used"] == "True"]

    def agents_compared(self):
        return [f"{self.version}", f"{self.version}+none"]

    def designs(self):
        """Repeat after repeat, so that a budget that ends leaves every agent with the same number for every problem."""
        for rep in range(1, self.cfg["repeats"] + 1):
            if rep > 1 and self.spent() * rep / (rep - 1) > self.cfg["budget_usd"]:
                log.warning("stopped before repeat %d: $%.2f spent", rep, self.spent())
                return
            order = [p["code"] for p in self.problems()]
            random.Random(f"{self.cfg['seed']}/{rep}").shuffle(order)
            self.all([(a, code, rep) for code in order for a in self.agents_compared()], self.cfg["attempts"])

    def finished(self):
        """[(agent, code, rep, [attempt, ...])] of the repeats that are complete for every agent and problem."""
        codes, out = [p["code"] for p in self.problems()], []
        for rep in range(1, self.cfg["repeats"] + 1):
            mine = [(a, code, rep) for code in codes for a in self.agents_compared()]
            if all((self.task_dir(a, f"{c}-{r}") / "done.json").exists() for a, c, r in mine):
                out += [(a, c, r, [read_json(self.task_dir(a, f"{c}-{r}") / f"attempt_{k}.json") for k in range(1, self.cfg["attempts"] + 1)])
                        for a, c, r in mine]
        return out

    def score(self):
        """Every attempt of both agents for a problem plays its test instances in the same jobs. The same code is played once."""
        done = self.finished()
        codes = {}
        for a, code, rep, attempts in done:
            for x in attempts:
                if x["code"]:
                    codes.setdefault(code, {})[hashlib.sha256(x["code"].encode()).hexdigest()[:12]] = x["code"]

        def one(code):
            f = self.dir / "test" / f"{code}.json"
            have = read_json(f) or {}
            todo = {h: x for h, x in codes[code].items() if h not in have}
            if todo:
                write(f, json.dumps(have | self.play(f"test-{code}", self.task(code), "test", todo)))
        with cf.ThreadPoolExecutor(3) as ex:
            list(ex.map(one, codes))

    def report(self):
        family = {p["code"]: p["family"] for p in self.problems()}
        attempts, runs, entries = [], [], {}
        for a, code, rep, xs in self.finished():
            test = read_json(self.dir / "test" / f"{code}.json") or {}
            top = [max([1.0] + [s[i]["score"] for s in test.values()]) for i in range(len(self.task(code).test))]      # the best known, or better if found
            n, best = len(self.task(code).test), max(xs, key=lambda x: (x["mean"], x["attempt"]))
            head = self.head(a) | {"problem": code, "family": family[code], "repeat": rep}
            so_far = 0
            for x in xs:
                scores = [s["score"] / b for s, b in zip(test[hashlib.sha256(x["code"].encode()).hexdigest()[:12]], top)] if x["code"] else [0.0] * n
                so_far = x if not so_far or x["mean"] >= so_far["mean"] else so_far
                attempts.append(head | {"attempt": x["attempt"], "entry": x is best, "trial_gap": 1 - x["mean"], "test_gap": 1 - mean(scores), "usd": x["call"]["usd"],
                                        "seconds": x["call"]["seconds"], "call": x["call"]["status"], "calls": x["call"]["calls"], "errors": x["errors"], "files_read": len(x["call"]["read"]),
                                        "library_read": sum("/library/" in p for p in x["call"]["read"]), "kb_read": sum("/space/kb/" in p for p in x["call"]["read"]), "skills_called": x["call"]["skills_called"]})
                runs += [head | {"attempt": x["attempt"], "entry": x is best, "case": i, "score": s} for i, s in enumerate(scores)]
                entries[a, code, rep, x["attempt"]] = scores
                entries[a, code, rep, "so far", x["attempt"]] = entries[a, code, rep, so_far["attempt"]]
            entries[a, code, rep, "entry"] = entries[a, code, rep, best["attempt"]]
        write_csv(self.dir / "attempts.csv", list(attempts[0]), attempts)
        write_csv(self.dir / "runs.csv", list(runs[0]), runs)
        full, none = self.agents_compared()
        reps = sorted({k[2] for k in entries})
        table, result = [], {}
        for name, key in (("entry", ("entry",)), ("first attempt", (1,)), *((f"best of {k}", ("so far", k)) for k in range(2, self.cfg["attempts"]))):
            per = {}
            for code in family:
                pairs = [(entries[(full, code, r, *key)], entries[(none, code, q, *key)]) for r in reps for q in reps]
                wins = mean(0.5 if abs(x - y) <= 1e-6 else float(x > y) for f, g in pairs for x, y in zip(f, g))
                gaps = [1 - mean(s for r in reps for s in entries[(a, code, r, *key)]) for a in (full, none)]
                per[code] = {"wins": wins, "gap_full": gaps[0], "gap_none": gaps[1]}
                table.append({"measured_at": name, "problem": code, "family": family[code], **{k: round(v, 5) for k, v in per[code].items()}})
            new = [c for c in family if family[c] != "mastered type"]
            result[name] = {"win_rate": by_family({c: per[c]["wins"] - 0.5 for c in new}, family, 0.5),
                            "gap_difference": by_family({c: per[c]["gap_none"] - per[c]["gap_full"] for c in new}, family, 0.0),
                            "problems_better_worse": [sum(per[c]["wins"] > 0.5 for c in new), sum(per[c]["wins"] < 0.5 for c in new)],
                            "mastered": per.get("RT.TSP")}
        write_csv(self.dir / "comparison.csv", list(table[0]), table)
        cost = {a: {"usd_per_design": mean(sum(x["usd"] for x in attempts if (x["agent"], x["problem"], x["repeat"]) == (a, c, r)) for c in family for r in reps),
                    "seconds_per_attempt": mean(x["seconds"] for x in attempts if x["agent"] == a)} for a in (full, none)}
        write(self.dir / "summary.json", json.dumps({"repeats": len(reps), "problems": len(family), "results": result, "cost": cost, "usd": self.spent()}, indent=1))
        print((self.dir / "summary.json").read_text())


def by_family(effects, family, zero, draws=20000):
    """Mean effect over families of problems (a family is the mean of its problems), its 95 % interval from drawing families again, and the
    p-value of a sign-flip test: how often a mean at least as far from 0 comes up if the sign of every family is a coin toss."""
    groups = {}
    for c, e in effects.items():
        groups.setdefault(family[c], []).append(e)
    xs, rng = [mean(g) for g in groups.values()], random.Random(0)
    at = mean(xs)
    drawn = sorted(mean(rng.choices(xs, k=len(xs))) for _ in range(draws))
    signs = itertools.product((1, -1), repeat=len(xs)) if len(xs) <= 14 else ([rng.choice((1, -1)) for _ in xs] for _ in range(draws))
    hits = [abs(sum(s * x for s, x in zip(f, xs))) >= abs(sum(xs)) - 1e-12 for f in signs]
    return {"mean": round(zero + at, 5), "low": round(zero + drawn[int(0.025 * draws)], 5), "high": round(zero + drawn[int(0.975 * draws)], 5),
            "p": round(max(mean(map(float, hits)), 1 / len(hits)), 5), "families": len(xs)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("version")
    ap.add_argument("steps", nargs="+", choices=["screen", "design", "score", "report"])
    ap.add_argument("--name", default="cobench")
    ap.add_argument("--config", default=ROOT / "config" / "benchmark.yaml")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    store = Store(ROOT / "runs" / a.run)
    if not store.exists():
        sys.exit(f"there is no run {a.run}")
    settings, cfg = yaml.safe_load(pathlib.Path(a.config).read_text(encoding="utf-8")), store.settings()
    where = store.path / "evaluations" / a.name
    where.mkdir(parents=True, exist_ok=True)
    lock = league.hold(where / "lock")
    children.end_with_me()
    logging.getLogger().addHandler(logging.FileHandler(where / "benchmark.log", encoding="utf-8"))
    agents = ClaudeAgents({"algorithm_generator": cfg["agents"]["algorithm_generator"] | {"max_usd": settings["max_usd"]},
                           "prices": cfg["agents"].get("prices") or {}}, store.setup / "prompts")
    transport = Slurm(f"{a.run}-eval-{a.name}", cfg["hpc"])
    b = Benchmark(store.path, a.version, a.name, settings, agents, transport)
    if set(a.steps) != {"report"}:
        transport.prepare()
        transport.ready()
    for step in a.steps:
        log.info("%s of %s: %s", a.name, a.version, step)
        getattr(b, {"design": "designs"}.get(step, step))()
    lock.close()


if __name__ == "__main__":
    main()
