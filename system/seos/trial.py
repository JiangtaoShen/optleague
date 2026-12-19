"""Runs the agents ask for themselves. Never counted as scores.

Trials: a generator tests drafts against the opponents of this round while it writes.
Benches: a generator runs a script of its own, e.g. to test a tool or to measure on instances.
Experiments: the Meta-Agent plays any entries of the two libraries against each other to check a suspicion.
"""
import json
import logging
import secrets
import statistics
import threading
import time

import yaml

from . import ids, lint, modules, outbox, views
from .library import CODE_FILE, OTHER
from .transport import ClusterUnavailable, JobFailed

log = logging.getLogger("seos")
TURNAROUND_S = 100                  # queueing, unpacking and download of one trial
BENCH_START_S = 40                  # of a bench job, for the sandbox and the import of the script
BROKE_OFF = {"OUT_OF_MEMORY": "the job as a whole ran out of memory",            # what the code in it may have caused
             "TIMEOUT": "the job as a whole ran past its time limit",
             "FAILED": "the worker that runs the entries stopped with an error"}
MAX_REQUESTS = 30                   # including those refused before anything ran
PLURAL = {"trial": "trials", "bench": "benches", "experiment": "experiments"}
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
            raise Refused(f"too little time left for this; finish your {'plan' if self.kind == 'experiment' else 'entries'}")
        with self.lock:
            if self.used >= self.allowed:
                raise Refused(f"no {PLURAL[self.kind]} left")
            self.used += 1
            if self.used == self.allowed:
                self.ran_out = round((self.end - time.time()) / 60, 1)
        return seconds

    def _play(self, number, letters, pairs, problems, algorithms, instances, seconds):
        problems = {k: v | {"tier": "standard" if v["tier"] == "extended" else v["tier"]} for k, v in problems.items()}     # ten times longer does not fit
        bundle = {"mode": "match", "seeds": [secrets.randbelow(SEED_BELOW) for _ in range(instances)],
                  "pairs": [[self.kind, p, a] for p, a in pairs],
                  "problems": problems, "algorithms": algorithms}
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
        instances = self.cfg["instances"]
        if len(pairs) * instances > self.cfg["max_runs"]:
            raise Refused(f"{len(pairs)} pairs x {instances} instances is more than {self.cfg['max_runs']} runs; name fewer entries "
                          "or opponents")
        seconds = self._seconds()
        theirs |= {o: self.sys.bundle(other, o) for _, o in pairs if o not in theirs}
        problems, algorithms = (mine, theirs) if self.side == "problem" else (theirs, mine)
        runs = self._play(number, f"t{self.side[0]}", [(n, o) if self.side == "problem" else (o, n) for n, o in pairs],
                          problems, algorithms, instances, seconds)
        return self._report(runs, pairs)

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
        errors = lint.check_draft(self.side, draft, lib, self.sys.types, self.sys.cfg["new_types"],
                                 self.sys.shelf_check(self.side, during_call=True))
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

    def _report(self, runs, pairs):
        lines = ["entry,opponent,instance,status,gap,gap10,gap50,objective,reference,time_s,note"]
        own, opp = ("problem", "algorithm") if self.side == "problem" else ("algorithm", "problem")
        for r in sorted(runs, key=lambda r: (r[own], r[opp], r["instance"])):
            num = [f"{r[k]:.4g}" if isinstance(r.get(k), float) else "" for k in ("gap", "gap10", "gap50")] + \
                  [f"{r[k]:.10g}" if isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool) else ""
                   for k in ("objective", "reference")] + \
                  [f"{r['time_s']:.4g}" if isinstance(r.get("time_s"), float) else ""]
            note = " ".join(str(r.get("error") or r.get("note") or "").split()).replace(",", ";")[-300:]
            lines.append(",".join([r[own], r[opp], str(r["instance"]), r["status"], *num, note]))
        for n in dict.fromkeys(n for n, _ in pairs):
            g = [r["gap"] for r in runs if r[own] == n and r.get("gap") is not None]
            lines.append(f"# {n}: median gap {statistics.median(g):.4g} over {len(g)} runs" if g else f"# {n}: no scored run")
        lines.append("# objective: this run's cost or value; reference: what its gap is measured against, the reference solver's "
                     "value on the same instance")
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


class ExperimentDesk(Desk):
    def __init__(self, system, t, allowed, end):
        super().__init__(system, "experiment", t, allowed, end)
        self.done = []

    def _run(self, args, number):
        question = " ".join(str(args.get("question") or "").split())[:300]
        if not question:
            raise Refused("say in `question` what you want to find out")
        mine = {side: self._entries(side, args.get(f"{side}s")) for side in ("problem", "algorithm")}
        pairs = [(p, a) for p in mine["problem"] for a in mine["algorithm"] if ids.class_of(p) == ids.class_of(a)]
        if not pairs:
            raise Refused("no problem and algorithm of the same class")
        asked = args.get("instances", 2)
        instances = min(self.cfg["instances"], max(1, asked)) if isinstance(asked, int) else 2
        if len(pairs) * instances > self.cfg["max_runs"]:
            raise Refused(f"{len(pairs)} pairs x {instances} instances is more than {self.cfg['max_runs']} runs")
        rows = self._play(number, "x", pairs, mine["problem"], mine["algorithm"], instances, self._seconds())
        with self.lock:
            self.done.append({"round": self.t, "question": question, "rows": rows})
        return self._report(rows)

    def _entries(self, side, names):
        lib = self.sys.lib[side]
        names = list(dict.fromkeys(map(str, names))) if isinstance(names, list) else []
        if not 1 <= len(names) <= self.cfg["max_entries"]:
            raise Refused(f"give 1 to {self.cfg['max_entries']} {side}s")
        unknown = [n[:60] for n in names if not lib.playable(n)]
        if unknown:
            raise Refused(f"not in the {side} library, or illegitimate: {', '.join(unknown)}")
        return {n: self.sys.bundle(side, n) for n in names}

    @staticmethod
    def _report(rows):
        out, by = [views.table(["problem", "algorithm", "runs", "failed", "not_scored", "median_gap", "lowest_gap", "highest_gap",
                                "time_s", "note"], views.pairs(rows)).rstrip()], {}
        scored = [r for r in rows if r["status"] in views.SCORED]
        by_instance = {}
        for r in scored:
            by_instance.setdefault((r["problem"], r["instance"]), {})[r["algorithm"]] = r["gap"]
        for (_, _), gaps in by_instance.items():
            for a, gap in gaps.items():
                by.setdefault(a, []).append((gap, gap <= min(gaps.values()) + 1e-9))
        out += [f"# {a}: mean gap {statistics.mean(g for g, _ in v):.4g} over {len(v)} runs, best or equal best on {sum(b for _, b in v)}"
                for a, v in sorted(by.items(), key=lambda x: statistics.mean(g for g, _ in x[1]))]
        return "\n".join(out)
