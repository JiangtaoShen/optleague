"""The tables agents and people read, computed from the result rows.

Scores in the league are regrets against the best solution known for each instance (references.py, dashboard.py). The gap
against a reference run remains only in the problem side's trials of drafts, which have no fixed instances yet.
"""
import csv
import io
import statistics

from .library import IN_USE

SCORED = ("ok", "failed")
PAIR_FIELDS = ["round", "evaluation", "problem", "algorithm", "runs", "failed", "not_scored", "median_gap", "lowest_gap",
               "highest_gap", "gap10", "gap50", "time_s", "legitimate", "note"]
INSTANCE_FIELDS = ["round", "entry", "opponent", "instance", "status", "regret", "regret10", "regret50", "objective", "best",
                   "best_improved_since", "time_s", "note"]


def table(fields, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: f"{v:.4g}" if isinstance(v, float) else v for k, v in r.items()})
    return buf.getvalue()


def pairs(rows):
    """One summary per pair of entries in one round."""
    groups = {}
    for r in rows:
        groups.setdefault((r.get("round"), r["evaluation"], r["problem"], r["algorithm"]), []).append(r)
    out = []
    for (t, ev, p, a), g in groups.items():
        scored = [r for r in g if r["status"] in SCORED]
        median = lambda k, rs=scored: statistics.median([r[k] for r in rs if isinstance(r.get(k), (int, float))] or [float("nan")])
        remark = next((str(r.get("error") or r.get("note")) for r in g if r.get("error") or r.get("note")), "")
        out.append({"round": t, "evaluation": ev, "problem": p, "algorithm": a, "runs": len(scored),
                    "failed": sum(r["status"] == "failed" for r in g), "not_scored": len(g) - len(scored), "note": " ".join(remark.split())[-200:]}
                   | ({"median_gap": float(median("gap")), "lowest_gap": float(min(r["gap"] for r in scored)),
                       "highest_gap": float(max(r["gap"] for r in scored)), "gap10": float(median("gap10")),
                       "gap50": float(median("gap50")), "time_s": float(median("time_s"))} if scored else {}))
    return out


def scores(rows, legitimate):
    return table(PAIR_FIELDS, [r | {"legitimate": legitimate(r)} for r in pairs(rows)])


def note(r):
    return " ".join(str(r.get("error") or r.get("note") or "").split()).replace(",", ";")[-300:]


def per_instance(rows, side, book, sign=1):
    """One line per run of a side's entry on a fixed instance, named by pool and number, never by seed. sign: -1 in a type
    whose objective is maximised, so that objectives read as the statement defines them."""
    other = "algorithm" if side == "problem" else "problem"
    out = []
    for r in sorted(rows, key=lambda r: (r["round"], r[side], r[other], r["pool_key"])):
        b, best = book.get(r["problem"]), book.best(r["problem"], r["pool_key"])
        since = (b or {}).get("best", {}).get(r["pool_key"], {}).get("round")
        out.append({"round": r["round"], "entry": r[side], "opponent": r[other], "instance": r["pool_key"], "status": r["status"],
                    "regret": r.get("regret"), "time_s": r.get("time_s"), "note": note(r),
                    "objective": sign * r["objective"] if isinstance(r.get("objective"), (int, float)) else None,
                    "best": sign * best if best is not None else None,
                    "best_improved_since": since if since is not None and since > r["round"] else ""}
                   | {f"regret{k}": regret_of(r.get(f"objective{k}"), best, r["status"]) for k in ("10", "50")})
    return table(INSTANCE_FIELDS, out)


def regret_of(objective, best, status):
    if status != "ok" or best is None or not isinstance(objective, (int, float)):
        return 1.0 if status == "failed" else None
    return min(1.0, max(0.0, (objective - best) / max(abs(best), 1e-12)))


def evidence(rows, side, other):
    """Summary of the scored runs of each entry, with their regrets, shown on its card."""
    groups, out = {}, {}
    for r in rows:
        if r["status"] in SCORED and r.get("regret") is not None:
            groups.setdefault(r[side], []).append(r)
    for entry_id, rs in groups.items():
        by = {}
        for r in rs:
            by.setdefault(r[other], []).append(r["regret"])
        rank = sorted(by, key=lambda k: statistics.mean(by[k]))
        out[entry_id] = {"runs": len(rs), "mean_regret": round(statistics.mean(r["regret"] for r in rs), 4),
                         "failed": sum(r["status"] == "failed" for r in rs), "lowest_regret_vs": rank[0], "highest_regret_vs": rank[-1]}
    return out


TYPE_FIELDS = ["type", "title", "structure", "objective", "seconds", "state", "since_round", "problems", "algorithms"]


def types(catalogue, libraries, states):
    """Every type there is: what it is about, its state, and how many entries of each side may play in it."""
    out = []
    for c in sorted(states):
        spec = catalogue.own.get(c, {})
        row = {"type": c, "title": catalogue.title(c), "structure": catalogue.structure(c), "objective": spec.get("objective", "minimize"),
               "seconds": spec.get("seconds", ""), "state": states[c], "since_round": catalogue.own[c]["round"] if c in catalogue.own else 0}
        row |= {f"{side}s": sum(x["class"] == c and x["status"] in IN_USE + ("retired",) for x in lib.cards.values()) for side, lib in libraries.items()}
        out.append(row)
    return table(TYPE_FIELDS, out)


def costs(by_agent, hours):
    """What the agents have cost, as a table for people."""
    total = {k: sum(a[k] for a in by_agent.values()) for k in next(iter(by_agent.values()), {})}
    rows = [("agent", "calls", "USD", "share", "USD/hour", "new input", "cached input", "output tokens")]
    for name, a in [*sorted(by_agent.items(), key=lambda x: -x[1]["usd"]), *([("total", total)] if total else [])]:
        rows.append((name, str(a["calls"]), f"{a['usd']:.2f}", f"{a['usd'] / (total['usd'] or 1):.0%}",
                     f"{a['usd'] / hours:.2f}" if hours else "-", f"{a['input_tokens'] + a['cache_creation_input_tokens']:,}",
                     f"{a['cache_read_input_tokens']:,}", f"{a['output_tokens']:,}"))
    widths = [max(map(len, column)) for column in zip(*rows)]
    lines = ["  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(row, widths))) for row in rows]
    if total.get("estimated"):
        lines.append(f"{total['estimated']} calls were stopped from outside: their USD is reckoned from the tokens seen at list prices, a lower bound.")
    if total.get("price_unknown"):
        lines.append(f"{total['price_unknown']} calls have no price: a model without one in agents.prices, or nothing seen.")
    return "\n".join(lines)


def rounds_cost(by_round, records):
    """Per round: minutes, USD per agent, USD of the run so far, and the cluster's core hours, as a table for people."""
    minutes = {r["round"]: sum(r.get("seconds", {}).values()) / 60 for r in records}
    rows, run = [("round", "minutes", "meta", "problem", "algorithm", "USD", "run USD", "core hours")], 0.0
    for t in sorted(by_round):
        c = by_round[t]
        usd = c["meta"] + c["problem"] + c["algorithm"]
        run += usd
        rows.append((str(t), f"{minutes[t]:.1f}" if t in minutes else "-", *(f"{c[k]:.2f}" for k in ("meta", "problem", "algorithm")),
                     f"{usd:.2f}", f"{run:.2f}", f"{c['core_hours']:.1f}"))
    widths = [max(map(len, column)) for column in zip(*rows)]
    return "\n".join("  ".join(c.rjust(w) for c, w in zip(row, widths)) for row in rows)
