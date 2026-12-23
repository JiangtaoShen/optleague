"""The drafts of a side: folders in its outbox/. The one its trials showed to be the best becomes the entry of the round.

Everything here was written by an agent. What cannot be used is refused with a reason the side gets to read.
"""
import pathlib

import yaml

from . import ids, lint, modules
from .library import CODE_FILE, SOLVER

TYPE_FILES = ("statement.md", "rules.py", "simple.py")


def read_draft(side, d, lib=None, readme=True):
    """{card, parent, files, readme, modules, module_errors}. parent: the entry of lib that card.yaml names as such, or None.
    A problem of an existing type may leave out its solver: then it gets that of its parent, or the latest one of the type.
    modules: {"code": {path: text}, "solver": {...}}, what the code and the solver import from the side's kb/ as it is now."""
    card, files = lint.read_card(d / "card.yaml"), {CODE_FILE[side]: (d / CODE_FILE[side]).read_text(encoding="utf-8")}
    kb, inherited = pathlib.Path(d).parent.parent / "kb", None
    parent = card.get("parent") if isinstance(card, dict) and lib is not None else None
    parent = parent if isinstance(parent, str) and parent in lib.cards else None
    if side == "problem" and isinstance(card, dict):
        wanted = (SOLVER, *TYPE_FILES) if "type" in card else (SOLVER,)
        files |= {f: (d / f).read_text(encoding="utf-8") for f in wanted if (d / f).exists()}
        if SOLVER not in files and "type" not in card and lib is not None:
            earlier = [i for i in lib.cards if ids.class_of(i) == card.get("class") and lib.playable(i)]
            inherited = next((x for x in map(lib.solver_source, [*([parent] if parent in earlier else []), *sorted(earlier, reverse=True)])
                              if x[0]), None)
            files |= {SOLVER: inherited[0]} if inherited else {}
    found, errors = {"code": {}, "solver": {}}, []
    for part, f in (("code", CODE_FILE[side]), ("solver", SOLVER)):
        if part == "solver" and inherited:
            found["solver"] = inherited[1]
        elif files.get(f):
            found[part], e = modules.resolve(files[f], kb, lint.ALLOWED_IMPORTS | (lint.OUTSIDE_SOLVERS if part == "solver" else set()))
            errors += [f"{f}: {x}" for x in e]
    errors += [f"kb/{m} has changed since the solver.py this entry inherits was accepted, and one entry holds one version of "
               f"a module: hand in solver.py again, or import another module" for m in found["code"]
               if m in found["solver"] and found["code"][m] != found["solver"][m]]
    return {"card": card, "parent": parent, "files": files, "readme": (d / "README.md").read_text(encoding="utf-8") if readme else None,
            "modules": found, "module_errors": errors}


def off_plan(side, draft, plan):
    """Why a draft is not what the round asks of its side; None if it is."""
    card = draft["card"] if isinstance(draft["card"], dict) else {}
    if side == "problem" and plan["new_type"]:
        return None if "type" in card else "this round the league asks you to define a new type"
    if side == "problem" and "type" in card:
        return "the league did not ask for a new type this round"
    return None if card.get("class") == plan["pages"][side] else f"your type this round is {plan['pages'][side]}, not {str(card.get('class'))[:20]}"


def read_entry(side, out, name, lib):
    """(the draft of this name or None, problems)"""
    try:
        draft = {"name": name} | read_draft(side, out / name, lib)
    except (OSError, ValueError, yaml.YAMLError) as e:
        return None, [f"{name}: {type(e).__name__}: {str(e)[:200]}"]
    card = draft["card"] if isinstance(draft["card"], dict) else {}
    return draft, [f"{name}: there is no entry {str(card['parent'])[:60]} in your library, so it counts as one without a parent"] \
        if card.get("parent") and not draft["parent"] else []
