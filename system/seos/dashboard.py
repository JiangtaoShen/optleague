"""What the Meta-Agent reads before it plans: per type, who met whom and how far each run stayed from the best solution
known for its instance (the regret), how each type is moving, and how the league as a whole is being steered.

Computed from the result rows, the round records and the library cards. Nothing here decides anything: the plateau and
headroom columns are signals the Meta-Agent may overrule with a reason.

  regret      (objective - best known) / |best known| on the run's instance, in [0, 1]; a failed run counts 1. The best
              known is the lowest objective ever seen on the instance, the reference included. Every objective is
              minimised inside the system. When a better solution turns up, past regrets grow: they are recomputed each time.
  L_T         a type's frontier: the mean over its problems of the lowest mean regret any algorithm (not the type's
              first, simple one) has reached on the problem.
  iteration   a round in which the algorithm side added an algorithm to the type.
  progress    by how much an iteration lowered the frontier on the problems that were there before it.
  headroom    on a new problem, the lowest mean regret of the algorithms that were there before it: what the problem
              side left the algorithm side to win. For the first problems of a new type, that of the type's first algorithm.

python -m seos.dashboard runs/<name> [--out DIR] [--round T] writes the tables as CSV files and prints a summary.
"""
import argparse
import csv
import difflib
import io
import pathlib
import statistics


SCORED = ("ok", "failed")
CAP = 1.0
H = 0.05                # headroom a new problem must leave the strongest algorithms (the league passes references.headroom)
M = 3                   # iterations without progress before a type looks settled
RELATIVE = 0.10         # progress must also be at least this share of the frontier it starts from
FLOOR = 0.001           # below this a change in regret is not progress, however quiet the measurements
WINDOW = 10             # rounds over which the deviation indicators are taken


def _mean(xs):
    xs = list(xs)
    return statistics.mean(xs) if xs else None


def _csv(fields, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: f"{v:.4f}" if isinstance(v, float) else "" if v is None else v for k, v in r.items()})
    return buf.getvalue()


# ---------- entries ----------
def entries_of(libraries, book=None):
    """{id: card fields that matter here} from {"problem": Library, "algorithm": Library}. book (references.Book): a problem
    that failed one of its checks of admission is marked; it plays on but does not count (counts=False)."""
    def counts(i):
        checks = ((book.get(i) or {}).get("checks", {}) if book else {})
        return all(c.get("passed") is not False for c in checks.values())
    return {i: {"side": side, "class": c["class"], "round": c.get("round", 0), "status": c["status"], "mode": c.get("mode", ""),
                "tier": c.get("tier", ""), "counts": side == "algorithm" or counts(i)}
            for side, lib in libraries.items() for i, c in lib.cards.items()}


def _problem_counts(e):
    """A problem that counts for the frontier and the scores: not rejected and through its checks of admission."""
    return e["status"] != "rejected" and e.get("counts", True)


def _counts(e):
    """An algorithm that plays for the type's frontier: not rejected and not the type's first, simple one."""
    return e["status"] != "rejected" and e["mode"] != "seed"


# ---------- regret ----------
def known_best(rows, entries, extra=None):
    """{instance_hash: lowest objective seen}, references included, entries judged illegitimate left out. extra: more
    best known values by instance hash, such as the long references of references.Book."""
    best = dict(extra or {})
    for r in rows:
        if any(entries.get(r[s], {}).get("status") == "rejected" for s in ("problem", "algorithm")):
            continue
        for v in (r.get("reference"), r.get("objective") if r["status"] == "ok" else None):
            if isinstance(v, (int, float)) and (r["instance_hash"] not in best or v < best[r["instance_hash"]]):
                best[r["instance_hash"]] = v
    return best


def regret(r, best):
    if r["status"] == "failed":
        return CAP
    b = best[r["instance_hash"]]
    return max(0.0, min(CAP, (r["objective"] - b) / max(abs(b), 1e-12)))


def scored(rows, entries, best=None):
    """The rows that count, each with its regret, from both sides' entries that are known and not rejected.
    best: {instance_hash: objective} to take the best known from, or None to take it from the rows alone."""
    best = known_best(rows, entries) if best is None else best
    out = []
    for r in rows:
        p, a = entries.get(r["problem"]), entries.get(r["algorithm"])
        if r["status"] in SCORED and p and a and "rejected" not in (p["status"], a["status"]) and r["instance_hash"] in best:
            out.append(r | {"regret": regret(r, best), "class": p["class"]})
    return out


def _cells(rows):
    """{(problem, algorithm): [regrets]}."""
    out = {}
    for r in rows:
        out.setdefault((r["problem"], r["algorithm"]), []).append(r["regret"])
    return out


def noise(rows):
    """How much the regret of one algorithm on one instance varies between runs: the median spread where it was run more
    than once. None where nothing was run twice."""
    runs = {}
    for r in rows:
        if r["status"] == "ok":
            runs.setdefault((r["algorithm"], r["instance_hash"]), []).append(r["regret"])
    spreads = [max(v) - min(v) for v in runs.values() if len(v) > 1]
    return statistics.median(spreads) if spreads else None


# ---------- match tables ----------
MATCH_FIELDS = ["type", "problem", "problem_round", "algorithm", "algorithm_round", "first_algorithm", "runs", "failed",
                "mean_regret", "last_round"]


def matches(rows, entries):
    """One line per pair that has met, over all rounds."""
    groups = {}
    for r in rows:
        groups.setdefault((r["problem"], r["algorithm"]), []).append(r)
    out = []
    for (p, a), g in sorted(groups.items(), key=lambda x: (entries[x[0][0]]["class"], x[0])):
        out.append({"type": entries[p]["class"], "problem": p, "problem_round": entries[p]["round"], "algorithm": a,
                    "algorithm_round": entries[a]["round"], "first_algorithm": entries[a]["mode"] == "seed", "runs": len(g),
                    "failed": sum(r["status"] == "failed" for r in g), "mean_regret": _mean(r["regret"] for r in g),
                    "last_round": max(r["round"] for r in g)})
    return out


def matrix(rows, entries, cls):
    """The type's problems against its algorithms, the mean regret in each cell that has been played; entries that are
    rejected are left out, retired ones marked. What the Meta-Agent reads to choose opponents."""
    cells = {k: _mean(v) for k, v in _cells([r for r in rows if r["class"] == cls]).items()}
    mine = lambda side: sorted((i for i, e in entries.items() if e["class"] == cls and e["side"] == side and e["status"] != "rejected"),
                               key=lambda i: (entries[i]["round"], i))
    label = lambda i: f"{i}{' (retired)' if entries[i]['status'] == 'retired' else ''}{' (first)' if entries[i]['mode'] == 'seed' else ''}"
    algorithms = mine("algorithm")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["problem \\ algorithm", *map(label, algorithms)])
    for p in mine("problem"):
        w.writerow([label(p), *("" if (p, a) not in cells else f"{cells[p, a]:.4f}" for a in algorithms)])
    return buf.getvalue()


# ---------- how a type moves ----------
def frontier(rows, entries, problems):
    """L_T on these problems: the mean over them of the lowest mean regret a counting algorithm has reached. None where
    no counting algorithm has played any of them."""
    cells = _cells([r for r in rows if r["problem"] in problems and _counts(entries[r["algorithm"]])])
    lowest = {}
    for (p, _), v in cells.items():
        lowest[p] = min(lowest.get(p, CAP), statistics.mean(v))
    return _mean(lowest.values())


def strongest(rows, entries, cls):
    """The algorithm with the lowest mean regret over the type's problems it has played, among those that have played
    at least three of them (or all, where there are fewer): (id, mean regret, problems played)."""
    per = {}
    for r in rows:
        if r["class"] == cls and _counts(entries[r["algorithm"]]):
            per.setdefault(r["algorithm"], {}).setdefault(r["problem"], []).append(r["regret"])
    need = min(3, len({p for ps in per.values() for p in ps}))
    ranked = sorted((statistics.mean(statistics.mean(v) for v in ps.values()), a, len(ps)) for a, ps in per.items() if len(ps) >= need)
    return (ranked[0][1], ranked[0][0], ranked[0][2]) if ranked else (None, None, 0)


def headroom(rows, entries, p):
    """What a problem left the algorithm side to win, from the runs on it of the counting algorithms older than it, or,
    where there are none, of the type's first algorithm:
      headroom      the lowest mean regret of one of them, failures counted as 1;
      quality_room  the same over their runs that gave a valid solution: how much worse the solutions were, apart
                    from the code breaking. A problem that only breaks old code is won back by a fix, not by a better method;
      failed_share  the share of their runs that failed.
    None where neither has played it."""
    t = entries[p]["round"]
    mine = [r for r in rows if r["problem"] == p]
    for basis, picks in (("older algorithms", lambda e: _counts(e) and e["round"] < t), ("first algorithm", lambda e: e["mode"] == "seed")):
        runs = [r for r in mine if picks(entries[r["algorithm"]])]
        if runs:
            ok = [r for r in runs if r["status"] == "ok"]
            return {"headroom": min(statistics.mean(v) for v in _cells(runs).values()),
                    "quality_room": min(statistics.mean(v) for v in _cells(ok).values()) if ok else None,
                    "failed_share": 1 - len(ok) / len(runs), "basis": basis}
    return {"headroom": None, "quality_room": None, "failed_share": None, "basis": ""}


def iterations(rows, entries, cls):
    """One line per round in which the algorithm side added to the type: the frontier, before and after the round, on the
    problems that were there before and that the new algorithms met (a type with many problems does not dilute it), and
    how well the new algorithms did in their first match."""
    rounds = sorted({e["round"] for e in entries.values() if e["class"] == cls and e["side"] == "algorithm" and _counts(e)})
    out = []
    for t in rounds:
        before = {i for i, e in entries.items() if e["class"] == cls and e["side"] == "problem" and _problem_counts(e) and e["round"] < t}
        new = {i for i, e in entries.items() if e["class"] == cls and e["side"] == "algorithm" and _counts(e) and e["round"] == t}
        played = {r["problem"] for r in rows if r["algorithm"] in new and r["round"] == t} & before or before   # what they met
        l0 = frontier([r for r in rows if r["round"] < t], entries, played)
        l1 = frontier([r for r in rows if r["round"] <= t], entries, played)
        first = [r["regret"] for r in rows if r["algorithm"] in new and r["round"] == t]
        out.append({"type": cls, "round": t, "new_algorithms": len(new), "problems_before": len(before), "frontier_before": l0,
                    "frontier_after": l1, "progress": None if l0 is None or l1 is None else l0 - l1, "first_match_regret": _mean(first)})
    return out


PROBLEM_FIELDS = ["type", "problem", "round", "tier", "counts", "headroom", "quality_room", "failed_share", "basis", "meets_h", "meets_h_by_quality",
                  "answer_round", "answer_regret"]


def answer(rows, entries, p):
    """How well the algorithm side's first answer to a problem did: in the first round in which algorithms written after
    the problem played it (those of its own round were written without seeing it), the lowest mean regret of one of them.
    A problem closed by its first answer asked for no iteration. (None, None) where none has played it yet."""
    t = entries[p]["round"]
    runs = [r for r in rows if r["problem"] == p and _counts(entries[r["algorithm"]]) and entries[r["algorithm"]]["round"] > t]
    if not runs:
        return None, None
    first = min(r["round"] for r in runs)
    return first, min(statistics.mean(v) for v in _cells([r for r in runs if r["round"] == first]).values())


def problems(rows, entries, least=H):
    out = []
    for p, e in sorted(entries.items(), key=lambda x: (x[1]["class"], x[1]["round"], x[0])):
        if e["side"] == "problem" and e["status"] != "rejected" and e["mode"] != "seed":
            h = headroom(rows, entries, p)
            out.append({"type": e["class"], "problem": p, "round": e["round"], "tier": e.get("tier", ""), "counts": e.get("counts", True)} | h
                       | {"meets_h": "" if h["headroom"] is None else h["headroom"] >= least,
                          "meets_h_by_quality": "" if h["quality_room"] is None else h["quality_room"] >= least}
                       | dict(zip(("answer_round", "answer_regret"), answer(rows, entries, p))))
    return out


TYPE_FIELDS = ["type", "born", "state", "problems", "algorithms", "iterations", "problem_rounds", "frontier",
               "strongest", "strongest_regret", "strongest_played", "progress_last", "progress_recent", "noise", "threshold",
               "first_answer_regret", "last_first_match_regret", "mean_headroom", "problems_meeting_h", "mean_quality_room",
               "problems_meeting_h_by_quality", "mean_answer_regret", "reference_beaten", "rounds_since_iteration",
               "rounds_since_new_problem", "plateau_signal", "measured_on"]


def reference_beaten(rows):
    """The share of instances on which some algorithm found a better solution than the reference: near 1, the reference
    is too weak to tell how far from good the algorithms are."""
    best, ref = {}, {}
    for r in rows:
        if r["status"] == "ok" and isinstance(r.get("reference"), (int, float)):
            h = r["instance_hash"]
            best[h], ref[h] = min(best.get(h, r["objective"]), r["objective"]), r["reference"]
    return _mean(best[h] < ref[h] - 1e-9 * max(1.0, abs(ref[h])) for h in best)


def type_status(rows, entries, cls, t, born=0, state="open", held=(), h=H):
    """One line per type at round t (rows of rounds after t are left out by the caller). The frontier, the iterations and
    the plateau signal are measured on the held-out instances where the type has runs on them (held), else on the rest."""
    mine = [r for r in rows if r["class"] == cls]
    basis = [r for r in held if r["class"] == cls] or mine
    ent = {i: e for i, e in entries.items() if e["class"] == cls and e["status"] != "rejected"}
    probs = [i for i, e in ent.items() if e["side"] == "problem" and e["mode"] != "seed" and _problem_counts(e)]
    algs = [i for i, e in ent.items() if e["side"] == "algorithm" and _counts(e)]
    its = iterations(basis, entries, cls)
    a, a_regret, a_played = strongest(mine, entries, cls)
    sd = noise(basis)
    l_now = frontier(basis, entries, set(probs) | {i for i, e in ent.items() if e["side"] == "problem" and e["mode"] == "seed"})
    rooms = [(entries[p]["round"], headroom(mine, entries, p)) for p in probs]
    quality = [h["quality_room"] for _, h in rooms if h["quality_room"] is not None]
    rooms = [(r, h["headroom"]) for r, h in rooms if h["headroom"] is not None]
    signal, threshold = "", None
    recent = [x for x in its if x["progress"] is not None][-M:]
    if len(recent) == M:
        threshold = max(sd or 0.0, FLOOR, RELATIVE * (recent[0]["frontier_before"] or 0.0))
        stalled = all(x["progress"] < max(sd or 0.0, FLOOR, RELATIVE * x["frontier_before"]) for x in recent)
        # the problem side widens the gap with problems the algorithm side's first answer did not close
        widened = any(x is not None and x >= h for p in probs if entries[p]["round"] >= recent[0]["round"]
                      for x in [answer(mine, entries, p)[1]])
        signal = "plateau" if stalled and not widened else "moving" if not stalled else "algorithms stalled, problems widening"
    rounds_alg = [x["round"] for x in its]
    rounds_prob = sorted({entries[p]["round"] for p in probs})
    return {"type": cls, "born": born, "state": state, "problems": len(probs), "algorithms": len(algs), "iterations": len(its),
            "problem_rounds": len(rounds_prob), "frontier": l_now, "strongest": a, "strongest_regret": a_regret,
            "strongest_played": a_played, "progress_last": recent[-1]["progress"] if recent else None,
            "progress_recent": " ".join(f"{x['progress']:+.4f}" for x in recent), "noise": sd, "threshold": threshold,
            "first_answer_regret": its[0]["first_match_regret"] if its else None,
            "last_first_match_regret": its[-1]["first_match_regret"] if its else None,
            "mean_headroom": _mean(x for _, x in rooms), "problems_meeting_h": sum(x >= h for _, x in rooms),
            "mean_quality_room": _mean(quality), "problems_meeting_h_by_quality": sum(q >= h for q in quality),
            "mean_answer_regret": _mean(x for x in (answer(mine, entries, p)[1] for p in probs) if x is not None),
            "reference_beaten": reference_beaten(mine),
            "rounds_since_iteration": t - rounds_alg[-1] if rounds_alg else None,
            "rounds_since_new_problem": t - rounds_prob[-1] if rounds_prob else None, "plateau_signal": signal,
            "measured_on": "holdout" if basis is not mine else "score"}


# ---------- how the league is steered ----------
DEVIATION_FIELDS = ["round", "new_problems", "new_algorithms", "new_types", "entries_on_old_types",
                    "pairs_with_new_entries", "old_opponent_share", "request_similarity"]


def _requests_text(record):
    req = (record.get("plan") or {}).get("requests") or {}
    return " ".join(" ".join(v) if isinstance(v, list) else str(v) for v in (req.values() if isinstance(req, dict) else [req]))


def deviations(rows, entries, records, born):
    """One line per round. old_opponent_share: of the pairs in which an entry of this round met one of the other side,
    the share where that one was neither of this round nor the newest of its type before it: how far the league looks
    past the latest entry. request_similarity: how close this round's requests are to the nearest of the three before."""
    newest = {}                       # (side, type) -> newest entry before the round being looked at
    order = sorted(entries.items(), key=lambda x: (x[1]["round"], x[0]))
    by_round = {}
    for r in rows:
        by_round.setdefault(r["round"], set()).add((r["problem"], r["algorithm"]))
    out, texts, k = [], [], 0
    for rec in sorted(records, key=lambda r: r["round"]):
        t = rec["round"]
        while k < len(order) and order[k][1]["round"] < t:
            i, e = order[k]
            if e["status"] != "rejected":
                newest[e["side"], e["class"]] = i
            k += 1
        new = {i for i, e in entries.items() if e["round"] == t and e["mode"] != "seed"}
        pairs = [(p, a) for p, a in by_round.get(t, ()) if (p in new) != (a in new)]
        old = sum(1 for p, a in pairs for other in [a if p in new else p]
                  if newest.get((entries[other]["side"], entries[other]["class"])) != other)
        text = _requests_text(rec)
        similar = max((difflib.SequenceMatcher(None, text, x).ratio() for x in texts[-3:] if x and text), default=None)
        texts.append(text)
        out.append({"round": t, "new_problems": sum(entries[i]["side"] == "problem" for i in new),
                    "new_algorithms": sum(entries[i]["side"] == "algorithm" for i in new),
                    "new_types": len(rec.get("new_types") or []),
                    "entries_on_old_types": sum(born.get(entries[i]["class"], 0) <= t - WINDOW for i in new),
                    "pairs_with_new_entries": len(pairs), "old_opponent_share": old / len(pairs) if pairs else None,
                    "request_similarity": similar})
    return out


def indicators(devs, status, t):
    """The deviation indicators over the last WINDOW rounds, with the reminders they give."""
    last = [d for d in devs if d["round"] > t - WINDOW]
    entries = sum(d["new_problems"] + d["new_algorithms"] for d in last)
    share = [d["old_opponent_share"] for d in last if d["old_opponent_share"] is not None]
    sims = [d["request_similarity"] for d in last if d["request_similarity"] is not None]
    worked = [s["iterations"] for s in status if s["iterations"]]
    out = {"rounds": len(last), "revisit_share": sum(d["entries_on_old_types"] for d in last) / entries if entries else None,
           "old_opponent_share": _mean(share), "new_types": sum(d["new_types"] for d in last),
           "mean_iterations_per_type": _mean(worked), "request_similarity": _mean(sims)}
    reminders = []
    if out["revisit_share"] is not None and out["revisit_share"] == 0 and t >= WINDOW:
        reminders.append(f"no entry in the last {len(last)} rounds was on a type older than {WINDOW} rounds")
    if out["old_opponent_share"] is not None and out["old_opponent_share"] < 0.5:
        reminders.append(f"new entries met mostly the newest entry of the other side ({out['old_opponent_share']:.0%} older ones)")
    if out["new_types"] > 2:
        reminders.append(f"{out['new_types']} new types in {len(last)} rounds")
    if out["request_similarity"] is not None and out["request_similarity"] > 0.8:
        reminders.append(f"requests repeat those of the rounds before (similarity {out['request_similarity']:.2f})")
    settled = [s["type"] for s in status if s["plateau_signal"] == "plateau" and s["state"] == "open"]
    if settled:
        reminders.append("plateau signal: " + " ".join(settled))
    return out, reminders


# ---------- all of it ----------
def build(rows, records, entries, born, states=None, t=None, extra_best=None, holdout=(), h=H):
    """Every table at round t (the last round of the records where None): {name: CSV text} and the reminders.
    extra_best: best known values by instance hash beyond the rows, from the long references. holdout: the runs on held-out
    instances, for the frontier, the iterations and the plateau signal only."""
    t = max(r["round"] for r in records) if t is None else t
    entries = {i: e for i, e in entries.items() if e["round"] <= t}
    keep = lambda rs: [r for r in rs if r["round"] <= t and r["problem"] in entries and r["algorithm"] in entries]
    rows, held = keep(rows), keep(holdout)
    best = known_best(rows + held, entries, extra_best)
    rows, held = scored(rows, entries, best), scored(held, entries, best)
    types = sorted({e["class"] for e in entries.values()})
    basis = lambda c: [r for r in held if r["class"] == c] or [r for r in rows if r["class"] == c]
    status = [type_status(rows, entries, c, t, born.get(c, 0), (states or {}).get(c, "open"), held, h) for c in types]
    devs = deviations(rows, entries, [r for r in records if r["round"] <= t], born)
    summary, reminders = indicators(devs, status, t)
    tables = {"types": _csv(TYPE_FIELDS, status),
              "iterations": _csv(["type", "round", "new_algorithms", "problems_before", "frontier_before", "frontier_after",
                                  "progress", "first_match_regret"], [x for c in types for x in iterations(basis(c), entries, c)]),
              "problems": _csv(PROBLEM_FIELDS, problems(rows, entries, h)),
              "matches": _csv(MATCH_FIELDS, matches(rows, entries)),
              "deviations": _csv(DEVIATION_FIELDS, devs),
              "indicators": _csv(list(summary), [summary])}
    tables |= {f"matrix_{c}": matrix(rows, entries, c) for c in types}
    return tables, reminders


def load(run, t=None):
    """The tables of a run on disk at its current state."""
    from .catalogue import Catalogue
    from .classes import REGISTRY
    from .library import Library
    from .store import Store
    store = Store(run)
    libs = {side: Library(store.world / f"{side}_side" / "library", side) for side in ("problem", "algorithm")}
    cat = Catalogue(store.world / "problem_side" / "library")
    born = {c: 0 for c in REGISTRY} | {c: v["round"] for c, v in cat.own.items()}
    from .references import Book
    book = Book(store.system / "references")
    states = (store.load_state() or {}).get("type_states") or {c: "closed" for c, v in cat.own.items() if v.get("closed")}
    return build(store.read("results"), store.read("rounds"), entries_of(libs, book), born, states, t,
                 extra_best=book.best_by_hash(), holdout=store.read("holdout"), h=store.settings()["references"]["headroom"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--out", help="folder for the CSV files (default: <run>/dashboard)")
    ap.add_argument("--round", type=int, help="as at the end of this round (default: the last)")
    a = ap.parse_args()
    tables, reminders = load(a.run, a.round)
    out = pathlib.Path(a.out or pathlib.Path(a.run) / "dashboard")
    (out / "matrices").mkdir(parents=True, exist_ok=True)
    for name, text in tables.items():
        (out / "matrices" if name.startswith("matrix_") else out).joinpath(f"{name.removeprefix('matrix_')}.csv").write_text(text, encoding="utf-8")
    print(tables["indicators"], end="")
    print("\n".join(f"reminder: {r}" for r in reminders) or "no reminders")
    print(f"tables in {out}")


if __name__ == "__main__":
    main()
