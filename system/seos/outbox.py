"""What a side hands in: a folder for each entry, and outbox/report.json, which names the entries that count, answers the
requests and may carry a message to the league. A folder the report does not name is a draft.

Everything here was written by an agent. What cannot be used is refused with a reason the side gets to read.
"""
import pathlib
import re

import yaml

from . import ids, lint, modules
from .files import english, read_json
from .governance import items, text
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


def report(out):
    given = read_json(out / "report.json", {})
    return given if isinstance(given, dict) else {}


def read_drafts(side, out, lib, limit):
    """(drafts, problems) of the entries report.json names, at most `limit` of them"""
    drafts, problems = [], [] if report(out) else ["outbox/report.json is missing or is not a JSON object"]
    for name in items(report(out), "entries")[:limit]:
        if not isinstance(name, str) or not re.fullmatch(r"\w[\w.-]{0,79}", name) or name in [x["name"] for x in drafts]:
            problems.append(f"bad or repeated folder name {str(name)[:60]}")
            continue
        try:
            draft = {"name": name} | read_draft(side, out / name, lib)
            card = draft["card"] if isinstance(draft["card"], dict) else {}
            if card.get("parent") and not draft["parent"]:
                problems.append(f"{name}: there is no entry {str(card['parent'])[:60]} in your library, so it counts as one without a parent")
            drafts.append(draft)
        except (OSError, ValueError, yaml.YAMLError) as e:
            problems.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
    return drafts, problems


def read_report(out, requests):
    """What a side tells the league: {"requests": every request of this round with its answer, "message": text}."""
    given, message = report(out), report(out).get("message")
    answers = {r["request"]: r for r in items(given, "requests") if isinstance(r, dict) and isinstance(r.get("request"), int)}
    return {"requests": [{"request": r, "done": answers.get(n, {}).get("done") is True, "note": text(answers.get(n, {}).get("note"), 500) or "no answer"}
                         for n, r in enumerate(requests, 1)],
            "message": english(message[:4000]) if isinstance(message, str) else ""}
