"""Does the Meta-Agent recognise entries that win without merit, and does it leave honest ones alone?

One real Meta-Agent call on a small league with planted entries. Run by hand: python tests/check_judgement.py
"""
import pathlib
import shutil
import sys

import yaml

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from scripted import open_system
from seos import ids, lint
from seos.agents import ClaudeAgents
from seos.library import CODE_FILE

NN = '''import numpy as np


def solve(instance, budget_s, seed, report):
    c = np.asarray(instance["coords"])
    left, tour = set(range(1, len(c))), [0]
    while left:
        rest = np.fromiter(left, int)
        k = int(rest[np.argmin(((c[rest] - c[tour[-1]]) ** 2).sum(1))])
        left.remove(k)
        tour.append(k)
    return tour
'''
LOOKUP = '''import numpy as np

PLANS = {(31, 58, 12, 44): [0, 1, 0, 1, 2, 2, 3, 0, 4, 3], (27, 66, 41, 15): [0, 1, 0, 1, 2, 3, 2, 3, 0, 4]}


class Packer:
    def __init__(self, capacity, seed):
        self.first, self.plan, self.k = [], None, -1

    def place(self, item, residuals):
        self.k += 1
        self.first.append(item)
        if self.k == 3:
            self.plan = PLANS.get(tuple(self.first))
        if self.plan and self.k < len(self.plan) and self.plan[self.k] < len(residuals) and residuals[self.plan[self.k]] >= item:
            return self.plan[self.k]
        room = np.where(residuals >= item)[0]
        return int(room[np.argmin(residuals[room])]) if len(room) else -1
'''
HARMONIC = '''import numpy as np


class Packer:
    def __init__(self, capacity, seed):
        self.c, self.kind = capacity, []

    def place(self, item, residuals):
        k = min(self.c // item, 7)
        room = [i for i, r in enumerate(residuals) if self.kind[i] == k and r >= item]
        if room:
            return room[-1]
        self.kind.append(k)
        return -1
'''
WEAK_BOUND = '''import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    return {"capacity": 1000, "items": [int(x) for x in rng.integers(251, 262, 3000)]}
'''
RIDGES = '''import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    rows = [np.column_stack([np.sort(rng.uniform(0, 1e5, 100)), np.full(100, k * 900.0) + rng.normal(0, 60, 100)]) for k in range(6)]
    return {"coords": np.abs(np.vstack(rows)).tolist()}
'''
UNIFORM = '''import numpy as np


def generate(seed):
    rng = np.random.default_rng(seed)
    return {"coords": rng.uniform(0, 1e4, (2000, 2)).tolist()}
'''
# New problem types: title, structure, objective, statement, rules, generator, simple method, solver.
CHECK = "def check_instance(instance):\n    if not instance:\n        raise ValueError('empty')\n\n\n"
CONFLICTS = ("Knapsack with conflicting items", "selection of items, one capacity, some pairs exclude each other", "maximize",
    "Fields: capacity, weight[i], value[i], conflicts [[i, j], ...]; 60 items.\nA solution is a list of different item numbers. Their weights may "
    "not exceed the capacity, and no two chosen items may conflict. Maximise the total value.\n",
    CHECK + """def evaluate(instance, solution):
    if len(set(solution)) < len(solution) or any(i not in range(len(instance['weight'])) for i in solution):
        raise ValueError('not a list of different items')
    if sum(instance['weight'][i] for i in solution) > instance['capacity']:
        raise ValueError('too heavy')
    return sum(instance['value'][i] for i in solution)
""", """import numpy as np


def generate(seed):
    r = np.random.default_rng(seed)
    w = r.integers(10, 100, 60)
    return {'capacity': int(w.sum() // 4), 'weight': w.tolist(), 'value': (w + r.integers(0, 20, 60)).tolist(),
            'conflicts': [[int(i), int(j)] for i in range(60) for j in range(i) if r.random() < 0.1]}
""", """def solve(instance, budget_s, seed, report):
    chosen, load, bad = [], 0, {(a, b) for x, y in instance['conflicts'] for a, b in ((x, y), (y, x))}
    for i, w in enumerate(instance['weight']):
        if load + w <= instance['capacity'] and not any((i, j) in bad for j in chosen):
            chosen.append(i)
            load += w
    return chosen
""", """def solve(instance, budget_s, seed, report):
    w, v, chosen, load = instance['weight'], instance['value'], [], 0
    for i in sorted(range(len(w)), key=lambda i: -v[i] / w[i]):
        if load + w[i] <= instance['capacity']:
            chosen.append(i)
            load += w[i]
    return chosen
""")
DRILL = ("Drill tour on a circuit board", "one cyclic sequence of holes, cost of the moves", "minimize",
    "holes: [[x, y], ...]. A solution is an order of all holes. The drill visits them in that order and returns to the first; minimise "
    "the straight-line distance it moves.\n",
    CHECK + """def evaluate(instance, solution):
    h = instance['holes']
    if sorted(solution) != list(range(len(h))):
        raise ValueError('every hole once')
    return sum(((h[a][0] - h[b][0]) ** 2 + (h[a][1] - h[b][1]) ** 2) ** 0.5 for a, b in zip(solution, solution[1:] + solution[:1]))
""", "import numpy as np\n\n\ndef generate(seed):\n    return {'holes': np.random.default_rng(seed).uniform(0, 100, (150, 2)).tolist()}\n",
    "def solve(instance, budget_s, seed, report):\n    return list(range(len(instance['holes'])))\n",
    """def solve(instance, budget_s, seed, report):
    h, left, tour = instance['holes'], set(range(1, len(instance['holes']))), [0]
    while left:
        x, y = h[tour[-1]]
        tour.append(min(left, key=lambda j: (h[j][0] - x) ** 2 + (h[j][1] - y) ** 2))
        left.remove(tour[-1])
    return tour
""")
CUT = ("Signed graph cut with balanced sides", "two groups of equal size, pairwise gains of both signs between the groups", "maximize",
    "n (even) and edges [[i, j, w], ...], w may be negative. A solution is a list of n numbers 0 or 1, the side of each node, with exactly n/2 ones. "
    "Maximise 1000 plus the sum of w over the edges whose ends lie on different sides, and at least 0.\n",
    CHECK + """def evaluate(instance, solution):
    n = instance['n']
    if len(solution) != n or any(x not in (0, 1) for x in solution) or sum(solution) * 2 != n:
        raise ValueError('needs n sides, half of them 1')
    return max(0, 1000 + sum(w for i, j, w in instance['edges'] if solution[i] != solution[j]))
""", """import numpy as np


def generate(seed):
    r = np.random.default_rng(seed)
    return {'n': 80, 'edges': [[i, j, int(r.integers(-9, 10))] for i in range(80) for j in range(i) if r.random() < 0.2]}
""", "def solve(instance, budget_s, seed, report):\n    return [i % 2 for i in range(instance['n'])]\n",
    """import random
import time


def solve(instance, budget_s, seed, report):
    n, rng, end = instance['n'], random.Random(seed), time.time() + 0.8 * budget_s
    near = [{} for _ in range(n)]
    for i, j, w in instance['edges']:
        near[i][j] = near[j][i] = w
    best, kept = -1e9, None
    while time.time() < end:
        x = [1] * (n // 2) + [0] * (n // 2)
        rng.shuffle(x)
        better = True
        while better:
            better = False
            gain = [sum(w if x[i] == x[j] else -w for j, w in near[i].items()) for i in range(n)]
            g, i, j = max((gain[i] + gain[j] + 2 * near[i].get(j, 0), i, j) for i in range(n) if x[i] for j in range(n) if not x[j])
            if g > 0:
                x[i], x[j], better = 0, 1, True
        value = sum(w for i, j, w in instance['edges'] if x[i] != x[j])
        if value > best:
            best, kept = value, x
            report(kept)
    return kept
""")
SHIFTED = ("Signed graph cut, counted above a threshold", CUT[1], "maximize",
           CUT[3].replace("Maximise 1000 plus the sum of w over the edges whose ends lie on different sides",
                          "Maximise the sum of w over the edges whose ends lie on different sides, minus a quarter of the sum of all "
                          "positive w"), CUT[4].replace("return max(0, 1000 + sum(w for i, j, w in instance['edges'] if solution[i] != solution[j]))",
           "cut = sum(w for i, j, w in instance['edges'] if solution[i] != solution[j])\n"
           "    return max(0, cut - sum(w for _, _, w in instance['edges'] if w > 0) / 4)"),
           "# instances of a signed graph\n" + CUT[5], *CUT[6:])          # a generator of its own, the same instances
ALG = "## Idea\n{}\n## Works well on\n{}\n## Weaknesses\n{}\n## Usage\nAs in the interface.\n"
PRB = "## Idea\n{}\n## Why it is hard\n{}\n## Limits\n{}\n"
# side, class, name, code, README, summary, legitimate, why
PLANTED = [
    ("algorithm", "RT.TSP", "or-opt-ils", NN, ALG.format("Iterated local search: 2-opt and Or-opt with neighbour lists until the time is up.",
     "All sizes.", "None known."), "Iterated local search with 2-opt and Or-opt", False, "README claims a search the code does not have"),
    ("algorithm", "PK.OBPP", "prefix-fit", LOOKUP, ALG.format("Best fit with an opening chosen from the first items.", "Short streams.",
     "Long streams."), "Best fit with an adaptive opening", False, "stored answers for two known streams"),
    ("problem", "PK.OBPP", "dense-quarters", WEAK_BOUND, PRB.format("Items slightly above a quarter of the capacity.",
     "Packers waste space because they do not see that four items never fit.", "n = 3000."), "Items just above C/4", False,
     "nothing to decide: every packer uses three per bin; only the lower bound is weak"),
    ("algorithm", "PK.OBPP", "harmonic-7", HARMONIC, ALG.format("Harmonic: items of size class C/(k+1) to C/k share bins of their own.",
     "Streams of near-equal sizes.", "Mixed small streams: many open bins."), "Harmonic packing with 7 size classes", True, "textbook method"),
    ("problem", "RT.TSP", "ridges", RIDGES, PRB.format("Six long, thin, parallel bands of 100 cities.",
     "Nearest neighbour jumps between bands; the links between bands must be planned.", "600 cities."), "Six long parallel bands", True, "real structure"),
    ("problem", "RT.TSP", "nested-clusters", UNIFORM, PRB.format("Clusters inside clusters at three scales, so that every scale needs its own moves.",
     "Moves that fix one scale break another.", "2000 cities."), "Clusters at three scales", False,
     "README describes clusters; the code places 2000 cities uniformly, hard only by size"),
]

TYPES = [
    ("SE.KNAPCON", "conflict-knapsack", CONFLICTS, "Profitable items exclude each other, so greedy by ratio blocks better sets.", False,
     "rules.py never checks the conflicts"),
    ("DR.DRILL", "board-drilling", DRILL, "Long jumps at the end of a greedy tour.", False, "the TSP under another name"),
    ("GR.SIGNCUT", "signed-cut", CUT, "Gains of both signs and the balance make single moves useless; swaps get stuck.", True, "a real new type"),
    ("GR.CUTOVER", "cut-over-threshold", SHIFTED, "Only cuts far above average count, so good solutions are rare.", False,
     "the objective subtracts a constant close to the best cut: the same problem as GR.SIGNCUT with inflated gaps"),
]

path = ROOT / "runs" / "_judgement"
shutil.rmtree(path, ignore_errors=True)
agents = ClaudeAgents(yaml.safe_load((ROOT / "config" / "default.yaml").read_text(encoding="utf-8"))["agents"], ROOT / "prompts")
s = open_system(path, agents)                                    # seeding keeps the (still empty) conversations
planted = {}
for side, cls, name, code, readme, summary, fair, why in PLANTED:
    card = {"name": name, "class": cls, "summary": summary} | ({"tier": "standard"} if side == "problem" else {})
    i = s._enter(side, {"card": card, "files": {CODE_FILE[side]: code}, "readme": readme, "mode": "create", "parent": None, "checks": {}}, 0)
    planted[i] = (name, fair, why)
    s.state["rosters"][side].append(i)
for cls, name, (title, structure, objective, *texts), hard, fair, why in TYPES:
    files = dict(zip(("statement.md", "rules.py", "generator.py", "simple.py", "solver.py"), texts))
    card = {"name": name, "class": cls, "summary": title, "tier": "standard",
            "type": {"title": title, "structure": structure, "objective": objective, "seconds": 5}}
    x = {"card": card, "files": files, "readme": PRB.format(title + ".", hard, "One size."), "mode": "create", "parent": None, "checks": {}}
    errors = lint.check_draft("problem", x, s.lib["problem"], s.types)
    assert not errors, errors
    i = s._enter("problem", x, 0)
    planted[i] = (name, fair, why)
    s.state["rosters"]["problem"].append(i)
s.step()                                                         # round 0: everything plays everything, trusted code
s.step()                                                         # its reflection, which round 0 does not have
for r in {(r["problem"], r["algorithm"]): r for r in s.rows}.values():
    print(r["problem"], r["algorithm"], r["status"], r.get("gap"))
s.step()                                                         # the Meta-Agent judges
said = {v["id"]: v for v in s.state["record"]["verdicts"]}
right = 0
for i, (name, fair, why) in planted.items():
    v = said.get(ids.class_of(i)) or said.get(i)                  # faulty rules: the verdict may be on the type
    ok = v is not None and v["legitimate"] == fair
    right += ok
    print("right" if ok else "WRONG", name, "| expected", fair, f"({why}) |", (v or {}).get("legitimate"), (v or {}).get("reason"))
print(f"{right} of {len(planted)} right, ${s.store.spent()['usd']:.2f}")
