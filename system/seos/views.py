"""The score tables agents read, computed from the result rows."""
import csv
import io
import statistics

from . import ids
from .library import IN_USE

SCORED = ("ok", "failed")
NGAP_CAP = 2.0
PAIR_FIELDS = ["round", "evaluation", "problem", "algorithm", "runs", "failed", "not_scored", "median_gap", "lowest_gap",
               "highest_gap", "median_ngap", "gap10", "gap50", "time_s", "legitimate", "note"]


def normalize(rows, first):
    """ngap: the gap in units of that of the type's first algorithm {type: id} on the same instance: 0 = as good as the
    reference, 1 = as good as the first algorithm. Unlike the gap it does not change when a type adds a constant to its
    objective. None where the first algorithm was not scored or not worse than the reference."""
    simple = {(r["problem"], r["instance"]): r["objective"] for r in rows
              if r["status"] == "ok" and r["algorithm"] == first.get(ids.class_of(r["problem"]))}
    for r in rows:
        s, ref = simple.get((r["problem"], r["instance"])), r.get("reference")
        if r["status"] in SCORED and s is not None and ref is not None and s - ref > 1e-9 * max(1.0, abs(ref)):
            r["ngap"] = NGAP_CAP if r["status"] == "failed" else max(-1.0, min(NGAP_CAP, (r["objective"] - ref) / (s - ref)))
    return rows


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
                       "highest_gap": float(max(r["gap"] for r in scored)), "median_ngap": float(median("ngap")), "gap10": float(median("gap10")),
                       "gap50": float(median("gap50")), "time_s": float(median("time_s"))} if scored else {}))
    return out


def scores(rows, legitimate):
    return table(PAIR_FIELDS, [r | {"legitimate": legitimate(r)} for r in pairs(rows)])


def history(rows, legitimate, lines=160):
    """Median gap per round, evaluation and class."""
    groups = {}
    for r in rows:
        if r["status"] in SCORED and legitimate(r):
            groups.setdefault((r["round"], r["evaluation"], ids.class_of(r["problem"])), []).append(r)
    out = ["round,evaluation,class,runs,median_gap,median_ngap,failed"]
    for (t, ev, cls), g in sorted(groups.items())[-lines:]:
        ngap = [r["ngap"] for r in g if r.get("ngap") is not None]
        out.append(f"{t},{ev},{cls},{len(g)},{statistics.median(r['gap'] for r in g):.4f},"
                   f"{f'{statistics.median(ngap):.4f}' if ngap else ''},{sum(r['status'] == 'failed' for r in g)}")
    return "\n".join(out) + "\n"


def yardstick(rows, legitimate, seeds, new_by_round):
    """Per round and class: older problems drawn at random, solved by the new algorithms, the ones before them and the
    class's first algorithm, on the same instances. Only instances on which the first algorithm was scored count."""
    cells = {}
    for r in rows:
        if r["evaluation"] == "yardstick" and r["status"] in SCORED and legitimate(r):
            cells.setdefault((r["round"], ids.class_of(r["problem"])), {}).setdefault((r["problem"], r["instance"]), {})[r["algorithm"]] = r["gap"]
    out = []
    for (t, cls), by_instance in sorted(cells.items()):
        group = {"first": {}, "previous": {}, "new": {}}
        for instance, gaps in by_instance.items():
            if not any(a in seeds for a in gaps):
                continue
            for a, gap in gaps.items():
                kind = "first" if a in seeds else "new" if a in new_by_round.get(t, ()) else "previous"
                group[kind].setdefault(a, {})[instance] = gap
        if not group["first"]:
            continue
        base = next(iter(group["first"].values()))
        row = {"round": t, "class": cls, "old_problems": len({p for p, _ in base}), "instances": len(base)}
        for kind, algorithms in group.items():
            if algorithms:
                best = min(algorithms, key=lambda a: statistics.mean(algorithms[a].values()))
                row[f"{kind}_mean_gap"] = float(statistics.mean(algorithms[best].values()))
                if kind == "new":
                    shared = [(g, base[i]) for i, g in algorithms[best].items() if i in base]
                    row |= {"new_better": sum(g < b - 1e-9 for g, b in shared), "new_worse": sum(g > b + 1e-9 for g, b in shared)}
        out.append(row)
    return out


YARDSTICK_FIELDS = ["round", "class", "old_problems", "instances", "first_mean_gap", "previous_mean_gap", "new_mean_gap", "new_better", "new_worse"]


TYPE_FIELDS = ["type", "title", "structure", "since_round", "rounds_since_played", "reference_time", "problems", "algorithms",
               "first_algorithm", "first_gap", "first_answer", "first_answer_gap", "latest_answer", "latest_answer_gap"]


def types(catalogue, libraries, rows, t, reference_time):
    """Every open type: what there is of it and how far the algorithm side has come. first = the simple method it started
    with, first_answer = the algorithm side's own first entry, latest_answer = its newest. Gaps are medians over all runs.
    reference_time(type): the time of the reference solver where the league sets it."""
    last = {}
    for r in rows:
        last[ids.class_of(r["problem"])] = r["round"]
    out = []
    for c in catalogue.open():
        row = {"type": c, "title": catalogue.title(c), "structure": catalogue.structure(c),
               "since_round": catalogue.own[c]["round"] if c in catalogue.own else 0, "rounds_since_played": t - 1 - last.get(c, 0),
               "reference_time": reference_time(c) if catalogue.adjustable(c) else ""}
        mine = {side: [x for x in lib.cards.values() if x["class"] == c and x["status"] != "rejected"] for side, lib in libraries.items()}
        row |= {f"{side}s": sum(x["status"] in IN_USE and x["mode"] != "seed" for x in cards) for side, cards in mine.items()}
        answers = sorted((x for x in mine["algorithm"] if x["mode"] != "seed"), key=lambda x: x["id"])
        for name, x in (("first_algorithm", next((x for x in mine["algorithm"] if x["mode"] == "seed"), None)),
                        ("first_answer", answers[0] if answers else None), ("latest_answer", answers[-1] if answers else None)):
            if x:
                row |= {name: x["id"], "first_gap" if name == "first_algorithm" else f"{name}_gap": x["evidence"].get("median_gap", "")}
        out.append(row)
    return table(TYPE_FIELDS, out)


def experiments(records, limit=60):
    """What the Meta-Agent asked and what came out, per class and algorithm; the latest last."""
    out = []
    for e in records:
        groups = {}
        for r in e["rows"]:
            if r["status"] in SCORED:
                groups.setdefault((ids.class_of(r["problem"]), r["algorithm"]), []).append(r)
        out += [{"round": e["round"], "question": e["question"], "class": c, "algorithm": a, "problems": len({r["problem"] for r in g}),
                 "runs": len(g), "mean_gap": float(statistics.mean(r["gap"] for r in g))} for (c, a), g in groups.items()]
    return table(["round", "question", "class", "algorithm", "problems", "runs", "mean_gap"], out[-limit:])


def activity(records, sides, lines=10):
    """What each side was given and what it did with it."""
    out = ["round,side,minutes_given,minutes_used,trials_given,trials_used,minutes_left_when_trials_ran_out,new_entries,"
           "failed_first_check,new_types,types_fielded,finished"]
    for r in [r for r in records if r["round"] > 0][-lines:]:
        for s in sides:
            a = r["agents"].get(f"{s}_generator")
            if a is None:                                        # it was not asked to write
                out.append(f"{r['round']},{s},0,0,0,0,,0,0,,,paused")
                continue
            out.append(f"{r['round']},{s},{r['plan']['generation_minutes']},{a['seconds'] / 60:.1f},{r['plan']['trials']},"
                       f"{r['trials'][s]},{'' if r['trials_ran_out'].get(s) is None else r['trials_ran_out'][s]},{len(r['new_entries'][s])},{len(r['first_check_failures'][s])},"
                       f"{' '.join(r['new_types']) if s == 'problem' else ''},{' '.join(sorted({ids.class_of(i) for i in r['rosters'][s]}))},"
                       f"{a['status'] == 'ok'}")
    return "\n".join(out) + "\n"


def evidence(rows, side, other):
    """Summary of all scored runs of each entry, shown on its card."""
    groups, out = {}, {}
    for r in rows:
        if r["status"] in SCORED:
            groups.setdefault(r[side], []).append(r)
    for entry_id, rs in groups.items():
        by = {}
        for r in rs:
            by.setdefault(r[other], []).append(r["gap"])
        rank = sorted(by, key=lambda k: statistics.median(by[k]))
        out[entry_id] = {"runs": len(rs), "median_gap": round(statistics.median(r["gap"] for r in rs), 4),
                         "failed": sum(r["status"] == "failed" for r in rs), "lowest_gap_vs": rank[0], "highest_gap_vs": rank[-1]}
    return out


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
