"""The tables agents and people read, computed from the result rows.

The table of the league itself is in table.py.
"""
import csv
import io

from .references import regret
from .table import TIMES, UNSET, metric_of, score

INSTANCE_FIELDS = ["round", "problem", "algorithm", "instance", "status", "score", "regret", "regret10", "regret50", "objective", "best",
                   "best_improved_since", "time_s", "compile_s", "note"]


def table(fields, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: f"{v:.4g}" if isinstance(v, float) else v for k, v in r.items()})
    return buf.getvalue()


def note(r):
    return " ".join(str(r.get("error") or r.get("note") or "").split()).replace(",", ";")[-300:]


def per_instance(rows, book, sign=1):
    """One line per run on a fixed instance, named by pool and number, never by seed. sign: -1 in a type whose objective is
    maximised, so that objectives read as the statement defines them."""
    out = []
    for r in sorted(rows, key=lambda r: (r["round"], r["problem"], r["algorithm"], r["key"])):
        p, k, m = r["problem"], r["key"], metric_of(book, r["problem"]) or UNSET
        best = (book.get(p) or {"best": {}})["best"].get(k)
        known = best or r["status"] == "failed"                  # without a best known a run has no regret yet
        at = {t: regret(r.get(f), best and best["objective"], r["status"]) if known else None for t, f in TIMES.items()}
        out.append({"round": r["round"], "problem": p, "algorithm": r["algorithm"], "instance": k, "status": r["status"],
                    "score": score([at[m["time"]]], m) if known else None, "regret": at[1], "regret10": at[0.1], "regret50": at[0.5],
                    "objective": sign * r["objective"] if isinstance(r.get("objective"), (int, float)) else None,
                    "best": sign * best["objective"] if best else None,
                    "best_improved_since": best["round"] if best and best["round"] > r["round"] else "",
                    "time_s": r.get("time_s"), "compile_s": r.get("compile_s"), "note": note(r)})
    return table(INSTANCE_FIELDS, out)


TYPE_FIELDS = ["type", "title", "structure", "objective", "seconds", "since_round", "problems", "algorithms", "closed"]


def types(catalogue, libraries):
    """Every type there has been: what it is about, how many entries of each side it has, and why it was closed if it was."""
    return table(TYPE_FIELDS, [
        {"type": c, "since_round": t["round"], **{k: t[k] for k in ("title", "structure", "objective", "seconds", "closed")},
         **{f"{side}s": sum(x["class"] == c and x["status"] != "rejected" for x in lib.cards.values()) for side, lib in libraries.items()}}
        for c, t in sorted(catalogue.own.items())])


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
