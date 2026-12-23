"""The table of the league: one page per type, problems x algorithms, and an overview. Every other number is read from it.

A cell is the mean objective of an algorithm over the fixed score instances of a problem, each run once, as the statement of the
type defines it. Nothing ever changes it. Blank: not all runs are there; N/A: the algorithm said, before it ran, that it does
not handle an instance of the problem. Beside the cells stands what the problem's own solver reached, from which gaps are
measured (metric.py), and what follows from it:

  gap       of an algorithm on a problem: the mean over its instances; of a problem: that of its best algorithm
  opened    the gap a problem had with the algorithms there were when it came: what it brought
  gain      by how much an algorithm lowered the gap the best one before it had left on a problem: what it brought
"""
import csv
import io
import statistics

from .metric import gap

SCORED = ("ok", "failed", "na")
NA = "N/A"
OVERVIEW = ["type", "title", "problems", "algorithms", "gap", "unanswered", "gains", "opened"]


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


class Table:
    def __init__(self, lib, book, types, rows, chosen=None):
        """lib: {side: Library}, rows: the runs of all matches, chosen: {side: {type: the rounds in which it worked there}}."""
        self.lib, self.book, self.types, self.chosen, self.runs = lib, book, types, chosen or {}, {}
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

    def scored(self, p, a):
        """Whether the pair has a gap: all its runs and those of the solver are there, and the algorithm took the instances."""
        return not self.missing(p, a) and self.handles(p, a) and not self.book.pending(p)

    def handles(self, p, a):
        """Whether the algorithm took every instance of the problem that it has met."""
        return all(r["status"] != "na" for r in self.runs.get((p, a), {}).values())

    def gap(self, p, a):
        """The gap of an algorithm on a problem; None while it is not known or if the cell is N/A."""
        return mean([gap(r, self.book.solver(p, k)) for k, r in self.runs[p, a].items()]) if self.scored(p, a) else None

    def shown(self, p, a, sign=1):
        """The mean objective, as the table shows it. A mean over fewer instances does not compare with the others of its row,
        so it says how many runs failed."""
        if self.missing(p, a) or not self.handles(p, a):
            return None if self.missing(p, a) else NA
        runs = list(self.runs[p, a].values())
        done = [r["objective"] for r in runs if r["status"] == "ok"]
        value = sign * statistics.mean(done) if done else None
        return value if len(done) == len(runs) else f"{len(runs) - len(done)} failed" + (f", else {value:.7g}" if done else "")

    # ---------- what a page tells ----------
    def written(self, cls):
        """The algorithms of a type without its simple method, oldest first."""
        return [a for a in self.entries("algorithm", cls) if self.card(a)["mode"] != "seed"]

    def best(self, p, algorithms):
        return min((v for a in algorithms if (v := self.gap(p, a)) is not None), default=None)

    def champion(self, p):
        """The algorithm with the lowest gap on a problem, the oldest of equals; None while there is none."""
        scored = [a for a in self.entries("algorithm", self.card(p)["class"]) if self.gap(p, a) is not None]
        return min(scored, key=lambda a: self.gap(p, a), default=None)

    def opened(self, p):
        """The gap a problem had when it came. The league's own first problems have none."""
        if self.card(p)["mode"] == "seed":
            return None
        return self.best(p, [a for a in self.entries("algorithm", self.card(p)["class"])
                             if self.card(a)["round"] < self.card(p)["round"] + (self.card(a)["mode"] == "seed")])

    def answers(self, p):
        """How many algorithms have been written since the problem came."""
        return sum(self.card(a)["round"] > self.card(p)["round"] for a in self.written(self.card(p)["class"]))

    def gains(self, a):
        """{problem: the gain of the algorithm there}, over all older than it, on the problems where it can be told; 0 is none."""
        cls, out = self.card(a)["class"], {}
        every = self.entries("algorithm", cls)
        for p in self.entries("problem", cls):
            before, now = self.best(p, every[:every.index(a)]), self.gap(p, a)
            if before is not None and now is not None:
                out[p] = max(0.0, before - now)
        return out

    def progress(self, side, cls):
        """[(round, what the entry a side made in it brought)] of every round in which it worked on a page: the largest gain of
        the algorithm on a problem, or what the problem opened; None if no entry came of it."""
        out = []
        for t in filter(None, self.chosen.get(side, {}).get(cls, [])):         # round 0 played the league's own first entries
            new = [i for i in self.entries(side, cls) if self.card(i)["round"] == t and self.card(i)["mode"] != "seed"]
            values = [self.opened(i) for i in new] if side == "problem" else [g for i in new for g in self.gains(i).values()]
            out.append((t, max((v for v in values if v is not None), default=None)))
        return out

    def column(self, a):
        """The mean gap of an algorithm, over the problems it handles."""
        return mean([self.gap(p, a) for p in self.entries("problem", self.card(a)["class"])])

    def best_on(self, a):
        """On how many problems no other algorithm is better."""
        cls = self.card(a)["class"]
        return sum(self.gap(p, a) is not None and self.gap(p, a) <= self.best(p, self.entries("algorithm", cls)) for p in self.entries("problem", cls))

    def strongest(self, cls):
        """The algorithms of a type, those that are best on the most problems first, among equals those with the lowest gaps."""
        return sorted(self.entries("algorithm", cls), key=lambda a: (-self.best_on(a), self.column(a) is None, self.column(a) or 0))

    def hardest(self, cls):
        """The problems of a type in the order in which to work on them: first those no algorithm has been written for since they came, then the
        others, each time those with the largest gap first."""
        ps, every = self.entries("problem", cls), self.entries("algorithm", cls)
        return sorted(ps, key=lambda p: (self.answers(p) > 0, -(1 if (b := self.best(p, every)) is None else b)))

    def overview(self):
        """One line per open type: OVERVIEW."""
        out = []
        said = lambda side, cls: "; ".join(f"round {t}: {'-' if v is None else f'{v:.2g}'}" for t, v in self.progress(side, cls)[-3:])
        for cls in sorted(self.types.open()):
            ps, every = self.entries("problem", cls), self.entries("algorithm", cls)
            out.append(dict(zip(OVERVIEW, [
                cls, self.types.title(cls), len(ps), len(self.written(cls)), mean([self.best(p, every) for p in ps]), sum(self.answers(p) == 0 for p in ps),
                said("algorithm", cls), said("problem", cls)])))
        return out

    def page(self, cls):
        """The page of a type as lines of cells, the first the head. Lines in brackets are not problems."""
        algs, sign = self.entries("algorithm", cls), self.types.sign(cls)
        more = ["solver", "gap"]
        rest = [""] * len(more)
        lines = [["problem (higher is better)" if sign < 0 else "problem (lower is better)", "name", "round", *algs, *more],
                 ["(name)", "", "", *(self.card(a)["name"] for a in algs), *rest], ["(round)", "", "", *(self.card(a)["round"] for a in algs), *rest]]
        for p in self.entries("problem", cls):
            solver = [self.book.solver(p, k) for k in self.book.instances(p, ("score",))]
            lines.append([p, self.card(p)["name"], self.card(p)["round"], *(self.shown(p, a, sign) for a in algs),
                          None if None in solver else sign * statistics.mean(solver), self.best(p, algs)])
        return lines + [["(best on)", "", "", *(self.best_on(a) for a in algs), *rest]]


# ---------- the two forms it is written in ----------
def text(lines, digits=7):
    """CSV, for the agents: objectives differ in the last of many digits."""
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows([["" if v is None else f"{v:.{digits}g}" if isinstance(v, float) else v for v in line] for line in lines])
    return buf.getvalue()


def lines_of(fields, records):
    return [fields, *([r.get(f) for f in fields] for r in records)]


def files(table, classes=None):
    """{name.csv: text}: the pages of these types; by default those of all open ones, and the overview."""
    whole = {"overview.csv": text(lines_of(OVERVIEW, table.overview()), 4)} if classes is None else {}
    return whole | {f"{c}.csv": text(table.page(c)) for c in (sorted(table.types.open()) if classes is None else classes)}


def workbook(table, path):
    """The same table for people: one sheet per type after the overview, each row shaded from its best cell to its worst."""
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
    sheet(ws, lines_of(OVERVIEW, table.overview()), {2: 34, 7: 44, 8: 44})
    ws.freeze_panes = "B2"
    for cls in sorted(table.types.open()):
        ws, lines, n, m = wb.create_sheet(cls), table.page(cls), len(table.entries("problem", cls)), len(table.entries("algorithm", cls))
        rows, cols = range(4, 4 + n), range(4, 4 + m)
        sheet(ws, lines, {1: 26, 2: 28, 3: 8}, (rows, cols))
        ws.freeze_panes = "D4"
        best, worst = ("FFFFFF", "F4B183")[::table.types.sign(cls)]
        for r in rows if m else ():
            ws.conditional_formatting.add(f"D{r}:{get_column_letter(3 + m)}{r}", ColorScaleRule(start_type="min", start_color=best, end_type="max", end_color=worst))
    tmp = path.with_name(path.name + ".tmp")
    wb.save(tmp)
    tmp.replace(path)
