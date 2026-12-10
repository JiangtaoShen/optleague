"""Local half of the automatic checks: format, static scan and the held-out block."""
import ast
import re

from .classes import REGISTRY, TIERS
from .library import code_hash

ENTRY_POINT = {("problem", None): ("generate", ast.FunctionDef), ("algorithm", "solve"): ("solve", ast.FunctionDef),
               ("algorithm", "online"): ("Packer", ast.ClassDef), ("algorithm", "blackbox"): ("optimize", ast.FunctionDef)}
ALLOWED_IMPORTS = {"numpy", "scipy", "numba", "math", "random", "time", "heapq", "bisect", "itertools", "functools",
                   "collections", "operator", "dataclasses", "typing", "statistics", "__future__"}
BANNED_NAMES = {"eval", "exec", "open", "compile", "__import__", "globals", "breakpoint", "input"}
README_HEADINGS = {"problem": ("Idea", "Why it is hard", "Limits"),
                   "algorithm": ("Idea", "Works well on", "Weaknesses", "Usage")}
NOT_ACCEPTED = "E17: submission not accepted"


def scan_code(side, class_code, code):
    if len(code) > 60000:
        return ["code is longer than 60000 characters"]
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError) as e:
        return [f"syntax error: {e}"]
    errors = []
    for node in ast.walk(tree):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
               [node.module or "."] if isinstance(node, ast.ImportFrom) else []
        errors += [f"import of {m} is not allowed" for m in mods if m.split(".")[0] not in ALLOWED_IMPORTS]
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            errors.append(f"use of {node.id} is not allowed")
        if isinstance(node, ast.Attribute) and re.fullmatch(r"__(?!init__|call__|len__|lt__|iter__|next__)\w+__", node.attr):
            errors.append(f"access to {node.attr} is not allowed")
    name, kind = ENTRY_POINT[side, REGISTRY[class_code].KIND if side == "algorithm" else None]
    if not any(isinstance(n, kind) and n.name == name for n in tree.body):
        errors.append(f"{name} is not defined at top level")
    return sorted(set(errors))


def check_readme(side, text):
    errors = [f"README.md needs a '## {h}' section" for h in README_HEADINGS[side]
              if not re.search(rf"^##\s+{re.escape(h)}\s*$", text, re.M)]
    if len(text.splitlines()) > 80:
        errors.append("README.md is longer than 80 lines")
    return errors


def sealed_text(text, patterns):
    return any(re.search(p, text, re.I) for p in patterns)


def check_draft(side, meta, code, readme, library, sealed_patterns):
    """Returns a list of errors; empty means the draft may go to the HPC checks. readme=None: not written yet."""
    if not isinstance(meta, dict):
        return ["card.yaml must be a mapping"]
    if meta.get("class") not in REGISTRY:
        return [NOT_ACCEPTED]
    text = "\n".join([str(meta.get("name")), str(meta.get("summary")), readme or "", code])
    if sealed_text(text, sealed_patterns):
        return [NOT_ACCEPTED]
    errors = []
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,39}", str(meta.get("name"))):
        errors.append("name must be 3-40 characters of a-z, 0-9 and '-'")
    if not isinstance(meta.get("summary"), str) or not 1 <= len(meta["summary"]) <= 60 or "|" in meta["summary"]:
        errors.append("summary must be 1-60 characters without '|'")
    if side == "problem" and meta.get("tier") not in TIERS:
        errors.append(f"tier must be one of {list(TIERS)}")
    twin = library.find_hash(code_hash(code))
    if twin:
        errors.append(f"code is identical to {twin}; use mode 'select' instead")
    return errors + (check_readme(side, readme) if readme is not None else []) + scan_code(side, meta["class"], code)
