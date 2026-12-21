"""The E2 demo on the posed test set: each version's agent designs (2 attempts), scored against the best known solution of
every instance; one bar chart per group of problems. The summary CSV keeps the library's gaps too.

    python demo_e2.py ../../system/runs/main  ->  demo_e2.png / .pdf and demo_e2_summary.csv next to this file
"""
import collections
import csv
import pathlib
import statistics
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = pathlib.Path(__file__).parent
CAP = 1.0
AGENT, LIBRARY, INK, INK2, AXIS, GRID = "#f47230", "#257de0", "#191919", "#666666", "#c2c2c2", "#e7e7e7"
GROUP = {"old_early": "Old types of rounds 1–50", "old_late": "Old types of rounds 51–100", "new": "New types (posed after the run)"}
plt.rcParams.update({"font.family": "Arial", "font.size": 8.5, "axes.titlesize": 9.5, "axes.titleweight": "bold",
                     "axes.titlelocation": "left", "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False, "savefig.dpi": 220})


def rel(obj, best):
    return max(-CAP, min(CAP, (obj - best) / max(abs(best), 1e-12)))


def read(p):
    with open(p, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def num(x):
    return float(x) if x not in ("", None) else None


def main():
    ev = pathlib.Path(sys.argv[1]).resolve() / "evaluations"
    test = {r["problem"]: r for r in read(ev / "demo-ts/test_set.csv")}
    e2 = [r for r in read(ev / "demo-e2/results.csv") if r["split"] == "fixed"]
    attempts = read(ev / "demo-e2/attempts.csv")
    lib = read(ev / "demo-lib/library.csv")
    versions = sorted({r["snapshot"] for r in attempts})

    # every objective seen on an instance, the reference's included: the best of them is the best known solution
    seen = collections.defaultdict(list)
    for r in e2 + lib:
        if r["status"] == "ok" and num(r["objective"]) is not None:
            seen[r["problem"], r["seed"]].append(num(r["objective"]))
        if num(r.get("reference")) is not None:
            seen[r["problem"], r["seed"]].append(num(r["reference"]))
    best = {k: min(v) for k, v in seen.items()}
    seeds = collections.defaultdict(set)
    for (p, s) in best:
        seeds[p].add(s)

    def score(rows, p):
        """Median over the problem's fixed instances of the gap to the best known; a failure or a missing run counts as CAP."""
        by = {r["seed"]: r for r in rows}
        g = [rel(num(by[s]["objective"]), best[p, s]) if s in by and by[s]["status"] == "ok" else CAP for s in sorted(seeds[p])]
        return statistics.median(g) if g else CAP

    # the agent's answer: its last attempt that could be scored
    agent = {}
    for v in versions:
        for p in test:
            got = None
            for k in ("2", "1"):
                rows = [r for r in e2 if r["snapshot"] == v and r["problem"] == p and r["attempt"] == k]
                ok = next((a for a in attempts if a["snapshot"] == v and a["problem"] == p and a["attempt"] == k), None)
                if rows and ok and ok["status"] == "ok":
                    got = score(rows, p)
                    break
            agent[v, p] = CAP if got is None else got
    library = {}
    for v in versions:
        for p in test:
            rows = [r for r in lib if r["problem"] == p and r["version"] == v] or \
                   [r for r in lib if r["problem"] == p and r["version"] == "first"]     # no algorithm of the type yet
            library[v, p] = score(rows, p)
    first = {p: score([r for r in lib if r["problem"] == p and r["version"] == "first"], p) for p in test}

    usd = collections.Counter()
    for a in attempts:
        usd[a["snapshot"]] += float(a["usd"] or 0)
    out = []
    for v in versions:
        for p, t in test.items():
            out.append({"version": v, "group": t["tier"], "problem": p, "class": t["class"], "agent_gap": agent[v, p],
                        "library_gap": library[v, p], "first_gap": first[p]})
    with open(HERE / "demo_e2_summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(out[0]))
        w.writeheader()
        w.writerows(out)

    # one metric: the agent's score, the mean over the group's problems of 100 x (1 - gap to the best known); a failure scores 0
    def metric(v, ps):
        return statistics.mean(100 * (1 - min(CAP, max(0.0, agent[v, p]))) for p in ps)

    label = {v: f"round {int(v.split('-')[1])}" for v in versions}
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.9), sharey=True)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.78, bottom=0.12, wspace=0.12)
    fig.suptitle("E2 demo · score of each version's agent on 20 problems posed after the run",
                 x=0.08, ha="left", fontsize=12, fontweight="bold")
    fig.text(0.08, 0.875, "score = mean over problems of 100 × (1 − gap to the best known solution); 100 = best known, 0 = failed.  "
             "2 attempts × 7 min each, same model.  Agent cost: " + ", ".join(f"{label[v]} ${usd[v]:.0f}" for v in versions),
             fontsize=7.5, color=INK2)
    for ax, group in zip(axes, GROUP):
        ps = [p for p, t in test.items() if t["tier"] == group]
        ys = [metric(v, ps) for v in versions]
        ax.bar(range(len(versions)), ys, width=0.55, color=AGENT)
        for i, y in enumerate(ys):
            ax.annotate(f"{y:.1f}", (i, y), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8.5, color=INK)
        ax.set_xticks(range(len(versions)), [label[v] for v in versions])
        ax.set_ylim(0, 108)
        ax.set_yticks([0, 20, 40, 60, 80, 100])
        ax.grid(axis="x", visible=False)
        ax.set_title(f"{GROUP[group]}  (n={len(ps)})")
    axes[0].set_ylabel("score (higher is better)")
    for ext in ("png", "pdf"):
        fig.savefig(HERE / f"demo_e2.{ext}")
    for v in versions:
        for group in GROUP:
            ps = [p for p, t in test.items() if t["tier"] == group]
            print(v, group, "score", round(metric(v, ps), 1))


if __name__ == "__main__":
    main()
