"""CO-Bench problems (shelf/co-bench, evaluation only) as tasks for an exported algorithm agent; used by benchmark.py.

A task has a statement, the rules that decide what a solution costs, and two disjoint sets of instances: trial instances, on which
the agent gets the results of its attempts, and test instances, which are used only after every design is finished.
Instances are those of the benchmark, unchanged but for two things: they are JSON, and they hold no answers. Several files carry
the best known value, bounds or an optimal tour next to the data; these fields are taken out and the agent is told so.
A score is the benchmark's own normalised one: 1 is the best known solution, 0 a run without a valid one.
"""
import ast
import base64
import importlib.util
import json
import math
import pathlib
import random
import warnings
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent / "shelf" / "co-bench"
MAX_CHARS = 400_000             # of an instance as JSON
SECONDS = 10                    # of a run, the benchmark's own limit
ANSWERS = {"best_known": 1, "lower_bound": 1, "upper_bound": 1, "opt": 0, "label_tour": None}    # taken out of the instances; what the rules see instead
FAILED = "x"                    # what the benchmark's norm_score passes on unchanged

# code: (folder, family, objective). One family counts once in the main analysis. The others of the 36 are left out, for reasons that have nothing to
# do with results: Assignment problem (polynomial), Maximal independent set (instances too large), Constrained guillotine cutting,
# Packing unequal circles / rectangles and their area versions (fewer than 10 instances), Travelling salesman problem (a type of the run).
PROBLEMS = {
    "SC.AIRLAND": ("Aircraft landing", "single-stage scheduling", "minimize"),
    "PK.ASSORT": ("Assortment problem", "two-dimensional cutting", "minimize"),
    "PK.BINPACK": ("Bin packing - one-dimensional", "one-dimensional packing", "maximize"),
    "LO.CAPWL": ("Capacitated warehouse location", "facility location", "minimize"),
    "SC.DUEDATE": ("Common due date scheduling", "single-stage scheduling", "minimize"),
    "PK.NGCUT": ("Constrained non-guillotine cutting", "two-dimensional cutting", "maximize"),
    "PK.CONTWT": ("Container loading with weight restrictions", "container loading", "maximize"),
    "PK.CONTAIN": ("Container loading", "container loading", "maximize"),
    "GR.CORPTAX": ("Corporate structuring", "tree structure", "maximize"),
    "AS.CREW": ("Crew scheduling", "crew and set selection", "minimize"),
    "AS.EQPART": ("Equitable partitioning problem", "balanced partition", "minimize"),
    "GR.STEINER": ("Euclidean Steiner problem", "geometric networks", "maximize"),
    "SC.FLOWSHOP": ("Flow shop scheduling", "shop scheduling", "maximize"),
    "AS.GAP": ("Generalised assignment problem", "generalised assignment", "maximize"),
    "GR.COLOUR": ("Graph colouring", "graph colouring", "minimize"),
    "SC.HYBRID": ("Hybrid Reentrant Shop Scheduling", "reentrant shop", "minimize"),
    "SC.JOBSHOP": ("Job shop scheduling", "shop scheduling", "maximize"),
    "KN.MDMKP": ("Multi-Demand Multidimensional Knapsack problem", "knapsack", "maximize"),
    "KN.MKP": ("Multidimensional knapsack problem", "knapsack", "maximize"),
    "SC.OPENSHOP": ("Open shop scheduling", "shop scheduling", "maximize"),
    "GR.RCSP": ("Resource constrained shortest path", "constrained paths", "minimize"),
    "AS.SETCOVER": ("Set covering", "set covering", "minimize"),
    "AS.SETPART": ("Set partitioning", "set partitioning", "minimize"),
    "LO.UNCAPWL": ("Uncapacitated warehouse location", "facility location", "minimize"),
    "PK.GUILLOT": ("Unconstrained guillotine cutting", "two-dimensional cutting", "maximize"),
    "RT.PERIOD": ("Vehicle routing: period routing", "period routing", "minimize"),
    "LO.PMEDCAP": ("p-median - capacitated", "p-median", "maximize"),
    "LO.PMED": ("p-median - uncapacitated", "p-median", "minimize"),
}

RULES = '''"""What a solution costs: evaluate(instance, solution). The rules are those of the benchmark the problem comes from."""
import math


def _native(x):
    """JSON back to what the rules work with: keys that are numbers, and pairs written as "i,j"."""
    if isinstance(x, dict):
        return {_key(k): _native(v) for k, v in x.items()}
    return [_native(v) for v in x] if isinstance(x, list) else x


def _key(k):
    if not isinstance(k, str):
        return k
    try:
        return int(k)
    except ValueError:
        pass
    try:
        return tuple(int(p) for p in k.strip("()").split(",")) if "," in k else k
    except ValueError:
        return k


_kept = {}


def check_instance(instance):
    _kept["instance"] = _native(instance)


def evaluate(instance, solution):
    if not isinstance(solution, dict):
        raise ValueError("a solution is a dict")
    solution = {str(k): _native(v) for k, v in solution.items()}
    given = _kept["instance"] if "instance" in _kept else _native(instance)
    if set(solution) & (set(given) | set(__HIDDEN__)):
        raise ValueError("a solution must not name fields of the instance")
    value = float(eval_func(**given, **__HIDDEN__, **solution))
    if not math.isfinite(value):
        raise ValueError("the value is not a finite number")
    return value


# ---------- the benchmark's own code ----------
'''


def module(folder):
    spec = importlib.util.spec_from_file_location("cobench_config", ROOT / folder / "config.py")
    m = importlib.util.module_from_spec(spec)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        spec.loader.exec_module(m)
    return m


def to_json(x):
    """The same data as JSON would keep it, with pairs as keys written "i,j" and sets as sorted lists."""
    if isinstance(x, dict):
        return {",".join(map(str, k)) if isinstance(k, tuple) else str(k): to_json(v) for k, v in x.items()}
    if isinstance(x, (set, frozenset)):
        return sorted(map(to_json, x))
    if isinstance(x, (list, tuple)):
        return [to_json(v) for v in x]
    if hasattr(x, "tolist"):
        return to_json(x.tolist())
    return x


def shape(x, depth=0):
    if isinstance(x, dict):
        if not x or depth > 2:
            return "dict"
        k = next(iter(x))
        if depth and not str(k).lstrip("-").replace(",", "").isdigit():
            return "{" + ", ".join(f"{k}: {shape(v, depth + 1)}" for k, v in x.items()) + "}"
        return f'dict like {{"{k}": {shape(x[k], depth + 1)}, ...}}, {len(x)} entries'
    if isinstance(x, list):
        return "an empty list" if not x else f"list of {len(x)} x ({shape(x[0], depth + 1)})" if depth < 3 else "list"
    return type(x).__name__


def functions(source, names):
    """The source of these top-level functions and of the module's imports and constants they may need."""
    tree, out = ast.parse(source), []
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)) or isinstance(n, ast.FunctionDef) and n.name in names or \
                isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") not in ("DESCRIPTION", ""):
            out.append(ast.get_source_segment(source, n))
    return "\n\n\n".join(out) + "\n"


class Task:
    """trial and test: [{"case": file and number, "instance": JSON}]."""

    def __init__(self, code, seed, n_trial, n_test):
        self.code, (self.folder, self.family, self.objective) = code, PROBLEMS[code]
        self.module = module(self.folder)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            source = (ROOT / self.folder / "config.py").read_text(encoding="utf-8")
            helpers = {n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)} - {"solve", "load_data", "load_data2", "load_flowshop1", "norm_score", "get_dev", "_parse_single_case"}
            self.normed = hasattr(self.module, "norm_score")
            cases = self._cases()
            rng = random.Random(f"{seed}/{code}")
            rng.shuffle(cases)
            if len(cases) >= 40:                 # the smaller half of a large collection is mostly solved to optimality by anything
                middle = sorted(c["size"] for c in cases)[len(cases) // 2]
                cases = [c for c in cases if c["size"] >= middle]
            cases = self._spread(cases)
            self.trial, self.test = cases[:n_trial], cases[n_trial:n_trial + n_test]
            hidden = {k: v for k, v in ANSWERS.items() if k in self.hidden}
            self.rules = RULES.replace("__HIDDEN__", repr(hidden)) + "\n\n" + functions(source, helpers)
            self.statement = self._statement(source)

    def _cases(self):
        out, self.hidden = [], set()
        for f in sorted((ROOT / self.folder).rglob("*")):
            if not f.is_file() or f.name == "config.py" or f.name.startswith(".") or f.stat().st_size > 30e6:
                continue
            for i, c in enumerate(self.module.load_data(str(f))):
                self.hidden |= set(ANSWERS) & set(c)
                kept = {k: v for k, v in c.items() if k not in ANSWERS}
                if kept.get("problem_type") == "min":                # generalised assignment: its two kinds have opposite objectives
                    continue
                try:
                    text = json.dumps(to_json(kept), allow_nan=False)
                except ValueError:
                    continue
                known = {k: c[k] for k in ("best_known", "lower_bound") if c.get(k) is not None}
                if len(text) > MAX_CHARS or not self.score(1.0, {"file": f.name, "number": i, "known": known}):
                    continue
                out.append({"file": f.name, "number": i, "known": known, "size": len(text), "instance": json.loads(text)})
        return out

    @staticmethod
    def _spread(cases):
        """One of each file in turn, so that no file crowds out the others."""
        by, out = {}, []
        for c in cases:
            by.setdefault(c["file"], []).append(c)
        while any(by.values()):
            out += [q.pop(0) for q in by.values() if q]
        return out

    def score(self, value, case):
        """The benchmark's normalised score of a raw value: 1 for the best known solution; None if it knows none for this case."""
        if not self.normed:
            v = value * next((case["known"][k] for k in ("best_known", "lower_bound") if k in case["known"]), 1.0)
        else:
            if value == 0 and self.objective == "minimize":
                value = 1e-12
            padded = [FAILED] * case["number"] + [value]
            try:
                v = self.module.norm_score({case["file"]: (padded, None)})[case["file"]][0][case["number"]]
            except (KeyError, IndexError, ZeroDivisionError, TypeError):
                return None
        return max(0.0, v) if isinstance(v, (int, float)) and math.isfinite(v) else None

    def _statement(self, source):
        doc = ast.get_docstring(next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "solve")) or ""
        example = self.trial[0]["instance"]
        fields = "\n".join(f"- {k}: {shape(v, 1)}" for k, v in example.items())
        gone = f"\nNot in the instance, although the text below may name them: {', '.join(sorted(self.hidden))}." if self.hidden else ""
        raw = "\nWhere the text below speaks of a score relative to a best known value or a bound, evaluate() has 1 in its place." if self.hidden else ""
        return f"""# {self.code} {self.folder}

Objective: {self.objective} what evaluate() in {self.code}.rules.py returns. Time limit of a run: {SECONDS} s.

## The instance
JSON, with these fields (sizes are those of one instance):
{fields}
Keys of a dict are strings; a pair of numbers as a key is written "i,j".{gone}{raw}

## The problem
{self.module.DESCRIPTION.strip()}

## Its parameters and its solution
The text below describes a function that takes the fields of the instance as arguments. Yours is solve(instance, budget_s, seed, report); its
solution is the dict described under what is returned.

{doc.strip()}
"""

    def generator(self, which):
        """The code of generate(seed), which returns the case with that number of `which` ("trial" or "test")."""
        data = base64.b85encode(zlib.compress(json.dumps([c["instance"] for c in getattr(self, which)]).encode(), 9)).decode()
        return f"import base64\nimport json\nimport zlib\n\nDATA = {data!r}\n\n\ndef generate(seed):\n    return json.loads(zlib.decompress(base64.b85decode(DATA)))[seed]\n"

    def type(self):
        return {"rules": self.rules, "seconds": SECONDS, "objective": self.objective}


class Tours(Task):
    """The benchmark's travelling salesman instances of 500 cities, in the form of the league's own type RT.TSP: a type the agent
    has worked on, on instances it has not. The benchmark's tours give the best known values; they can be beaten by a fifth of a percent."""
    FILE, SCALE = "tsp500_test_concorde.txt", 1e6

    def __init__(self, seed, n_trial, n_test, types):
        self.code, self.folder, self.family = "RT.TSP", "Travelling salesman problem", "mastered type"
        self.objective, self.normed, self.hidden = "minimize", True, {"label_tour"}
        cases = []
        for i, c in enumerate(module(self.folder).load_data(str(ROOT / self.folder / self.FILE))):
            at = [[x * self.SCALE, y * self.SCALE] for x, y in c["nodes"]]
            tour = c["label_tour"]
            cases.append({"file": self.FILE, "number": i, "size": len(json.dumps(at)), "instance": {"coords": at},
                          "known": {"best_known": sum(math.dist(at[a], at[b]) for a, b in zip(tour, tour[1:] + tour[:1]))}})
        random.Random(f"{seed}/RT.TSP").shuffle(cases)
        self.trial, self.test = cases[:n_trial], cases[n_trial:n_trial + n_test]
        self.spec, texts = types.spec("RT.TSP"), types.files("RT.TSP")
        self.rules, self.statement = texts["RT.TSP.rules.py"], texts["RT.TSP.md"]

    def score(self, value, case):
        return case["known"]["best_known"] / value if value > 0 else None

    def type(self):
        return self.spec
