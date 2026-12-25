"""Runs the agents ask for themselves. Never counted in the table.

Trials: the iteration of a round, the same for both sides. A side has its draft evaluated as often as the plan says. Each trial
gives one number, the weighted gap by the metric of its plan (metric.py), and every version is kept with it. Which of them is the
parent of the next one, and whether the side changes a little or rewrites it all, is its choice: pick() puts a version back in
outbox/, with the modules of kb/ it imports. After the last trial the best version is the entry; of a new
type it is the last one fit to be entered, because its rules may have been mended on the way.
The algorithm side lowers the number: its draft runs on the fixed trial instances of the problems in its metric, beside the best
algorithm of each so far. The problem side raises it: the algorithms in its metric run on the draft, and for minutes its own
solver, on instances made for the round, the same in every trial. What is N/A is left out and the others take its share.
Benches: a generator runs a script of its own, e.g. to test a tool or to measure on instances.
"""
import json
import logging
import statistics
import threading

import yaml
from scipy import stats

from . import instances, lint, modules, outbox
from .files import write
from .governance import text
from .library import CODE_FILE, SOLVER, code_hash
from .metric import DEFAULT, gap, over, weighted
from .transport import ClusterUnavailable, JobFailed
from .views import note
from .worker.main import LEAST_MARGIN

log = logging.getLogger("seos")
TURNAROUND_S = 100                  # of a trial, for the start of its job; waiting for the cluster does not count (clock.py)
RUNS_START_S = 60                   # of a trial job, for the instances and the start of the runs
BENCH_START_S = 40                  # of a bench job, for the sandbox and the import of the script
BROKE_OFF = {"OUT_OF_MEMORY": "the job as a whole ran out of memory",            # what the code in it may have caused; the
             "TIMEOUT": "the job as a whole ran past its time limit"}             # worker catches every error of an entry
PLURAL = {"trial": "trials", "bench": "benches"}


class Refused(Exception):
    pass


class Desk:
    """Decides what may run. Called from the agent's tool with the raw, untrusted arguments."""

    def __init__(self, system, kind, t, allowed, clock):
        self.sys, self.kind, self.t, self.allowed, self.clock, self.cfg = system, kind, t, allowed, clock, system.cfg[kind]
        self.used = 0                   # every request counts, whatever becomes of it
        self.lock = threading.Lock()

    def __call__(self, args):
        with self.lock:
            self.used += 1
            number = self.used
        try:
            if number > self.allowed:
                raise Refused(f"no {PLURAL[self.kind]} left")
            said = self._run(args if isinstance(args, dict) else {}, number)
        except Refused as e:
            said = f"Not run: {e}."
        except ClusterUnavailable as e:
            log.warning("%s did not run: %s", self.kind, e)
            said = "Not run: the cluster does not answer."
        except JobFailed as e:
            log.warning("%s failed: %s", self.kind, e)
            if e.state in BROKE_OFF:
                said = f"The {self.kind} job broke off without a result: {BROKE_OFF[e.state]}."
            else:                                       # the cluster's fault, not the code's
                said = f"Not run to the end: the cluster lost the {self.kind} job."
        left = max(0.0, self.clock.left()) / 60
        return f"{said}\n{self._left()} Time left: {left:.1f} minutes."

    def _left(self):
        return f"{PLURAL[self.kind].capitalize()} left: {max(0, self.allowed - self.used)}."

    def _time_left(self):
        """For the runs of a job that is to return in time."""
        return self.clock.left() - TURNAROUND_S

    def _seconds(self, most):
        """Run time of a job that still returns in time."""
        seconds = min(most, self._time_left())
        if seconds < 45:
            raise Refused("too little time left for this; finish your entries")
        return seconds


def beyond_noise(groups, confidence):
    """Whether the weighted mean of paired differences is above 0 by a one-sided t test. groups: [(weight, differences, one per
    instance)]; the degrees of freedom are Welch's, so with one group it is the paired t test."""
    if not groups or any(len(d) < 2 for _, d in groups):
        return False
    total = sum(w for w, _ in groups)
    parts = [((w / total) ** 2 * statistics.variance(d) / len(d), len(d) - 1) for w, d in groups]
    var = sum(v for v, _ in parts)
    freedom = var ** 2 / sum(v ** 2 / n for v, n in parts) if var > 1e-30 else 1
    return bool(weighted([(w, statistics.mean(d)) for w, d in groups]) > (max(0.0, stats.t.ppf(confidence, freedom)) * var ** 0.5 if var > 1e-30 else 0.0))


def unfit(side, trial, cfg, new_type):
    """Why a version could not be entered, whatever its number is; None if it could."""
    if trial["weight"] < cfg["least_weight"] - 1e-3:             # the weights of a plan are rounded
        return f"it counted on {trial['weight']:.0%} of the weight only; the rest was N/A or did not run, and at least {cfg['least_weight']:.0%} must count"
    least = LEAST_MARGIN if new_type else cfg["least_gap"]
    if side == "problem" and trial["least"] < least:
        return f"the strongest algorithm has a gap of {trial['least']:.4g}: too easy, at least {least} must be left"


class TrialDesk(Desk):
    """The trials of a side in one round, one after the other. log: for each the trial its version was made from (parent), what was
    changed, what came of it, and whether it was the best so far; the last of these is the entry. A trial that was
    refused, that the cluster lost, or in which the draft never gave a solution, is none."""

    def __init__(self, system, side, t, clock):
        self.need = system.state["plan"]["trials"][side]
        super().__init__(system, "trial", t, 3 * self.need, clock)          # requests: a safeguard only
        self.side, self.plan, self.page, self.metric = side, system.state["plan"], system.table(), system.state["plan"]["metric"][side]
        self.new_type = side == "problem" and self.plan["new_type"]       # the other side plays its page as in any round
        self.log, self.base, self.turn = [], None, threading.Lock()
        self.versions, self.at, self.seeds = [], None, instances.new_seeds(self.cfg["instances"])     # [(rank, files)] of the trials; the one in outbox/

    def best(self):
        """The number of the trial whose version is the entry as it stands; None before the first."""
        return max(range(1, len(self.versions) + 1), key=lambda n: self.versions[n - 1][0], default=None)

    def put(self, n, card=True):
        """Puts the version of trial n back, with the modules it imports. card: its card.yaml too."""
        for f, content in self.versions[n - 1][1].items() if n else ():
            if (content is not None or f.exists()) and (card or f.name != "card.yaml"):
                write(f, content) if content is not None else f.unlink()
        self.at = n

    def pick(self, args):
        """The agent's choice of the version its next one is made from."""
        n = args.get("trial") if isinstance(args, dict) else None
        with self.turn:
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(self.log):
                return f"Not done: `trial` must be the number of a trial of this round; {len(self.log)} are done."
            if len(self.log) >= self.need:
                return "Not done: all trials are made, and outbox/ has your entry."
            self.put(n)
            return f"outbox/{self.log[n - 1]['entry']}/ and the modules of kb/ it imports are again as in trial {n}."

    def _left(self):
        done = len(self.log)
        return f"Trials done: {done} of {self.need}." + (f" The version of trial {self.best()} is your entry and is in outbox/: bring its README.md up to date."
                                                         if done >= self.need else "")

    def _run(self, args, number):
        name, change = str(args.get("entry") or ""), text(args.get("change"), 600)
        with self.turn:                                          # what one shows decides the next
            if len(self.log) >= self.need:
                raise Refused(f"all {self.need} trials of this round are done")
            if not change:
                raise Refused("say in `change`, in English, which cause of the gap you address and what you changed or wrote anew for it")
            cls, code, b, files = self._draft(name)
            parent = args.get("parent", self.at)                 # by default the version tried or picked last
            if self.log and (isinstance(parent, bool) or not isinstance(parent, int) or not 0 <= parent <= len(self.log)):
                raise Refused(f"`parent` must be the number of the trial this version was made from, 1 to {len(self.log)}, or 0 if from none of them")
            twin = next((x for x in self.log if x["hash"] == code), None)
            if twin:
                raise Refused(f"trial {twin['trial']} ran the same code")
            said, found = (self._problem if self.side == "problem" else self._algorithm)(number, cls, name, b)
            if found:
                value, why = found.pop("value"), unfit(self.side, found, self.cfg, self.new_type)
                n, before = len(self.log) + 1, self.best()
                self.versions.append(((why is None, n if self.new_type and why is None else value), files))
                self.log.append({"trial": n, "parent": (parent or None) if self.log else None, "entry": name, "change": change, "hash": code} | found | {"best": self.best() == n})
                self.at = n
                said += f"\n# trial {n}: " + ("your entry as it stands" if self.best() == n else f"your entry stays that of trial {before}") + \
                    (f". It could not be entered: {why}" if why else "")
                if n == self.need:
                    self.put(self.best())
            else:
                said += "\n# the draft gave no solution at all, so this does not count as a trial"
            return said

    def _jobs(self, number, runs, most, **bundle):
        """The rows of a trial job, in the order asked for, each run on a core of its own as far as they go."""
        return self.sys.job("trial", f"r{self.t:05d}t{self.side[0]}{number}", {"mode": "play", "runs": runs} | bundle, self._seconds(most),
                            self.clock, poll_s=self.cfg["poll_s"], cores=len(runs))["runs"]

    def _algorithm(self, number, cls, name, b):
        """On the fixed trial instances of the target problems, beside the best algorithm of each target so far, with the same
        instances and seeds."""
        book, metric = self.sys.book, self.metric
        best_of = {p: self.page.champion(p) or next(iter(self.page.entries("algorithm", cls)), None) for p in metric}

        def runs_of(who):
            return [{"problem": p, "algorithm": who[p], "key": k, "seed": i} for p in metric if who[p]
                    for k in book.instances(p, ("trial",)) for i in range(self.cfg["seeds"])]
        runs = runs_of(dict.fromkeys(metric, name)) + (runs_of(best_of) if self.base is None else [])
        rows = self._jobs(number, runs, self.cfg["seconds"], instances={p: book.instances(p, ("trial",)) for p in metric},
                          problems={p: {k: v for k, v in self.sys.bundle("problem", p).items() if k != "solver"} for p in metric},
                          algorithms={name: b} | ({a: {"code": self.sys.lib["algorithm"].code(a)} for a in best_of.values() if a} if self.base is None else {}))
        mine = [r for r in rows if r["algorithm"] == name]
        if self.base is None and any(r["status"] == "ok" for r in rows if r["algorithm"] != name):
            self.base = [r for r in rows if r["algorithm"] != name]
        lines, at = ["algorithm,problem,instance,seed,status,gap,gap10,gap50,time_s,compile_s,note"], {}       # at: {(draft or not, problem): {instance: [gap]}}
        for r in rows if len(rows) > len(mine) else [*mine, *(self.base or [])]:
            p, k, solver = r["problem"], r["key"], book.solver(r["problem"], r["key"])
            g = gap(r, solver, metric[p]["at"])
            if g is not None:
                at.setdefault((r["algorithm"] == name, p), {}).setdefault(k, []).append(g)
            if r in rows:
                lines.append(row(r["algorithm"], p, k, r["seed"], r["status"], *(gap(r, solver, x) for x in (1, 0.1, 0.5)), r.get("time_s"), r.get("compile_s"), note(r)))
        results, ours, theirs, gains = [], [], [], []           # the last three: [(weight, gap or differences)]
        for p, rule in metric.items():
            w = rule["weight"]
            us, them = at.get((True, p), {}), at.get((False, p), {})
            if not best_of[p]:                                   # there is nothing to beat yet
                them = {k: [1.0] for k in us}
            us, common = {k: statistics.mean(v) for k, v in us.items()}, [k for k in us if k in them]
            no = any(r["status"] == "na" for r in mine if r["problem"] == p)
            if no or not common:
                results.append(f"{p} (weight {w:g}): {'N/A, applies() says no' if no else 'not run in time'}, so it does not count here")
                continue
            them = {k: statistics.mean(them[k]) for k in common}
            ours.append((w, over([us[k] for k in common], rule)))
            theirs.append((w, over([them[k] for k in common], rule)))
            gains.append((w, [them[k] - us[k] for k in common]))
            results.append(f"{p} (weight {w:g}): gap {ours[-1][1]:.4g}; "
                           + (f"{best_of[p]}, the best so far, has {theirs[-1][1]:.4g}; the draft is better on {sum(us[k] < them[k] for k in common)} of "
                              f"{len(common)} instances" if best_of[p] else "no algorithm yet"))
        number, bar, better = weighted(ours), weighted(theirs), False
        if ours:
            better = number < bar and beyond_noise(gains, self.cfg["confidence"])
            noise = "beyond" if better or number > bar and beyond_noise([(w, [-x for x in d]) for w, d in gains], self.cfg["confidence"]) else "within"
            results.append(f"weighted gap {number:.4g}, against {bar:.4g} of the best so far: {'better' if number < bar else 'not better'}, {noise} noise")
        lines += [f"# {x}" for x in results]
        compiled = max((r.get("compile_s") or 0.0 for r in mine), default=0.0)
        if compiled >= 0.05:
            lines.append(f"# numba compiled for up to {compiled:.1f} s inside a run, which is time lost for the search; compile at import what solve() calls")
        return "\n".join(lines), {"result": "; ".join(results), "gap": number, "value": bar - number if ours else -9.0, "better": better, "played": [p for p in metric if any(
            r["problem"] == p and r["status"] == "ok" for r in mine)], "weight": sum(w for w, _ in ours)} if any(r["status"] == "ok" for r in mine) else None

    def _problem(self, number, cls, name, b):
        """The target algorithms, or for a new type its simple method, on the instances of the round, beside longer runs of its own solver."""
        c, solver, keys = self.sys.cfg["instances"], instances.SOLVER, {str(i): x for i, x in enumerate(self.seeds)}
        long = max(2 * b["type"]["seconds"], min(60 * c["minutes"], self._time_left() - RUNS_START_S))      # at least as in the contract test
        metric = {"simple.py": {"weight": 1} | DEFAULT} if "simple" in b else self.metric
        them = {"simple.py": {"code": b["simple"]}} if "simple" in b else {a: {"code": self.sys.lib["algorithm"].code(a)} for a in metric}
        runs = [{"problem": name, "algorithm": a, "key": k} for a in them for k in keys]
        runs += [{"problem": name, "algorithm": solver, "key": k, "seconds": long, "seed": i} for k in keys for i in range(c["seeds"])]
        rows = self._jobs(number, runs, long + RUNS_START_S, problems={name: {k: b[k] for k in ("code", "type")}},
                          algorithms=them | {solver: {"code": b["solver"], "solver": True}}, instances={name: keys})
        own = {k: min((r["objective"] for r in rows if (r["algorithm"], r["key"], r["status"]) == (solver, k, "ok")), default=None) for k in keys}
        lines, found, beaten = ["algorithm,instance,status,gap,gap10,gap50,time_s,note"], {}, set()
        for r in rows:
            k, a = r["key"], r["algorithm"]
            lines.append(row(a, k, r["status"], *(gap(r, own[k], x) for x in (1, 0.1, 0.5)), r.get("time_s"), note(r)))
            if a != solver and r["status"] in ("ok", "failed"):         # a solver without a solution is beaten by anything
                found.setdefault(a, []).append(-1.0 if own[k] is None else gap(r, own[k], metric[a]["at"]))
                beaten |= {k} if r["status"] == "ok" and (own[k] is None or r["objective"] < own[k]) else set()
        for a in {r["algorithm"] for r in rows if r["status"] == "na"}:                         # it must take them all, as in the table
            found.pop(a, None)
        left = {a: over(v, metric[a]) for a, v in found.items()}
        number = weighted([(metric[a]["weight"], v) for a, v in left.items()])
        results = [f"{a} (weight {rule['weight']:g}): " + (f"gap {left[a]:.4g}" if a in left else "N/A or not run, so it does not count here") for a, rule in metric.items()]
        results += [f"weighted gap {number:.4g}; solver.py, with {long:.0f} s, is beaten on {len(beaten)} of {len(keys)} instances"] if left else []
        return "\n".join(lines + [f"# {x}" for x in results]), {
            "result": "; ".join(results), "gap": number, "value": number, "least": min(left.values()), "weight": sum(metric[a]["weight"] for a in left)
        } if left and any(v is not None for v in own.values()) else None

    def _draft(self, name):
        """(type, hash of all that runs, what the worker needs, {path: content or None} of all it consists of) of a draft in outbox/ that fits the plan."""
        lib, out = self.sys.lib[self.side], (self.sys.side[self.side] / "outbox").resolve()
        d = (out / name.replace("\0", "")).resolve()
        if d.parent != out or not d.is_dir() or name in lib.cards:
            raise Refused(f"{name[:60]!r} is not a draft, a folder in outbox/")
        try:
            draft = outbox.read_draft(self.side, d, lib, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise Refused(f"{name}: cannot read card.yaml or {CODE_FILE[self.side]} ({type(e).__name__})")
        errors = [x for x in [outbox.off_plan(self.side, draft, self.plan)] if x] or \
            lint.check_draft(self.side, draft, lib, self.sys.types, self.sys.cfg["new_types"])
        if errors:
            raise Refused(f"{name}: " + "; ".join(errors))
        files = {d / f: (d / f).read_text(encoding="utf-8") if (d / f).exists() else None
                 for f in ("card.yaml", CODE_FILE[self.side], *((SOLVER, *outbox.TYPE_FILES) if self.side == "problem" else ()))}
        files |= {out.parent / "kb" / m: content for part, mods in draft["modules"].items() if part == "code" or files.get(d / SOLVER) for m, content in mods.items()}
        runs = self.sys.draft_bundle(self.side, draft)           # with the rules and the simple method of a new type
        return draft["card"]["class"], code_hash(json.dumps(runs, sort_keys=True)), runs, files


def row(*values):
    return ",".join("" if v is None else f"{v:.4g}" if isinstance(v, float) else str(v) for v in values)


class BenchDesk(Desk):
    def __init__(self, system, side, t, clock):
        super().__init__(system, "bench", t, system.cfg["bench"]["per_round"], clock)
        self.side = side

    def _run(self, args, number):
        home, rel = self.sys.side[self.side].resolve(), str(args.get("script") or "").replace("\0", "")
        p = (home / rel).resolve()
        if not (p.suffix == ".py" and p.is_file() and any(p.is_relative_to(home / d) for d in ("kb", "outbox"))):
            raise Refused(f"{rel[:80]!r} is not a .py file under kb/ or outbox/")
        code = p.read_text(encoding="utf-8", errors="replace")
        mods, errors = modules.resolve(code, home / "kb", lint.ALLOWED_IMPORTS)
        own = modules.names(mods)
        errors += lint.scan_code("bench", code, own) + [f"kb/{m}: {e}" for m, t in mods.items() for e in lint.scan_code("module", t, own)]
        if errors:
            raise Refused("; ".join(errors))
        seconds = self._seconds(self.cfg["seconds"])
        res = self.sys.job("bench", f"r{self.t:05d}b{self.side[0]}{number}",
                           {"mode": "bench", "code": modules.pack(code, mods), "seconds": seconds - BENCH_START_S}, seconds,
                           self.clock, poll_s=self.cfg["poll_s"])["bench"]
        if res["status"] != "ok":
            return f"{rel} did not run: {res.get('error', '')}"
        value = json.dumps(res["value"])
        return (f"{rel} ran for {res['time_s']:.1f} s{'; ' + res['note'] if res['note'] else ''}.\n"
                f"main() returned{' (cut to 20000 characters)' if len(value) > 20000 else ''}:\n{value[:20000]}\n"
                f"It printed{' (the last 8000 characters)' if res['cut'] else ''}:\n{res['printed']}")
