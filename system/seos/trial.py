"""Runs the agents ask for themselves. Never counted as scores.

Trials: a generator tests drafts against the opponents of this round while it writes. The algorithm side's trials run on
the fixed trial instances of each problem and give regrets against the best known; the problem side's trials of a draft,
which has no fixed instances yet, run on fresh ones and give regrets against the best found there, with a preview of the
headroom check and, in a type of its own, of the interval check.
Benches: a generator runs a script of its own, e.g. to test a tool or to measure on instances.
"""
import json
import logging
import math
import secrets
import statistics
import threading
import time

import yaml

from . import ids, lint, modules, outbox, references
from .classes import REGISTRY
from .library import CODE_FILE, OTHER
from .transport import ClusterUnavailable, JobFailed
from .views import note as views_note

log = logging.getLogger("seos")
TURNAROUND_S = 100                  # queueing, unpacking and download of one trial
BENCH_START_S = 40                  # of a bench job, for the sandbox and the import of the script
BROKE_OFF = {"OUT_OF_MEMORY": "the job as a whole ran out of memory",            # what the code in it may have caused; the
             "TIMEOUT": "the job as a whole ran past its time limit"}             # worker catches every error of an entry
MAX_REQUESTS = 30                   # including those refused before anything ran
PLURAL = {"trial": "trials", "bench": "benches"}
SEED_BELOW = 2**31                  # for generate(seed) everywhere; numpy's older generators refuse larger seeds


class Refused(Exception):
    pass


class Desk:
    """Decides what may run. Called from the agent's tool with the raw, untrusted arguments."""

    def __init__(self, system, kind, t, allowed, end):
        self.sys, self.kind, self.t, self.allowed, self.end, self.cfg = system, kind, t, allowed, end, system.cfg[kind]
        self.used = self.requests = 0
        self.ran_out = None             # minutes left when the last allowed request was taken
        self.lock = threading.Lock()

    def __call__(self, args):
        with self.lock:
            self.requests += 1
            number = self.requests
        try:
            if number > MAX_REQUESTS:
                raise Refused("too many requests this round")
            text = self._run(args if isinstance(args, dict) else {}, number)
        except Refused as e:
            text = f"Not run, and not counted: {e}."
        except ClusterUnavailable as e:
            log.warning("%s did not run: %s", self.kind, e)
            with self.lock:
                self.used, self.ran_out = self.used - 1, None
            text = "Not run, and not counted: the cluster does not answer."
        except JobFailed as e:
            log.warning("%s failed: %s", self.kind, e)
            if e.state in BROKE_OFF:
                text = f"The {self.kind} job broke off without a result: {BROKE_OFF[e.state]}. It counts as one of your {PLURAL[self.kind]}."
            else:                                       # the cluster's fault, not the code's
                with self.lock:
                    self.used, self.ran_out = self.used - 1, None
                text = f"Not run to the end, and not counted: the cluster lost the {self.kind} job."
        left = max(0.0, self.end - time.time()) / 60
        return f"{text}\n{PLURAL[self.kind].capitalize()} left: {self.allowed - self.used}. Time left: {left:.1f} minutes."

    def _seconds(self):
        """Run time of a job that still returns in time. Uses up one of the allowed requests."""
        seconds = min(self.cfg["seconds"], self.end - time.time() - TURNAROUND_S)
        if seconds < 45:
            raise Refused("too little time left for this; finish your entries")
        with self.lock:
            if self.used >= self.allowed:
                raise Refused(f"no {PLURAL[self.kind]} left")
            self.used += 1
            if self.used == self.allowed:
                self.ran_out = round((self.end - time.time()) / 60, 1)
        return seconds

    def _play(self, number, letters, pairs, problems, algorithms, instances, seconds, preview=False):
        problems = {k: v | {"tier": "standard" if v["tier"] == "extended" else v["tier"]} for k, v in problems.items()}     # ten times longer does not fit
        bundle = {"mode": "match", "seeds": [secrets.randbelow(SEED_BELOW) for _ in range(instances)],
                  "pairs": [[self.kind, p, a] for p, a in pairs],
                  "problems": problems, "algorithms": algorithms, "preview": preview}
        return self.sys.job(self.kind, f"r{self.t:05d}{letters}{number}", bundle, seconds, stop_at=self.end,
                            poll_s=self.cfg["poll_s"])["runs"]


class TrialDesk(Desk):
    def __init__(self, system, side, t, opponents, allowed, end):
        super().__init__(system, "trial", t, allowed, end)
        self.side, self.opponents = side, list(opponents)

    def _run(self, args, number):
        names = args.get("entries")
        if not isinstance(names, list) or not 1 <= len(names) <= self.cfg["max_entries"] or len(set(map(str, names))) < len(names):
            raise Refused(f"give 1 to {self.cfg['max_entries']} different entries")
        mine = {n: self._entry(n) for n in map(str, names)}
        asked, other = args.get("opponents") or [], OTHER[self.side]
        if not isinstance(asked, list) or not all(isinstance(i, str) and self.sys.lib[other].playable(i) for i in asked):
            raise Refused("opponents must be full IDs of entries of the other side")
        theirs, pairs = {}, []
        for n, e in mine.items():
            if "simple" in e:                                    # a new type: nothing else can play it yet
                theirs[f"simple.py of {n}"] = {"class": e["class"], "type": e["type"], "code": e.pop("simple")}
                pairs.append((n, f"simple.py of {n}"))
                continue
            known = [i for i in self.opponents if ids.class_of(i) == e["class"]] or self.sys.latest(other, [e["class"]]) \
                or [i for i in [self.sys.newest(other, e["class"])] if i]
            pairs += [(n, o) for o in dict.fromkeys([i for i in asked if ids.class_of(i) == e["class"]] or known)]
        if not pairs:
            raise Refused("the other side has nothing of this type; the entry will still get its contract test after you finish")
        theirs |= {o: self.sys.bundle(other, o) for _, o in pairs if o not in theirs}
        if self.side == "algorithm":
            return self._on_trial_instances(number, pairs, mine, theirs)
        instances = self.cfg["instances"]
        if len(pairs) * instances > self.cfg["max_runs"]:
            raise Refused(f"{len(pairs)} pairs x {instances} instances is more than {self.cfg['max_runs']} runs; name fewer entries "
                          "or opponents")
        seconds = self._seconds()
        runs = self._play(number, "tp", pairs, mine, theirs, instances, seconds, preview=True)
        return self._report(runs, pairs, mine)

    def _on_trial_instances(self, number, pairs, mine, theirs):
        """An algorithm side's trial: on the fixed trial instances of each problem, as many as fit in max_runs."""
        book, problems = self.sys.book, list(dict.fromkeys(o for _, o in pairs))
        missing = [p for p in problems if book.get(p) is None]
        if missing:
            raise Refused(f"{', '.join(missing)} have no trial instances")
        if len(pairs) > self.cfg["max_runs"]:
            raise Refused(f"{len(pairs)} pairs are more than {self.cfg['max_runs']} runs; name fewer entries or opponents")
        per = self.cfg["max_runs"] // len(pairs)
        instances = {p: [list(x) for x in book.instances(p, ("trial",))[:per]] for p in problems}
        theirs = {k: v | {"tier": "standard"} if v.get("tier") == "extended" else v
                  for k, v in theirs.items()}                                    # ten times longer does not fit in a trial
        seconds = self._seconds()
        bundle = {"mode": "league", "pairs": [["trial", o, n] for n, o in pairs], "instances": instances,
                  "problems": theirs, "algorithms": mine}
        runs = self.sys.job("trial", f"r{self.t:05d}ta{number}", bundle, seconds, stop_at=self.end, poll_s=self.cfg["poll_s"])["runs"]
        runs = [r | {"round": self.t} for r in runs]
        book.note_runs([r for r in runs if r["algorithm"] in self.sys.lib["algorithm"].cards])   # drafts do not raise the bar
        lines = ["entry,problem,instance,status,regret,regret10,regret50,objective,best,time_s,note"]
        known = lambda r: r["status"] == "failed" or book.best(r["problem"], r["pool_key"]) is not None
        for r in sorted(runs, key=lambda r: (r["algorithm"], r["problem"], r["instance"])):
            best = book.best(r["problem"], r["pool_key"])
            num = [references.regret(r.get(f"objective{k}"), best, r["status"]) if r["status"] in ("ok", "failed") and known(r) else None
                   for k in ("", "10", "50")] + [r.get("objective"), best, r.get("time_s")]
            lines.append(",".join([r["algorithm"], r["problem"], r["pool_key"], r["status"],
                                   *(f"{x:.4g}" if isinstance(x, (int, float)) else "" for x in num), views_note(r)]))
        for n in dict.fromkeys(n for n, _ in pairs):
            g = [references.regret(r.get("objective"), book.best(r["problem"], r["pool_key"]), r["status"])
                 for r in runs if r["algorithm"] == n and r["status"] in ("ok", "failed") and known(r)]
            lines.append(f"# {n}: mean regret {statistics.mean(g):.4g} over {len(g)} runs" if g else f"# {n}: no scored run")
        unknown = sorted({r["problem"] for r in runs if r["status"] == "ok" and not known(r)})
        if unknown:
            lines.append(f"# no best known yet on some instances of {', '.join(unknown)} (its long references are still running): "
                         "regret left empty there; compare the objectives")
        lines.append("# regret against the best solution known for each instance; best: that solution's objective, as minimised "
                     "inside the league (the negative of the value in a type that is maximised)")
        return "\n".join(lines)

    def _entry(self, name):
        lib = self.sys.lib[self.side]
        if lib.playable(name):
            return self.sys.bundle(self.side, name)
        out = (self.sys.side[self.side] / "outbox").resolve()
        d = (out / name).resolve()
        if d.parent != out or not d.is_dir():
            raise Refused(f"{name[:60]!r} is neither a folder in outbox/ nor an ID from your library")
        try:
            draft = outbox.read_draft(self.side, d, lib, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise Refused(f"{name}: cannot read card.yaml or {CODE_FILE[self.side]} ({type(e).__name__})")
        definer = self._definer(draft, out) if self.side == "problem" else None
        draft = outbox.with_type_of(draft, definer)[1] if definer else draft   # tried against the simple method of its type
        errors = lint.check_draft(self.side, draft, lib, self.sys.types, self.sys.cfg["new_types"])
        if errors:
            raise Refused(f"{name}: " + "; ".join(errors))
        return self.sys.draft_bundle(self.side, draft)

    def _definer(self, draft, out):
        """The folder in outbox/ that defines the type of this problem, if that type is new in this round."""
        card = draft["card"]
        if not isinstance(card, dict) or "type" in card or str(card.get("class")) in self.sys.types:
            return None
        for d in sorted(p for p in out.iterdir() if p.is_dir()):
            try:
                c = lint.read_card(d / "card.yaml")
                if isinstance(c, dict) and "type" in c and c.get("class") == card.get("class"):
                    return outbox.read_draft(self.side, d, self.sys.lib[self.side], readme=False)
            except (OSError, ValueError, yaml.YAMLError):
                continue
        return None

    def _report(self, runs, pairs, mine):
        """A problem side's trial: the regret of each run against the best found on its instance (the reference included,
        except where it is a lower bound), and per draft a preview of the two checks of its admission. The league's best
        known comes from long runs and is at least as good, so its regrets and the solver's gain are at least as large."""
        refs = self.sys.cfg["references"]
        h, low, high = refs["headroom"], refs["least_gain"], refs["short_within"]
        bound = lambda p: getattr(REGISTRY.get(mine[p]["class"]), "REFERENCE_IS_BOUND", False) and not mine[p].get("solver")
        best, floor = {}, {}
        for r in runs:
            k = (r["problem"], r["instance"])
            found = [r.get("solver_short")] + ([r.get("objective")] if r["status"] == "ok" else [])
            if not bound(r["problem"]):
                found.append(r.get("reference"))
            elif isinstance(r.get("reference"), (int, float)):
                floor[k] = r["reference"]
            found = [v for v in found if isinstance(v, (int, float)) and not isinstance(v, bool)] + ([best[k]] if k in best else [])
            if found:
                best[k] = min(found)
        num = lambda v, f: f"{v:{f}}" if isinstance(v, (int, float)) and not isinstance(v, bool) else ""
        lines = ["entry,opponent,instance,status,regret,regret10,regret50,objective,best,reference,time_s,note"]
        scored = {}
        for r in sorted(runs, key=lambda r: (r["problem"], r["algorithm"], r["instance"])):
            k = (r["problem"], r["instance"])
            reg = [references.regret(r.get(f"objective{x}"), best.get(k), r["status"]) if r["status"] in ("ok", "failed") else None
                   for x in ("", "10", "50")]
            if reg[0] is not None:
                to = min(best.get(k), floor.get(k, math.inf)) if k in best else None
                scored.setdefault(r["problem"], {}).setdefault(r["algorithm"], []).append(references.regret(r.get("objective"), to, r["status"]))
            note = " ".join(str(r.get("error") or r.get("note") or "").split()).replace(",", ";")[-300:]
            lines.append(",".join([r["problem"], r["algorithm"], str(r["instance"]), r["status"], *(num(x, ".4g") for x in reg),
                                   num(r.get("objective"), ".10g"), num(best.get(k), ".10g"), num(r.get("reference"), ".10g"),
                                   num(r.get("time_s"), ".4g"), note]))
        for n in dict.fromkeys(n for n, _ in pairs):
            means = {a: statistics.mean(v) for a, v in scored.get(n, {}).items()}
            if not means:
                lines.append(f"# {n}: no scored run, so no preview")
                continue
            a = min(means, key=means.get)
            to = "the lower bound" if bound(n) else "the best found"
            lines.append(f"# {n}: headroom check: the strongest opponent here, {a}, has a mean regret of {means[a]:.4g} to {to}; "
                         f"at least {h} is needed: {'passes' if means[a] >= h else 'fails'}")
            pairs_short = {(r["problem"], r["instance"]): (r["solver_short"], r["reference"]) for r in runs if r["problem"] == n
                           and isinstance(r.get("solver_short"), (int, float)) and isinstance(r.get("reference"), (int, float))}
            if pairs_short:
                gain = statistics.mean((s_ - ref) / max(abs(ref), 1e-12) for s_, ref in pairs_short.values())
                verdict = (f"fails already: at most {high:.0%} is allowed" if gain > high else
                           f"passes the lower limit of {low:.1%}; the upper limit of {high:.0%} is checked against the long runs"
                           if gain >= low else f"below {low:.1%} here: the long runs must gain more, or the check fails")
                lines.append(f"# {n}: interval check: your solver with {self.sys.cfg['reference_time'][0]} times the algorithms' time gains {gain:.2%} over "
                             f"a run with their time; the league's long runs gain at least as much: {verdict}")
        lines.append("# best: the lowest objective found on the instance here, by your solver or an opponent, as minimised inside the "
                     "league; reference: your solver's (or, in a built-in type, the outside solver's) result with more time. "
                     "The league's best known comes from long runs, so its regrets are at least as large as these")
        return "\n".join(lines)


class BenchDesk(Desk):
    def __init__(self, system, side, t, end):
        super().__init__(system, "bench", t, system.cfg["bench"]["per_round"], end)
        self.side = side

    def _run(self, args, number):
        home, rel = self.sys.side[self.side].resolve(), str(args.get("script") or "")
        p = (home / rel).resolve()
        if not (p.suffix == ".py" and p.is_file() and any(p.is_relative_to(home / d) for d in ("kb", "outbox"))):
            raise Refused(f"{rel[:80]!r} is not a .py file under kb/ or outbox/")
        code = p.read_text(encoding="utf-8", errors="replace")
        mods, errors = modules.resolve(code, home / "kb", lint.ALLOWED_IMPORTS)
        own = modules.names(mods)
        errors += lint.scan_code("bench", code, own) + [f"kb/{m}: {e}" for m, t in mods.items() for e in lint.scan_code("module", t, own)]
        if errors:
            raise Refused("; ".join(errors))
        seconds = self._seconds()
        res = self.sys.job("bench", f"r{self.t:05d}b{self.side[0]}{number}",
                           {"mode": "bench", "code": modules.pack(code, mods), "seconds": seconds - BENCH_START_S}, seconds,
                           stop_at=self.end, poll_s=self.cfg["poll_s"])["bench"]
        if res["status"] != "ok":
            return f"{rel} did not run: {res.get('error', '')}"
        value = json.dumps(res["value"])
        return (f"{rel} ran for {res['time_s']:.1f} s{'; ' + res['note'] if res['note'] else ''}.\n"
                f"main() returned{' (cut to 20000 characters)' if len(value) > 20000 else ''}:\n{value[:20000]}\n"
                f"It printed{' (the last 8000 characters)' if res['cut'] else ''}:\n{res['printed']}")
