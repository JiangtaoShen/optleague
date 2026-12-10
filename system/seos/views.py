"""The score tables agents read, computed from the result rows."""
import csv
import io
import statistics

from . import ids

SCORED = ("ok", "failed")
FIELDS = ["round", "evaluation", "problem", "algorithm", "instance", "status", "gap", "gap10", "gap50", "objective",
          "reference", "reference_source", "time_s", "legitimate", "note", "error"]


def scores(rows, legitimate):
    buf = io.StringIO()
    w = csv.DictWriter(buf, FIELDS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        r = r | {"legitimate": legitimate(r)}
        for k in ("gap", "gap10", "gap50", "objective", "reference", "time_s"):
            if isinstance(r.get(k), float):
                r[k] = f"{r[k]:.6g}"
        for k in ("note", "error"):
            r[k] = " ".join(str(r.get(k) or "").split())[-200:]
        w.writerow(r)
    return buf.getvalue()


def history(rows, legitimate, lines=120):
    """Median gap per round, evaluation and class."""
    groups = {}
    for r in rows:
        if r["status"] in SCORED and legitimate(r):
            groups.setdefault((r["round"], r["evaluation"], ids.class_of(r["problem"])), []).append(r)
    out = ["round,evaluation,class,runs,median_gap,failed"]
    for (t, ev, cls), g in sorted(groups.items())[-lines:]:
        out.append(f"{t},{ev},{cls},{len(g)},{statistics.median(r['gap'] for r in g):.4f},{sum(r['status'] == 'failed' for r in g)}")
    return "\n".join(out) + "\n"


def progress(rows, legitimate, made, last_round, bands=8):
    """Median gap by the round the problem and the algorithm were made in: the same problems against newer algorithms."""
    width = -(-(max(1, last_round) + 1) // bands)
    groups = {}
    for r in rows:
        if r["status"] in SCORED and legitimate(r):
            key = ids.class_of(r["problem"]), made[r["problem"]] // width * width, made[r["algorithm"]] // width * width
            groups.setdefault(key, []).append(r["gap"])
    out = [f"# entries grouped by the round they were made in, {width} round(s) per group",
           "class,problems_from_round,algorithms_from_round,runs,median_gap"]
    out += [f"{c},{p},{a},{len(g)},{statistics.median(g):.4f}" for (c, p, a), g in sorted(groups.items())]
    return "\n".join(out) + "\n"


def activity(records, sides, lines=10):
    """What each side was given and what it did with it."""
    out = ["round,side,minutes_given,minutes_used,trials_given,trials_used,new_entries,failed_first_check,finished"]
    for r in [r for r in records if r["round"] > 0][-lines:]:
        for s in sides:
            a = r["agents"][f"{s}_generator"]
            out.append(f"{r['round']},{s},{r['plan']['generation_minutes']},{a['seconds'] / 60:.1f},{r['plan']['trials']},"
                       f"{r['trials'][s]},{len(r['new_entries'][s])},{len(r['first_check_failures'][s])},{a['status'] == 'ok'}")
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
