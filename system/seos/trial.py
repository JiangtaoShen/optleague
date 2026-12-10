"""Trials: a generator tests drafts against the opposing roster while it writes. Never counted as scores."""
import logging
import secrets
import statistics
import threading
import time

import yaml

from . import ids, lint
from .library import CODE_FILE
from .transport import ClusterUnavailable, JobFailed

log = logging.getLogger("seos")
TURNAROUND_S = 100                  # queueing, unpacking and download of one trial
MAX_REQUESTS = 30                   # including those refused before anything ran
SEED_BELOW = 2**31                  # for generate(seed) everywhere; numpy's older generators refuse larger seeds


class Refused(Exception):
    pass


class TrialDesk:
    """Decides what a trial may run. Called from the agent's tool with the raw, untrusted arguments."""

    def __init__(self, system, side, t, opponents, allowed, end):
        self.sys, self.side, self.t, self.end = system, side, t, end
        self.opponents, self.allowed, self.cfg = list(opponents), allowed, system.cfg["trial"]
        self.used = self.requests = 0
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
            log.warning("trial did not run: %s", e)
            with self.lock:
                self.used -= 1
            text = "Not run, and not counted: the cluster does not answer."
        except JobFailed as e:
            log.warning("trial failed: %s", e)
            text = "The trial job broke down without a result."
        left = max(0.0, self.end - time.time()) / 60
        return f"{text}\nTrials left: {self.allowed - self.used}. Time left: {left:.1f} minutes."

    def _run(self, args, number):
        names = args.get("entries")
        if not isinstance(names, list) or not 1 <= len(names) <= self.cfg["max_entries"] or len(set(map(str, names))) < len(names):
            raise Refused(f"give 1 to {self.cfg['max_entries']} different entries")
        mine = {n: self._entry(n) for n in map(str, names)}
        asked = args.get("opponents") or self.opponents
        if not isinstance(asked, list) or any(i not in self.opponents for i in asked):
            raise Refused(f"opponents must come from {self.opponents}")
        pairs = [(n, o) for n, e in mine.items() for o in dict.fromkeys(asked) if ids.class_of(o) == e["class"]]
        if not pairs:
            raise Refused("no opponent of the same class; the entry will still get its contract test after you finish")
        instances = self.cfg["instances"]
        if len(pairs) * instances > self.cfg["max_runs"]:
            raise Refused(f"{len(pairs)} pairs x {instances} instances is more than {self.cfg['max_runs']} runs; name fewer entries "
                          "or opponents")
        seconds = min(self.cfg["seconds"], self.end - time.time() - TURNAROUND_S)
        if seconds < 45:
            raise Refused("too little time left for a trial; finish your entries")
        with self.lock:
            if self.used >= self.allowed:
                raise Refused("no trials left")
            self.used += 1

        lib = self.sys.lib["algorithm" if self.side == "problem" else "problem"]
        theirs = {o: {"class": ids.class_of(o), "code": lib.code(o), "tier": lib.cards[o].get("tier")} for _, o in pairs}
        problems, algorithms = (mine, theirs) if self.side == "problem" else (theirs, mine)
        for p in problems.values():
            p["tier"] = "standard" if p["tier"] == "extended" else p["tier"]        # ten times longer does not fit
        bundle = {"mode": "match", "seeds": [secrets.randbelow(SEED_BELOW) for _ in range(instances)],
                  "pairs": [["trial", n, o] if self.side == "problem" else ["trial", o, n] for n, o in pairs],
                  "problems": {k: {f: v[f] for f in ("class", "tier", "code")} for k, v in problems.items()},
                  "algorithms": {k: {f: v[f] for f in ("class", "code")} for k, v in algorithms.items()}}
        res = self.sys.job("trial", f"r{self.t:05d}t{self.side[0]}{number}", bundle, seconds,
                            stop_at=self.end, poll_s=self.cfg["poll_s"])
        return self._report(res["runs"], pairs)

    def _entry(self, name):
        lib = self.sys.lib[self.side]
        if name in lib.cards:
            return {"class": ids.class_of(name), "code": lib.code(name), "tier": lib.cards[name].get("tier")}
        out = (self.sys.side[self.side] / "outbox").resolve()
        d = (out / name).resolve()
        if d.parent != out or not d.is_dir():
            raise Refused(f"{name[:60]!r} is neither a folder in outbox/ nor an ID from your library")
        try:
            meta = lint.read_card(d / "card.yaml")
            code = (d / CODE_FILE[self.side]).read_text(encoding="utf-8")
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise Refused(f"{name}: cannot read card.yaml or {CODE_FILE[self.side]} ({type(e).__name__})")
        errors = lint.check_draft(self.side, meta, code, None, lib, self.sys.sealed)
        if errors:
            raise Refused(f"{name}: " + "; ".join(errors))
        return {"class": meta["class"], "code": code, "tier": meta.get("tier")}

    def _report(self, runs, pairs):
        lines = ["entry,opponent,instance,status,gap,gap10,gap50,time_s,measured_against,note"]
        own, opp = ("problem", "algorithm") if self.side == "problem" else ("algorithm", "problem")
        for r in sorted(runs, key=lambda r: (r[own], r[opp], r["instance"])):
            num = [f"{r[k]:.4g}" if isinstance(r.get(k), float) else "" for k in ("gap", "gap10", "gap50", "time_s")]
            against = {"solver": "reference", "best_found": "best run of this trial"}.get(r.get("reference_source"), "")
            note = " ".join(str(r.get("error") or r.get("note") or "").split()).replace(",", ";")[-300:]
            lines.append(",".join([r[own], r[opp], str(r["instance"]), r["status"], *num, against, note]))
        for n in dict.fromkeys(n for n, _ in pairs):
            g = [r["gap"] for r in runs if r[own] == n and r.get("gap") is not None]
            lines.append(f"# {n}: median gap {statistics.median(g):.4g} over {len(g)} runs" if g else f"# {n}: no scored run")
        if any(r.get("reference_source") == "best_found" for r in runs):
            lines.append("# 'best run of this trial' means that a run here beat the reference solver")
        return "\n".join(lines)
