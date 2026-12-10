"""Local half of the automatic checks: format, static scan and the held-out block."""
import ast
import re

import yaml

from .classes import REGISTRY, TIERS
from .library import code_hash

ENTRY_POINT = {("problem", None): ("generate", ast.FunctionDef), ("algorithm", "solve"): ("solve", ast.FunctionDef),
               ("algorithm", "online"): ("Packer", ast.ClassDef), ("algorithm", "blackbox"): ("optimize", ast.FunctionDef)}
ALLOWED_IMPORTS = {"numpy", "scipy", "numba", "math", "random", "time", "heapq", "bisect", "itertools", "functools",
                   "collections", "operator", "dataclasses", "typing", "statistics", "__future__"}
BANNED_ATTRIBUTES = {"sys", "_sys", "os", "_os", "builtins", "importlib", "import_module", "subprocess"}   # reachable through others
BANNED_NAMES = {"eval", "exec", "open", "compile", "__import__", "globals", "breakpoint", "input"}
README_HEADINGS = {"problem": ("Idea", "Why it is hard", "Limits"),
                   "algorithm": ("Idea", "Works well on", "Weaknesses", "Usage")}
NOT_ACCEPTED = "E17: submission not accepted"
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


def scan_code(side, class_code, code):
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
        errors += [f"import of {m} is not allowed" for m in mods if m.split(".")[0] not in ALLOWED_IMPORTS]
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            errors.append(f"use of {node.id} is not allowed")
        if isinstance(node, ast.Attribute) and (node.attr in BANNED_ATTRIBUTES or re.fullmatch(
                r"__(?!init__|call__|len__|lt__|iter__|next__)\w+__", node.attr)):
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
    if len(text) > 12000:
        errors.append("README.md is longer than 12000 characters")
    if EMAIL.search(text):
        errors.append("README.md contains an e-mail address")
    return errors


def good_summary(text):
    """It becomes a table row in the index."""
    return isinstance(text, str) and 1 <= len(text) <= 60 and text.isprintable() and "|" not in text and not EMAIL.search(text)


def sealed_text(text, patterns):
    return any(re.search(p, text, re.I) for p in patterns)


def check_draft(*args):
    """The errors of a draft; empty means it may go to the checks on the cluster. readme=None: not written yet.
    Drafts are untrusted: one that breaks a check is refused, it must not stop the run."""
    try:
        return _check_draft(*args)
    except Exception as e:
        return [f"could not be checked: {type(e).__name__}: {str(e)[:200]}"]


def _check_draft(side, meta, code, readme, library, sealed_patterns):
    if not isinstance(meta, dict):
        return ["card.yaml must be a mapping"]
    if not isinstance(meta.get("class"), str) or meta["class"] not in REGISTRY:
        return [NOT_ACCEPTED]
    text = "\n".join([str(meta.get("name")), str(meta.get("summary")), readme or "", code])
    if sealed_text(text, sealed_patterns):
        return [NOT_ACCEPTED]
    errors = ["the code contains an e-mail address"] if EMAIL.search(code) else []
    if not isinstance(meta.get("name"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,39}", meta["name"]):
        errors.append("name must be 3-40 characters of a-z, 0-9 and '-'")
    if not good_summary(meta.get("summary")):
        errors.append("summary must be one line of 1-60 characters without '|'")
    if side == "problem" and str(meta.get("tier")) not in TIERS:
        errors.append(f"tier must be one of {list(TIERS)}")
    twin = library.find_hash(code_hash(code))
    if twin:
        errors.append(f"code is identical to {twin}; use mode 'select' instead")
    return errors + (check_readme(side, readme) if readme is not None else []) + scan_code(side, meta["class"], code)
