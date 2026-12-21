"""The tables the Meta-Agent plans from, on small made-up leagues."""
import csv
import io

from seos import dashboard as d


def entry(side, t, cls="XX.T", status="active", mode="new"):
    return {"side": side, "class": cls, "round": t, "status": status, "mode": mode}


def row(t, p, a, h, objective, reference=100.0, status="ok"):
    return {"round": t, "evaluation": "2", "problem": p, "algorithm": a, "instance_hash": h, "reference": reference,
            "status": status, "objective": objective if status == "ok" else None}


def test_regret_is_taken_from_the_best_solution_known_and_grows_when_a_better_one_turns_up():
    entries = {"P": entry("problem", 0), "A": entry("algorithm", 1), "B": entry("algorithm", 2), "X": entry("algorithm", 1, status="rejected")}
    rows = [row(1, "P", "A", "h", 110.0), row(1, "P", "X", "h", 50.0), row(2, "P", "B", "h", 0, status="failed")]
    first = {r["algorithm"]: r["regret"] for r in d.scored(rows, entries)}
    assert first == {"A": 0.1, "B": 1.0}                         # the rejected entry neither counts nor sets the best
    later = {r["algorithm"]: r["regret"] for r in d.scored(rows + [row(3, "P", "B", "h", 80.0)], entries)}
    assert abs(later["A"] - 0.375) < 1e-9 and later["B"] in (0.0, 1.0)


def league(objectives, extra_entries=(), extra_rows=()):
    """One problem, an algorithm per round 1, 2, ... with these objectives on its one instance (the reference is 100)."""
    entries = {"P1": entry("problem", 0)} | {f"A{k}": entry("algorithm", k) for k in range(1, len(objectives) + 1)} | dict(extra_entries)
    rows = [row(k, "P1", f"A{k}", "h1", o) for k, o in enumerate(objectives, 1)] + list(extra_rows)
    return d.scored(rows, entries), entries


def test_a_type_whose_algorithms_stop_gaining_shows_a_plateau_and_one_that_gains_does_not():
    rows, entries = league([110.0, 109.9, 109.8, 109.7])
    s = d.type_status(rows, entries, "XX.T", 4)
    assert s["iterations"] == 4 and s["plateau_signal"] == "plateau"
    rows, entries = league([110.0, 105.0, 102.0, 101.0])
    assert d.type_status(rows, entries, "XX.T", 4)["plateau_signal"] == "moving"


def test_no_plateau_while_the_problem_side_still_opens_up_room():
    rows, entries = league([110.0, 109.9, 109.8, 109.7], {"P2": entry("problem", 3)},
                           [row(3, "P2", "A1", "h2", 120.0), row(3, "P2", "A2", "h2", 125.0)])
    assert d.type_status(rows, entries, "XX.T", 4)["plateau_signal"] == "algorithms stalled, problems widening"


def test_headroom_tells_broken_code_from_worse_solutions_and_the_answer_is_measured_apart():
    entries = {"P": entry("problem", 2), "A": entry("algorithm", 1), "B": entry("algorithm", 1), "N": entry("algorithm", 2)}
    rows = d.scored([row(2, "P", "A", "h", 0, status="failed"), row(2, "P", "B", "h", 108.0), row(2, "P", "N", "h", 100.5),
                     row(2, "P", "N", "g", 101.0, reference=101.0)], entries)
    h = d.headroom(rows, entries, "P")
    assert h["basis"] == "older algorithms" and h["failed_share"] == 0.5
    assert abs(h["headroom"] - 0.08) < 1e-9 and abs(h["quality_room"] - 0.08) < 1e-9
    t, regret = d.answer(rows, entries, "P")
    assert t == 2 and abs(regret - 0.0025) < 1e-9                # the newer algorithm closed nearly all of it at once


def test_the_share_of_old_opponents_counts_who_the_new_entries_met():
    entries = {"P1": entry("problem", 0), "P2": entry("problem", 1), "A1": entry("algorithm", 2)}
    rows = d.scored([row(2, "P1", "A1", "a", 101.0), row(2, "P2", "A1", "b", 101.0)], entries)
    dev = d.deviations(rows, entries, [{"round": 2, "plan": {"requests": {"algorithm": ["win P1"]}}}], {"XX.T": 0})
    assert dev[0]["pairs_with_new_entries"] == 2 and dev[0]["old_opponent_share"] == 0.5   # P1 is older than the newest, P2


def test_build_writes_every_table_and_a_matrix_per_type():
    rows, entries = league([110.0, 109.9, 109.8, 109.7])
    raw = [row(k, "P1", f"A{k}", "h1", o) for k, o in enumerate([110.0, 109.9, 109.8, 109.7], 1)]
    records = [{"round": k, "plan": {"requests": {}}} for k in range(1, 5)]
    tables, reminders = d.build(raw, records, entries, {"XX.T": 0})
    assert {"types", "iterations", "problems", "matches", "deviations", "indicators", "matrix_XX.T"} <= set(tables)
    status = next(csv.DictReader(io.StringIO(tables["types"])))
    assert status["plateau_signal"] == "plateau" and any("plateau signal: XX.T" in r for r in reminders)
    header = next(csv.reader(io.StringIO(tables["matrix_XX.T"])))
    assert header[1:] == ["A1", "A2", "A3", "A4"]
