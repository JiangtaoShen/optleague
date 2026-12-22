"""Runs the agents ask for themselves. Never counted as scores.

Trials: a generator tests drafts against the other side's entries while it writes. An algorithm runs on the fixed trial
instances of the problems and gets its regrets and scores as the table would give them. A problem that is still a draft has
no instances yet: fresh ones are made, on which the strongest algorithms run and, for minutes, its own solver; the regrets
there are against the best found among them.
Benches: a generator runs a script of its own, e.g. to test a tool or to measure on instances.
"""
import json
import logging
import threading
import time

import yaml

from . import ids, lint, modules, outbox, references, table
from .library import CODE_FILE, OTHER
from .transport import ClusterUnavailable, JobFailed
from .views import note

log = logging.getLogger("seos")
TURNAROUND_S = 100                  # queueing, unpacking and download of one trial
RUNS_START_S = 60                   # of a trial job, for the instances and the start of the runs
BENCH_START_S = 40                  # of a bench job, for the sandbox and the import of the script
BROKE_OFF = {"OUT_OF_MEMORY": "the job as a whole ran out of memory",            # what the code in it may have caused; the
             "TIMEOUT": "the job as a whole ran past its time limit"}             # worker catches every error of an entry
PLURAL = {"trial": "trials", "bench": "benches"}


class Refused(Exception):
    pass


class Desk:
    """Decides what may run. Called from the agent's tool with the raw, untrusted arguments."""

    def __init__(self, system, kind, t, allowed, end):
        self.sys, self.kind, self.t, self.allowed, self.end, self.cfg = system, kind, t, allowed, end, system.cfg[kind]
        self.used = 0                   # every request counts, whatever becomes of it
        self.lock = threading.Lock()

    def __call__(self, args):
        with self.lock:
            self.used += 1
            number = self.used
        try:
            if number > self.allowed:
                raise Refused(f"no {PLURAL[self.kind]} left")
            text = self._run(args if isinstance(args, dict) else {}, number)
        except Refused as e:
            text = f"Not run: {e}."
        except ClusterUnavailable as e:
            log.warning("%s did not run: %s", self.kind, e)
            text = "Not run: the cluster does not answer."
        except JobFailed as e:
            log.warning("%s failed: %s", self.kind, e)
            if e.state in BROKE_OFF:
                text = f"The {self.kind} job broke off without a result: {BROKE_OFF[e.state]}."
            else:                                       # the cluster's fault, not the code's
                text = f"Not run to the end: the cluster lost the {self.kind} job."
        left = max(0.0, self.end - time.time()) / 60
        return f"{text}\n{PLURAL[self.kind].capitalize()} left: {max(0, self.allowed - self.used)}. Time left: {left:.1f} minutes."

    def _time_left(self):
        """For the runs of a job that is to return in time."""
        return self.end - time.time() - TURNAROUND_S

    def _seconds(self, most):
        """Run time of a job that still returns in time."""
        seconds = min(most, self._time_left())
        if seconds < 45:
            raise Refused("too little time left for this; finish your entries")
        return seconds


class TrialDesk(Desk):
    def __init__(self, system, side, t, allowed, end):
        super().__init__(system, "trial", t, allowed, end)
        self.side, self.page = side, system.table()

    def _run(self, args, number):
        names, asked, other = args.get("entries"), args.get("opponents") or [], OTHER[self.side]
        if not isinstance(names, list) or not 1 <= len(names) <= self.cfg["max_entries"] or len(set(map(str, names))) < len(names):
            raise Refused(f"give 1 to {self.cfg['max_entries']} different entries")
        if not isinstance(asked, list) or not all(isinstance(i, str) and self.sys.lib[other].playable(i) for i in asked):
            raise Refused("opponents must be full IDs of entries of the other side")
        mine = {n: self._entry(n) for n in map(str, names)}
        return (self._problems if self.side == "problem" else self._algorithms)(number, mine, asked)

    def _runs(self, number, runs, most, cores=None, **bundle):
        """The rows of a trial job, in the order asked for."""
        if len(runs) > self.cfg["max_runs"]:
            raise Refused(f"{len(runs)} runs are more than the {self.cfg['max_runs']} of one trial; name fewer entries or opponents")
        seconds = self._seconds(most)
        return self.sys.job("trial", f"r{self.t:05d}t{self.side[0]}{number}", {"mode": "play", "runs": runs} | bundle, seconds, stop_at=self.end,
                            poll_s=self.cfg["poll_s"], cores=cores)["runs"]

    def _algorithms(self, number, mine, asked):
        """On the fixed trial instances, by default of the newest problems of the type, as many as fit."""
        book, keys = self.sys.book, {}
        for n, (cls, _) in mine.items():
            keys[n] = [i for i in asked if ids.class_of(i) == cls] or self.page.entries("problem", cls)[::-1]
        if not any(keys.values()):
            raise Refused("there is no problem of this type")
        per, left_out = self.sys.cfg["references"]["pools"]["trial"], []
        while not asked and sum(map(len, keys.values())) * per > self.cfg["max_runs"]:
            longest = max(keys, key=lambda n: len(keys[n]))
            left_out.append(keys[longest].pop())
        problems = list(dict.fromkeys(p for ps in keys.values() for p in ps))
        runs = self._runs(number, [{"problem": p, "algorithm": n, "key": k} for n, ps in keys.items() for p in ps for k in book.instances(p, ("trial",))],
                          self.cfg["seconds"], problems={p: {k: v for k, v in self.sys.bundle("problem", p).items() if k != "solver"} for p in problems},
                          algorithms={n: b for n, (_, b) in mine.items()}, instances={p: book.instances(p, ("trial",)) for p in problems})
        compiled = {}
        book.note_runs([r | {"round": self.t} for r in runs if r["algorithm"] in self.sys.lib["algorithm"].cards])   # drafts do not raise the bar
        lines, per_pair = ["algorithm,problem,instance,status,score,regret,regret10,regret50,time_s,compile_s,note"], {}
        for r in runs:
            best, m = book.best(r["problem"], r["key"]), table.metric_of(book, r["problem"]) or table.UNSET
            known = r["status"] == "failed" or r["status"] == "ok" and best is not None
            at = {x: references.regret(r.get(f), best, r["status"]) if known else None for x, f in table.TIMES.items()}
            if known:
                per_pair.setdefault((r["algorithm"], r["problem"]), []).append(at)
            compiled[r["algorithm"]] = max(compiled.get(r["algorithm"], 0.0), r.get("compile_s") or 0.0)
            lines.append(row(r["algorithm"], r["problem"], r["key"], r["status"], table.score([at[m["time"]]], m) if known else None,
                             at[1], at[0.1], at[0.5], r.get("time_s"), r.get("compile_s"), note(r)))
        for (n, p), at in per_pair.items():
            m = table.metric_of(book, p) or table.UNSET
            before = [v for a in self.page.strongest(ids.class_of(p), 99) if a != n and (v := self.page.cell(p, a)) is not None]
            lines.append(f"# {n} on {p}: score {table.score([x[m['time']] for x in at], m):.4g}, regret {table.mean([x[1] for x in at]):.4g} over {len(at)} "
                         f"instances (metric: {table.in_words(m)}); best score in the table, on other instances: {f'{min(before):.4g}' if before else 'none yet'}")
        lines += [f"# {n}: numba compiled for up to {s:.1f} s inside a run, which is time lost for the search; compile at import what solve() calls"
                  for n, s in compiled.items() if s >= 0.05]
        if any(r["status"] == "ok" and book.best(r["problem"], r["key"]) is None for r in runs):
            lines.append("# empty: the long references of the problem are still running and nothing is known of the instance yet")
        if left_out:
            lines.append(f"# older problems left out, name them to play them: {', '.join(dict.fromkeys(left_out))}")
        return "\n".join(lines)

    def _problems(self, number, mine, asked):
        """Against the strongest algorithms of the type, or in a new type its simple method, and long runs of the problem's own
        solver, each run on a core of its own."""
        algorithms, runs, solver = {}, [], {n: f"solver.py of {n}" for n in mine}
        most = min(60 * self.cfg["solver_minutes"], self._time_left() - RUNS_START_S)
        long = {n: max(2 * b["type"]["seconds"], most) for n, (_, b) in mine.items()}                   # at least as in the contract test
        keys = {str(i): seed for i, seed in enumerate(references.new_seeds(self.cfg["instances"]))}
        for n, (cls, b) in mine.items():
            if "simple" in b:
                them = {f"simple.py of {n}": {"code": b["simple"]}}
            else:
                them = {i: self.sys.bundle("algorithm", i) for i in [i for i in asked if ids.class_of(i) == cls] or self.page.strongest(cls, self.cfg["opponents"])}
            algorithms |= them | {solver[n]: {"code": b["solver"], "solver": True}}
            runs += [{"problem": n, "algorithm": a, "key": k} for a in them for k in keys]
            runs += [{"problem": n, "algorithm": solver[n], "key": k, "seconds": long[n], "seed": i} for k in keys for i in range(self.cfg["solver_seeds"])]
        rows = self._runs(number, runs, max(long.values()) + RUNS_START_S, min(len(runs), self.sys.cfg["match"]["cores"]),
                          problems={n: {k: b[k] for k in ("code", "type")} for n, (_, b) in mine.items()}, algorithms=algorithms,
                          instances={n: keys for n in mine})
        best = {}
        for r in rows:
            if r["status"] == "ok":
                best[r["problem"], r["key"]] = min(r["objective"], best.get((r["problem"], r["key"]), r["objective"]))
        lines, means = ["problem,algorithm,instance,status,regret,regret10,regret50,time_s,note"], {}
        for r in rows:
            known = r["status"] in table.SCORED
            at = {x: references.regret(r.get(f), best.get((r["problem"], r["key"])), r["status"]) if known else None for x, f in table.TIMES.items()}
            if known:
                means.setdefault(r["problem"], {}).setdefault(r["algorithm"], []).append(at[1])
                if "objective_short" in r:
                    means[r["problem"]].setdefault("short", []).append(references.regret(r["objective_short"], best.get((r["problem"], r["key"]))))
            lines.append(row(r["problem"], r["algorithm"], r["key"], r["status"], at[1], at[0.1], at[0.5], r.get("time_s"), note(r)))
        for n, by in means.items():
            short, own = by.pop("short", None), by.pop(solver[n], None)
            lowest = min(by, key=lambda a: table.mean(by[a]), default=None)
            lines.append(f"# {n}: " + "; ".join([
                *([f"the strongest algorithm here, {lowest}, leaves a mean regret of {table.mean(by[lowest]):.4g}"] if lowest else []),
                *([f"your solver.py, after {long[n]:.0f} s, {table.mean(own):.4g}, and {table.mean(short):.4g} after the algorithms' time"] if own and short else [])]))
        lines.append("# regret against the best found here on the instance. The league's long runs find solutions at least as good, so there it is at least as large")
        return "\n".join(lines)

    def _entry(self, name):
        """(type, what the worker needs) of an entry of the library or a draft in outbox/."""
        lib = self.sys.lib[self.side]
        if lib.playable(name):
            return ids.class_of(name), self.sys.bundle(self.side, name)
        out = (self.sys.side[self.side] / "outbox").resolve()
        d = (out / name).resolve()
        if d.parent != out or not d.is_dir():
            raise Refused(f"{name[:60]!r} is neither a folder in outbox/ nor an ID from your library")
        try:
            draft = outbox.read_draft(self.side, d, lib, readme=False)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise Refused(f"{name}: cannot read card.yaml or {CODE_FILE[self.side]} ({type(e).__name__})")
        errors = lint.check_draft(self.side, draft, lib, self.sys.types, self.sys.cfg["new_types"])
        if errors:
            raise Refused(f"{name}: " + "; ".join(errors))
        return draft["card"]["class"], self.sys.draft_bundle(self.side, draft)


def row(*values):
    return ",".join("" if v is None else f"{v:.4g}" if isinstance(v, float) else str(v) for v in values)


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
        seconds = self._seconds(self.cfg["seconds"])
        res = self.sys.job("bench", f"r{self.t:05d}b{self.side[0]}{number}",
                           {"mode": "bench", "code": modules.pack(code, mods), "seconds": seconds - BENCH_START_S}, seconds,
                           stop_at=self.end, poll_s=self.cfg["poll_s"])["bench"]
        if res["status"] != "ok":
            return f"{rel} did not run: {res.get('error', '')}"
        value = json.dumps(res["value"])
        return (f"{rel} ran for {res['time_s']:.1f} s{'; ' + res['note'] if res['note'] else ''}.\n"
                f"main() returned{' (cut to 20000 characters)' if len(value) > 20000 else ''}:\n{value[:20000]}\n"
                f"It printed{' (the last 8000 characters)' if res['cut'] else ''}:\n{res['printed']}")
