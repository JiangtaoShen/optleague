"""The table of the league: one page per type, problems x algorithms, and an overview. Every other number is read from it.

Stored are only the raw objectives of the runs, on the fixed score instances of each problem, each run once. From them:

  regret    how far a run stays from the best known of its instance, 0 to 1 (references.py). The fixed yardstick, by which
            growth over the whole league is measured
  metric    how the runs on one problem are scored, set by the Meta-Agent for that problem:
              time   1, 0.5 or 0.1: the share of the time limit at which the solution counts
              scale  the regret that scores 1
              over   mean of all score instances, or worst: the mean of the WORST ones only
  score     min(1, regret at `time` / scale), 0 is best and 1 is worst; a failed run scores 1
  cell      the score of an algorithm on a problem; blank until it has run on every score instance

The same metric holds for a whole row, so a change of it needs no new runs and favours nobody. An algorithm's score is the mean
of its column. A problem's score is the lowest cell of its first answer, the first algorithms written after it, under the
metric that held in that round: tightening it later earns the problem side nothing.
"""
import csv
import io
import statistics

from .references import regret

TIMES = {1: "objective", 0.5: "objective50", 0.1: "objective10"}
OVER = ("mean", "worst")
WORST = 3                       # instances that count under "worst"
UNSET = {"time": 1, "scale": 1, "over": "mean"}      # until the Meta-Agent sets one: the score is the regret
SCORED = ("ok", "failed")
OVERVIEW = ["type", "title", "problems", "iterations", "gap", "regret", "last_improvement", "last_problem_score", "rounds_since_chosen"]
METRICS = ["problem", "round", "time", "scale", "over", "reason"]


def metric_of(book, p, t=None):
    """The metric of a problem that held in round t, by default now; None while it has none."""
    return next((m for m in reversed((book.get(p) or {"metrics": []})["metrics"]) if t is None or m["round"] <= t), None)


def set_metric(book, p, t, metric):
    """From round t on; one set earlier in the same round is replaced."""
    b = book.get(p)
    b["metrics"] = [m for m in b["metrics"] if m["round"] != t] + [{"round": t} | {k: metric[k] for k in ("time", "scale", "over", "reason")}]
    book.save(p)


def score(regrets, metric):
    """The score of one algorithm on one problem from its regrets at the metric's time, one per instance."""
    worst = sorted(regrets, reverse=True)[:WORST] if metric["over"] == "worst" else regrets
    return statistics.mean(min(1.0, r / metric["scale"]) for r in worst)


def in_words(metric):
    return f"time {metric['time']:g}, scale {metric['scale']:g}, {metric['over']}" if metric else "not set"


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


class Table:
    def __init__(self, lib, book, types, rows, chosen=None, t=0):
        """lib: {side: Library}, rows: the runs of all matches, chosen: {type: last round it was chosen}, t: this round."""
        self.lib, self.book, self.types, self.chosen, self.t, self.runs = lib, book, types, chosen or {}, t, {}
        for r in rows:
            if r["status"] in SCORED:
                self.runs.setdefault((r["problem"], r["algorithm"]), {})[r["key"]] = r

    # ---------- rows, columns, cells ----------
    def entries(self, side, cls):
        """The entries of a type that may play, oldest first."""
        cards = [c for c in self.lib[side].cards.values() if c["class"] == cls and c["status"] != "rejected"]
        return [c["id"] for c in sorted(cards, key=lambda c: (c["round"], c["id"]))]

    def card(self, i):
        return self.lib["problem" if i.startswith("PRB") else "algorithm"].cards[i]

    def missing(self, p, a):
        done = self.runs.get((p, a), {})
        return [k for k in self.book.instances(p, ("score",)) if k not in done]

    def blanks(self, *classes):
        """[(problem, algorithm, keys still to run)] of these pages, those of the newest entries first."""
        out = [(p, a, m) for c in classes for p in self.entries("problem", c) for a in self.entries("algorithm", c) if (m := self.missing(p, a))]
        return sorted(out, key=lambda x: -max(self.card(x[0])["round"], self.card(x[1])["round"]))

    def regrets(self, p, a, time=1):
        return [regret(r.get(TIMES[time]), self.book.best(p, k), r["status"]) for k, r in self.runs.get((p, a), {}).items()]

    def cell(self, p, a, t=None):
        """The score, under the metric of round t (default: now); None while the cell is blank."""
        if self.missing(p, a):
            return None
        m = metric_of(self.book, p, t) or UNSET
        return score(self.regrets(p, a, m["time"]), m)

    def regret(self, p, a):
        """The mean regret at the full time, whatever the metric; None while the cell is blank."""
        return None if self.missing(p, a) else statistics.mean(self.regrets(p, a))

    # ---------- what a page tells ----------
    def written(self, cls):
        """{round: [algorithms written in it]} without the type's simple method: the iterations of the type."""
        out = {}
        for a in self.entries("algorithm", cls):
            if self.card(a)["mode"] != "seed":
                out.setdefault(self.card(a)["round"], []).append(a)
        return out

    def best(self, p, algorithms, of=None):
        return min((v for a in algorithms if (v := (of or self.cell)(p, a)) is not None), default=None)

    def first_answer(self, p):
        """The score of a problem of the problem side; None while it is unanswered. The league's own first problems have none."""
        if self.card(p)["mode"] == "seed":
            return None
        later = {t: v for t, v in self.written(self.card(p)["class"]).items() if t > self.card(p)["round"]}
        return self.best(p, later[min(later)], lambda p, a: self.cell(p, a, min(later))) if later else None

    def last_gain(self, p):
        """By how much the newest algorithms lowered the best score on a problem."""
        cls = self.card(p)["class"]
        rounds, every = self.written(cls), self.entries("algorithm", cls)
        if not rounds:
            return None
        new = rounds[max(rounds)]
        before, now = self.best(p, [a for a in every if a not in new]), self.best(p, every)
        return before - now if before is not None and self.best(p, new) is not None else None

    def column(self, a, of=None):
        """An algorithm's score: the mean of its cells."""
        return mean([(of or self.cell)(p, a) for p in self.entries("problem", self.card(a)["class"])])

    def strongest(self, cls, n):
        """The n algorithms of a type with the lowest scores; one without a score comes last."""
        return sorted(self.entries("algorithm", cls), key=lambda a: (self.column(a) is None, self.column(a) or 0))[:n]

    def iterations(self, cls):
        return len(self.written(cls))

    def overview(self):
        """One line per open type: OVERVIEW."""
        out = []
        for cls in sorted(self.types.open()):
            ps, every = self.entries("problem", cls), self.entries("algorithm", cls)
            answered = [s for p in ps if (s := self.first_answer(p)) is not None]
            out.append({"type": cls, "title": self.types.title(cls), "problems": len(ps), "iterations": self.iterations(cls),
                        "gap": mean([self.best(p, every) for p in ps]), "regret": mean([self.best(p, every, self.regret) for p in ps]),
                        "last_improvement": mean([self.last_gain(p) for p in ps]), "last_problem_score": answered[-1] if answered else None,
                        "rounds_since_chosen": self.t - self.chosen.get(cls, 0)})
        return out

    def page(self, cls):
        """The page of a type as lines of cells, the first the head. Lines in brackets are not problems."""
        ps, algs = self.entries("problem", cls), self.entries("algorithm", cls)
        lines = [["problem", "name", "round", "metric", *algs, "best", "first_answer", "last_gain", "best_regret", "solver_short", "references"],
                 ["(name)", "", "", "", *(self.card(a)["name"] for a in algs), *[""] * 6],
                 ["(round)", "", "", "", *(self.card(a)["round"] for a in algs), *[""] * 6]]
        for p in ps:
            first = "a first problem" if self.card(p)["mode"] == "seed" else self.first_answer(p)
            lines.append([p, self.card(p)["name"], self.card(p)["round"], in_words(metric_of(self.book, p)), *(self.cell(p, a) for a in algs),
                          self.best(p, algs), "unanswered" if first is None else first, self.last_gain(p), self.best(p, algs, self.regret),
                          self.book.solver_short(p), "running" if self.book.pending(p) else "complete"])
        lines.append(["(score)", "", "", "", *(self.column(a) for a in algs), *[""] * 6])
        lines.append(["(regret)", "", "", "", *(self.column(a, self.regret) for a in algs), *[""] * 6])
        return lines

    def metrics(self):
        """Every metric ever set: METRICS."""
        return [{"problem": p, **m} for p in self.book.problems() for m in self.book.get(p)["metrics"]]

    def evidence(self, side):
        """{id: what its card says of its results}."""
        out = {}
        for cls in self.types.open():
            for i in self.entries(side, cls):
                pairs = [(i, a) for a in self.entries("algorithm", cls)] if side == "problem" else [(p, i) for p in self.entries("problem", cls)]
                runs = [r for pair in pairs for r in self.runs.get(pair, {}).values()]
                values = {"score": self.first_answer(i) if side == "problem" else self.column(i), "regret": mean([self.regret(*x) for x in pairs])}
                if runs:
                    out[i] = {k: None if v is None else round(v, 4) for k, v in values.items()} | {"runs": len(runs), "failed": sum(r["status"] == "failed" for r in runs)}
        return out


# ---------- the two forms it is written in ----------
def text(lines):
    """CSV, for the agents."""
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows([["" if v is None else f"{v:.4g}" if isinstance(v, float) else v for v in line] for line in lines])
    return buf.getvalue()


def lines_of(fields, records):
    return [fields, *([r.get(f) for f in fields] for r in records)]


def files(table, classes=None):
    """{name.csv: text}: the overview, the metrics and the pages of these types (default: all open ones)."""
    return {"overview.csv": text(lines_of(OVERVIEW, table.overview())), "metrics.csv": text(lines_of(METRICS, table.metrics()))} | \
        {f"{c}.csv": text(table.page(c)) for c in (classes if classes is not None else sorted(table.types.open()))}


def workbook(table, path):
    """The same table for people: one sheet per type, after the overview; the last sheet has the metrics."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    head, blank, wb = PatternFill("solid", fgColor="1F3864"), PatternFill("solid", fgColor="EDEDED"), Workbook()

    def sheet(ws, lines, widths, cells=None):
        for r, line in enumerate(lines, 1):
            for c, v in enumerate(line, 1):
                x = ws.cell(r, c, v)
                x.font = Font(name="Arial", size=10, bold=r == 1 or str(line[0]).startswith("("), color="FFFFFF" if r == 1 else "000000")
                x.alignment = Alignment(horizontal="left" if c == 1 else "center", vertical="center", wrap_text=r == 1)
                if r == 1:
                    x.fill = head
                if isinstance(v, float):
                    x.number_format = "0.0000"
                if cells and r in cells[0] and c in cells[1] and v is None:
                    x.fill = blank
        for c in range(1, len(lines[0]) + 1):
            ws.column_dimensions[get_column_letter(c)].width = widths.get(c, 16)
        ws.row_dimensions[1].height = 42

    ws = wb.active
    ws.title = "Overview"
    sheet(ws, lines_of(OVERVIEW, table.overview()), {2: 34})
    ws.freeze_panes = "B2"
    for cls in sorted(table.types.open()):
        ws, lines, n, m = wb.create_sheet(cls), table.page(cls), len(table.entries("problem", cls)), len(table.entries("algorithm", cls))
        rows, cols = range(4, 4 + n), range(5, 5 + m)
        sheet(ws, lines, {1: 24, 2: 28, 3: 8, 4: 26}, (rows, cols))
        ws.freeze_panes = "E4"
        if n and m:
            ws.conditional_formatting.add(f"E4:{get_column_letter(4 + m)}{3 + n}", ColorScaleRule(
                start_type="num", start_value=0, start_color="FFFFFF", end_type="num", end_value=1, end_color="F4B183"))
    sheet(wb.create_sheet("Metrics"), lines_of(METRICS, table.metrics()), {1: 24, 6: 90})
    tmp = path.with_name(path.name + ".tmp")
    wb.save(tmp)
    tmp.replace(path)
