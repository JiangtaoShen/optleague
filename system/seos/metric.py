"""The one yardstick of the league, and what a metric makes of it.

The gap of a run is how far its objective f stays behind s, what the problem side's own solver.py reached on the same instance:
(f - s) / |s|, between -1 and 1. The algorithm side lowers gaps, the problem side opens them. s is measured once, when a problem
comes, so a gap never changes.

A metric is what the Meta-Agent sets for a side in a round: {entry of the other side: rule}, with a rule of three parts:
  weight  how much the entry counts; the weights of a side sum to 1
  at      1, 0.5 or 0.1: the share of the time limit at which the solution of a run counts
  over    mean of all instances, or worst: the mean of the WORST largest gaps
The number a side works on is the weighted mean of the gaps so measured.
"""
import statistics

TIMES = {1: "objective", 0.5: "objective50", 0.1: "objective10"}
OVER = ("mean", "worst")
WORST = 3                       # instances that count under "worst"
DEFAULT = {"at": 1, "over": "mean"}
IN_WORDS = {1: "at the end of the time", 0.5: "after half of the time", 0.1: "after a tenth of the time",
            "mean": "mean of all instances", "worst": f"mean of the {WORST} worst instances"}


def gap(run, solver, at=1):
    """The gap of a run; None if it is no result (not run, or N/A) or the solver has none."""
    if run["status"] not in ("ok", "failed") or solver is None:
        return None
    f = run.get(TIMES[at]) if run["status"] == "ok" else None
    return 1.0 if f is None else max(-1.0, min(1.0, (f - solver) / max(abs(solver), 1e-12)))


def over(gaps, rule):
    """The gap on a problem from those on its instances."""
    return statistics.mean(sorted(gaps, reverse=True)[:WORST] if rule["over"] == "worst" else gaps)


def weighted(pairs):
    """The mean of [(weight, value)], whatever the weights sum to; None of nothing."""
    return sum(w * v for w, v in pairs) / sum(w for w, _ in pairs) if pairs else None


def in_words(rule):
    return f"weight {rule['weight']:g}, gap {IN_WORDS[rule['at']]}, {IN_WORDS[rule['over']]}"
