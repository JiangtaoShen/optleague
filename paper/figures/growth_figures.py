"""Layer 1 (process) and Layer 2 (competition) figures from growth_data.json.

    python growth_data.py ../../system/runs/main && python growth_figures.py
"""
import collections
import json
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, SymLogNorm
from matplotlib.lines import Line2D

HERE = pathlib.Path(__file__).parent
SIDE = {"problem": "#257de0", "algorithm": "#f47230", "meta": "#00b894"}     # categorical slots 1-3
NAME = {"problem": "Problem side", "algorithm": "Algorithm side", "meta": "Meta"}
SHORT = {"problem": "problem", "algorithm": "algorithm", "meta": "Meta"}
INK, INK2, GRID, AXIS, NEUTRAL = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#9c9c9c"
DIVERGING = LinearSegmentedColormap.from_list(
    "gap", ["#0e3d7e", "#2370cd", "#84b9f3", "#efefef", "#f4a3a3", "#ec4647", "#9c1f20"])

plt.rcParams.update({
    "font.family": "Arial", "font.size": 8.5, "axes.titlesize": 9.5, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.axisbelow": True, "legend.frameon": False, "text.color": INK, "savefig.dpi": 220,
})


def cumulative(series, last):
    out, total = [], 0
    for t in range(last + 1):
        total += series.get(t, 0)
        out.append(total)
    return out


def end_label(ax, x, y, text, color, dy=0):
    ax.annotate(text, (x, y), xytext=(4, dy), textcoords="offset points", va="center", fontsize=8, color=INK)
    ax.plot([x], [y], "o", ms=3.5, color=color)


def process_figure(d):
    last = d["last"]
    rounds = list(range(last + 1))
    fig = plt.figure(figsize=(12, 6.8))
    gs = fig.add_gridspec(3, 3, height_ratios=[1, 1, 0.16], hspace=0.55, wspace=0.5, left=0.08, right=0.92, top=0.9, bottom=0.07)
    axes = [fig.add_subplot(gs[i // 3, i % 3]) for i in range(6)]
    fig.suptitle("Layer 1 · What the league accumulated over 100 rounds", x=0.08, ha="left", fontsize=12, fontweight="bold")

    # (a) library entries
    ax = axes[0]
    ent = {int(t): v for t, v in d["entries"].items()}
    for side in ("problem", "algorithm"):
        y = cumulative({t: v.get(f"{side}:own", 0) for t, v in ent.items()}, last)
        ax.step(rounds, y, where="post", color=SIDE[side], lw=2)
        end_label(ax, last, y[-1], f"{'problems' if side == 'problem' else 'algorithms'} {y[-1]}", SIDE[side])
    ax.set_title("(a) Library entries accepted")
    ax.set_ylabel("cumulative entries")

    # (b) problem types
    ax = axes[1]
    types = d["competition"]["types"]
    born = collections.Counter(t["born"] for t in types)
    y = cumulative(born, last)
    ax.step(rounds, y, where="post", color=SIDE["problem"], lw=2)
    end_label(ax, last, y[-1], f"types {y[-1]}", SIDE["problem"])
    for t in types:
        if t["closed_illegitimate"] is not None:
            r = t["closed_illegitimate"]
            ax.plot([r], [y[r]], marker="X", ms=8, color=INK, mec="white", mew=1, zorder=5)
            ax.annotate(f"{t['type']} closed\n(round {r})", (r, y[r]), xytext=(8, -16), textcoords="offset points",
                        fontsize=7.5, color=INK2)
    ax.text(0.03, 0.97, "3 types given at the start;\nall others defined by the problem side", transform=ax.transAxes,
            fontsize=7.5, color=INK2, va="top")
    ax.set_title("(b) Problem types defined")
    ax.set_ylabel("cumulative types")

    # (c) skills, (d) knowledge base
    hist = {int(t): v for t, v in d["history"].items()}
    for ax, key, title, scale, unit in ((axes[2], "skills", "(c) Skills in each agent's kb/skills/", 1, "skills"),
                                        (axes[3], "kb_bytes", "(d) Knowledge base size  (▼ handover)", 1024, "KiB")):
        for side in ("algorithm", "problem", "meta"):
            y = [hist.get(t, {}).get(key, {}).get(side, 0) / scale for t in rounds]
            ax.step(rounds, y, where="post", color=SIDE[side], lw=2)
            end_label(ax, last, y[-1], f"{SHORT[side]} {y[-1]:.0f}", SIDE[side], dy=7 if side == "meta" else 0)
        ax.set_title(title)
        ax.set_ylabel(unit)
    ax = axes[3]
    lo = ax.get_ylim()[1]
    for t, sides in d["handovers"].items():
        for s in sides:
            ax.plot([int(t)], [lo * (0.96 - 0.06 * ("problem", "algorithm", "meta").index(s))], marker="v", ms=6,
                    color=SIDE[s], mec="white", mew=0.6, ls="none")

    # (e) skill edits vs consultations
    ax = axes[4]
    tr = {int(t): v for t, v in d["transcripts"].items()}
    for side in ("algorithm", "problem"):
        edits = cumulative({t: v.get(f"{side}:edit", 0) for t, v in tr.items()}, last)
        used = cumulative({t: v.get(f"{side}:call", 0) + v.get(f"{side}:read", 0) for t, v in tr.items()}, last)
        ax.step(rounds, edits, where="post", color=SIDE[side], lw=2)
        ax.step(rounds, used, where="post", color=SIDE[side], lw=2, ls=(0, (3, 2)))
        end_label(ax, last, edits[-1], f"edits {edits[-1]}", SIDE[side])
        end_label(ax, last, used[-1], f"consulted {used[-1]}", SIDE[side], dy=-5 if side == "problem" else 5)
    ax.legend(handles=[Line2D([], [], color=INK2, lw=2, label="skill written or edited"),
                       Line2D([], [], color=INK2, lw=2, ls=(0, (3, 2)), label="skill called or read")],
              loc="upper left", fontsize=7.5)
    ax.set_title("(e) Skill edits vs. skill use")
    ax.set_ylabel("cumulative tool calls")

    # (f) cost
    ax = axes[5]
    usd = {int(t): v for t, v in d["usd"].items()}
    groups = {"problem": ("problem_generator", "problem_reflect", "problem_generator_repair"),
              "algorithm": ("algorithm_generator", "algorithm_reflect", "algorithm_generator_repair"), "meta": ("meta", "meta_again")}
    for side, agents in groups.items():
        y = cumulative({t: sum(v.get(a, 0) for a in agents) for t, v in usd.items()}, last)
        ax.plot(rounds, y, color=SIDE[side], lw=2)
        end_label(ax, last, y[-1], f"{SHORT[side]} ${y[-1]:.0f}", SIDE[side], dy={"algorithm": 6, "problem": -6}.get(side, 0))
    ax.set_title("(f) Cost (API-equivalent USD)")
    ax.set_ylabel("cumulative USD")

    for ax in axes:
        ax.set_xlim(0, last)
        ax.set_xlabel("round")
        ax.set_ylim(bottom=0)

    # who wrote in each round
    ax = fig.add_subplot(gs[2, :])
    for row, side in enumerate(("problem", "algorithm")):
        xs = [int(t) for t, w in d["writers"].items() if side in w and int(t) > 0]
        ax.bar(xs, 0.8, bottom=1 - row - 0.4, width=0.85, color=SIDE[side], lw=0)
    ax.set_xlim(-0.5, last + 0.5)
    ax.set_ylim(-0.5, 1.5)
    ax.set_yticks([1, 0], ["problem", "algorithm"])
    ax.grid(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.set_title("(g) Which side wrote in each round (set by Meta's plan; round 0 is seeding only)", fontsize=9)
    ax.set_xlabel("round")
    return fig


def competition_figure(d):
    c, last = d["competition"], d["last"]
    types = [t for t in c["types"]]
    order = {t["type"]: i for i, t in enumerate(types)}
    fig = plt.figure(figsize=(11, 8.6))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.35, 1], hspace=0.3, wspace=0.22, left=0.1, right=0.93, top=0.92, bottom=0.07)
    fig.suptitle("Layer 2 · The contest as it ran: pressure from the problem side, answers from the algorithm side",
                 x=0.1, ha="left", fontsize=12, fontweight="bold")
    norm = SymLogNorm(linthresh=0.01, linscale=0.6, vmin=-1, vmax=1, base=10)

    # (a) arms-race map
    ax = fig.add_subplot(gs[0, :])
    import numpy as np
    grid = np.full((len(types), last + 1), np.nan)
    for x in c["trajectory"]:
        grid[order[x["type"]], x["round"]] = x["gap"]
    im = ax.imshow(grid, aspect="auto", cmap=DIVERGING, norm=norm, interpolation="none",
                   extent=(-0.5, last + 0.5, len(types) - 0.5, -0.5))
    ax.set_facecolor("white")
    for x in c["trajectory"]:
        if not x["own"]:
            ax.plot(x["round"], order[x["type"]], marker="o", ms=2.2, color=INK, ls="none")
    for t in types:
        if t["closed_illegitimate"] is not None:
            ax.plot(t["closed_illegitimate"], order[t["type"]], marker="x", ms=6, mew=1.6, color=INK, ls="none")
    ax.set_yticks(range(len(types)), [t["type"] for t in types], fontsize=6.3)
    ax.set_xlabel("round")
    ax.grid(False)
    ax.set_xticks(range(0, last + 1, 10))
    ax.set_title("(a) Gap of the newest algorithm on each type, per round in which the type was played")
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01, ticks=[-1, -0.1, -0.01, 0, 0.01, 0.1, 1])
    cb.ax.set_yticklabels(["−1", "−0.1", "−0.01", "0", "0.01", "0.1", "1 (failed)"], fontsize=7)
    cb.set_label("relative gap to the reference\n(blue: better than it, red: worse)", fontsize=7.5, color=INK2)
    cb.outline.set_visible(False)
    ax.legend(handles=[Line2D([], [], marker="o", ms=3, color=INK, ls="none", label="only the type's first algorithm played"),
                       Line2D([], [], marker="x", ms=6, mew=1.6, color=INK, ls="none", label="type closed by Meta as illegitimate")],
              loc="lower left", fontsize=7.5, frameon=True, framealpha=0.9, edgecolor="none")

    def gap_axis(ax):
        ax.set_yscale("symlog", linthresh=0.01, linscale=0.6)
        ax.set_ylim(-1.05, 1.3)
        ax.set_yticks([-1, -0.1, -0.01, 0, 0.01, 0.1, 1], ["−1", "−0.1", "−0.01", "0", "0.01", "0.1", "1"])
        ax.axhline(0, color=AXIS, lw=0.9, zorder=1)
        ax.set_xlim(-1, last + 1)
        ax.set_xlabel("round")

    # (b) new types: the type's first algorithm, the algorithm side's first answer, its latest entry
    ax = fig.add_subplot(gs[1, 0])
    gap_axis(ax)
    for t in types:
        if t["first_answer"] is None or t["first_algorithm_gap"] is None:
            continue
        b, f = t["born"], t["first_answer"]
        ax.plot([b, b], [t["first_algorithm_gap"], f["gap"]], color=AXIS, lw=1, zorder=2)
        ax.plot(b, t["first_algorithm_gap"], "o", ms=5.5, color=NEUTRAL, mec="white", mew=0.8, zorder=3)
        ax.plot(b, f["gap"], "o", ms=6, color=SIDE["algorithm"], mec="white", mew=0.8, zorder=4)
    ax.set_title("(b) Each new type: its first algorithm vs. the first answer")
    ax.set_ylabel("median relative gap")
    ax.set_xlabel("round the type was defined")
    ax.legend(handles=[Line2D([], [], marker="o", ms=5.5, color=NEUTRAL, ls="none", label="type's own first algorithm"),
                       Line2D([], [], marker="o", ms=6, color=SIDE["algorithm"], ls="none",
                              label="algorithm side's first own entry")], loc="lower left", fontsize=7.5)

    # (c) bite and answer on existing types: one segment per new problem, at the round it was posed
    ax = fig.add_subplot(gs[1, 1])
    gap_axis(ax)
    after = {(x["round"], x["problem"]): x for x in c["answer"]}
    slot = collections.Counter()
    for bt in sorted(c["bite"], key=lambda x: (x["round"], x["gap"])):
        k = sum(1 for y in c["bite"] if y["round"] == bt["round"])
        x = bt["round"] + 0.45 * (slot[bt["round"]] - (k - 1) / 2)
        slot[bt["round"]] += 1
        a = after.get((bt["round"], bt["problem"]))
        if a and a["after_gap"] is not None:
            ax.plot([x, x], [bt["gap"], a["after_gap"]], color=AXIS, lw=1, zorder=2)
            ax.plot(x, a["after_gap"], "o", ms=5, color=SIDE["algorithm"], mec="white", mew=0.6, zorder=4)
        ax.plot(x, bt["gap"], "o", ms=5, color=SIDE["problem"], mec="white", mew=0.6, zorder=3)
    n, bit = len(c["bite"]), sum(b["gap"] > 0.01 for b in c["bite"])
    ans = sum(a["after_gap"] is not None and a["after_gap"] <= 0.01 for a in c["answer"])
    nxt = sum(a["after_gap"] is not None and a["after_gap"] <= 0.01 and a["after_round"] == a["round"] + 1 for a in c["answer"])
    summary = f"{bit}/{n} bit (incumbent >1% behind);\n{ans} answered within 1% ({nxt} next round)"
    ax.set_title("(c) New problems on existing types: bite and answer")
    ax.set_ylabel("median relative gap")
    ax.set_xlabel("round the problem was posed")
    ax.legend(handles=[Line2D([], [], marker="o", ms=5, color=SIDE["problem"], ls="none",
                              label="incumbent on the new problem"),
                       Line2D([], [], marker="o", ms=5, color=SIDE["algorithm"], ls="none",
                              label="first later entry on it")], loc="lower right", fontsize=7.5,
              title=summary, title_fontsize=7.5, alignment="left", frameon=True, framealpha=0.92, edgecolor="none")
    return fig


def main():
    d = json.loads((HERE / "growth_data.json").read_text())
    for name, fig in (("layer1_process", process_figure(d)), ("layer2_competition", competition_figure(d))):
        for ext in ("pdf", "png"):
            fig.savefig(HERE / f"{name}.{ext}")
        print("wrote", HERE / f"{name}.pdf")


if __name__ == "__main__":
    main()
