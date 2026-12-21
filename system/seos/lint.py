"""Local half of the automatic checks: format and static scan."""
import ast
import re

import yaml

from .catalogue import CODE, OBJECTIVES, SECONDS
from .classes import REGISTRY, TIERS
from .library import CODE_FILE, SOLVER, code_hash
from .modules import names as module_names, pack

ENTRY_POINTS = {"generator": ["generate"], "solve": ["solve"], "online": ["Packer"], "rules": ["check_instance", "evaluate"], "module": [],
                "bench": ["main"]}
ALLOWED_IMPORTS = {"numpy", "scipy", "numba", "math", "random", "time", "heapq", "bisect", "itertools", "functools",
                   "collections", "operator", "dataclasses", "typing", "statistics", "__future__"}
BANNED_ATTRIBUTES = {"sys", "_sys", "os", "_os", "builtins", "importlib", "import_module", "subprocess"}   # reachable through others
BANNED_NAMES = {"eval", "exec", "open", "compile", "__import__", "globals", "breakpoint", "input"}
README_HEADINGS = {"problem": ("Idea", "Why it is hard", "Limits"),
                   "algorithm": ("Idea", "Works well on", "Weaknesses", "Usage")}
# Claude Code tells its agents the e-mail address of the account, and the libraries are meant to be shared.
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.(com|cn|org|net|edu|io|uk|de)\b", re.I)


class CardLoader(yaml.SafeLoader):
    """Without aliases, with which a few lines can stand for gigabytes."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("aliases are not allowed")
        return super().compose_node(parent, index)


def read_card(path):
    text = path.read_text(encoding="utf-8")
    if len(text) > 2000:
        raise ValueError("card.yaml is longer than 2000 characters")
    try:
        return yaml.load(text, CardLoader)
    except RecursionError:
        raise ValueError("card.yaml is nested too deeply")


def scan_code(kind, code, own=()):
    """own: top-level names of the side's own modules that the code may import besides the allowed packages."""
    if len(code) > 60000:
        return ["code is longer than 60000 characters"]
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        return [f"syntax error: {e}"]
    errors = []
    for node in ast.walk(tree):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
               [node.module or "."] if isinstance(node, ast.ImportFrom) else []
        errors += [f"import of {m} is not allowed" for m in mods if m.split(".")[0] not in ALLOWED_IMPORTS | set(own)]
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            errors.append(f"use of {node.id} is not allowed")
        if isinstance(node, ast.Attribute) and (node.attr in BANNED_ATTRIBUTES or re.fullmatch(
                r"__(?!init__|call__|len__|lt__|iter__|next__)\w+__", node.attr)):
            errors.append(f"access to {node.attr} is not allowed")
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    errors += [f"{name} is not defined at top level" for name in ENTRY_POINTS[kind] if name not in defined]
    return sorted(set(errors))


def draft_code(side, draft):
    """(code, solver) of a draft as the worker runs them: with the modules of kb/ they import."""
    mods, files = draft.get("modules") or {}, draft["files"]
    solver = files.get(SOLVER)
    return pack(files[CODE_FILE[side]], mods.get("code") or {}), pack(solver, mods.get("solver") or {}) if solver else None


def check_modules(draft):
    mods = draft.get("modules") or {}
    every = {**(mods.get("solver") or {}), **(mods.get("code") or {})}
    return list(draft.get("module_errors") or []) + [f"kb/{p}: {e}" for p, t in every.items()
                                                    for e in scan_code("module", t, module_names(every))] + \
        [f"kb/{p} contains an e-mail address" for p, t in every.items() if EMAIL.search(t)]


def check_readme(side, text):
    errors = [f"README.md needs a '## {h}' section" for h in README_HEADINGS[side]
              if not re.search(rf"^##\s+{re.escape(h)}\s*$", text, re.M)]
    if len(text.splitlines()) > 80:
        errors.append("README.md is longer than 80 lines")
    if len(text) > 12000:
        errors.append("README.md is longer than 12000 characters")
    if EMAIL.search(text):
        errors.append("README.md contains an e-mail address")
    return errors


def good_line(text, limit=60):
    """It becomes a cell in a table."""
    return isinstance(text, str) and 1 <= len(text) <= limit and text.isprintable() and "|" not in text and not EMAIL.search(text)


TYPE_KEYS = {"title", "structure", "objective", "seconds"}


def check_type(code, about, files, types, allowed):
    """A new problem type: its code, its description in the card and its files."""
    if not allowed:
        return ["new problem types are switched off in this run"]
    if not CODE.fullmatch(code) or code in types:
        return [f"class {code[:20]}: a new type needs a new code of the form XX.YYYY (A-Z, then A-Z and 0-9, 2 to 8 long)"]
    if not isinstance(about, dict) or set(about) != TYPE_KEYS:
        return ["type in card.yaml needs title, structure, objective and seconds, and nothing else"]
    errors = []
    if not good_line(about["title"]):
        errors.append("type.title must be one line of 1-60 characters without '|'")
    if not good_line(about["structure"], 160):
        errors.append("type.structure must be one line of 1-160 characters without '|'")
    if about["objective"] not in OBJECTIVES:
        errors.append(f"type.objective must be one of {list(OBJECTIVES)}")
    if isinstance(about["seconds"], bool) or not isinstance(about["seconds"], int) or not SECONDS[0] <= about["seconds"] <= SECONDS[1]:
        errors.append(f"type.seconds must be a whole number from {SECONDS[0]} to {SECONDS[1]}")
    missing = [f for f in ("statement.md", "rules.py", "simple.py", "solver.py") if not files.get(f)]
    if missing:
        return errors + [f"a new type also needs {', '.join(missing)}"]
    if len(files["statement.md"].splitlines()) > 120 or len(files["statement.md"]) > 12000:
        errors.append("statement.md is longer than 120 lines or 12000 characters")
    return errors + [f"rules.py: {e}" for e in scan_code("rules", files["rules.py"])] + \
        [f"simple.py: {e}" for e in scan_code("solve", files["simple.py"])]


SHORT_TIME_SHARE = 0.3     # of a type's problems at most this share may run with less time than the type's own


def type_tier(library, cls):
    """A type's own time limit: that of its seed problem, or the standard one in a type the problem side defined."""
    return next((c["tier"] for c in library.cards.values() if c["mode"] == "seed" and c["class"] == cls), "standard")


def short_time(library, cls, tier):
    """A shorter time is one way to raise the difficulty, never the only one: at most SHORT_TIME_SHARE of a type's problems
    may use it, so that the structure carries the rest."""
    seeded = any(c["mode"] == "seed" and c["class"] == cls for c in library.cards.values())
    if cls in REGISTRY and not seeded:                    # the seed itself: it sets the type's own time
        return []
    own = TIERS[type_tier(library, cls)]
    if TIERS[tier] >= own:
        return []
    mine = [c for c in library.cards.values() if c["class"] == cls and library.playable(c["id"])]
    short = sum(TIERS[c["tier"]] < own for c in mine) + 1
    if short <= SHORT_TIME_SHARE * (len(mine) + 1):
        return []
    return [f"tier {tier}: {short - 1} of the {len(mine)} problems of {cls} already run with less time than the type's own "
            f"({type_tier(library, cls)}), and at most {SHORT_TIME_SHARE:.0%} may: a shorter time is one way to raise the difficulty, "
            "never the only one. Make this problem hard by its structure at the type's own time"]


def check_draft(side, draft, library, types, new_types=True):
    """The errors of a draft {card, files, readme}; empty means it may go to the checks on the cluster. readme=None: not
    written yet.
    Drafts are untrusted: one that breaks a check is refused, it must not stop the run."""
    try:
        return _check_draft(side, draft, library, types, new_types)
    except Exception as e:
        return [f"could not be checked: {type(e).__name__}: {str(e)[:200]}"]


def _check_draft(side, draft, library, types, new_types):
    meta, files, readme = draft["card"], draft["files"], draft["readme"]
    code, solver, mods = files[CODE_FILE[side]], files.get(SOLVER), draft.get("modules") or {}
    if not isinstance(meta, dict):
        return ["card.yaml must be a mapping"]
    cls = str(meta.get("class"))
    errors = [f"{name} contains an e-mail address" for name, text in files.items() if EMAIL.search(text)]
    if "type" in meta and side == "problem":
        errors += check_type(cls, meta["type"], files, types, new_types)
    elif cls not in types.open():
        return [f"there is no problem type {cls[:20]}" + (f", it was closed: {types.own[cls]['closed']}" if cls in types.own else
                "; to define one, describe it under `type` in card.yaml" if side == "problem" else "")]
    if not isinstance(meta.get("name"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,39}", meta["name"]):
        errors.append("name must be 3-40 characters of a-z, 0-9 and '-'")
    if not good_line(meta.get("summary")):
        errors.append("summary must be one line of 1-60 characters without '|'")
    own = cls not in REGISTRY
    tiers = [t for t in TIERS if not (own and t == "extended")]
    if side == "problem" and str(meta.get("tier")) not in tiers:
        errors.append(f"tier must be one of {tiers} in {'a type of your own' if own else 'this class'}")
    elif side == "problem" and hasattr(library, "cards"):  # a league's library; the evaluation checks without one
        errors += short_time(library, cls, meta["tier"])
    if side == "problem" and own:
        errors += [f"solver.py: {e}" for e in scan_code("solve", solver, module_names(mods.get("solver") or {}))] if solver else \
            ([] if "type" in meta else ["solver.py is missing"])           # check_type has said so for a new type
    errors += check_modules(draft)
    twin = library.find_hash(code_hash(*draft_code(side, draft)))
    if twin:
        errors.append(f"code is identical to {twin}; use mode 'select' instead")
    kind = "generator" if side == "problem" else REGISTRY[cls].KIND if cls in REGISTRY else "solve"
    return errors + (check_readme(side, readme) if readme is not None else []) + scan_code(kind, code, module_names(mods.get("code") or {}))
