"""What a side hands in: its roster with the new entries, its answers to requests, and changes to its own library.

Everything here was written by an agent. What cannot be used is refused with a reason the side gets to read.
"""
import pathlib
import re

import yaml

from . import ids, lint, modules
from .classes import REGISTRY
from .files import read_json, write
from .governance import text
from .library import CODE_FILE, SOLVER

TYPE_FILES = ("statement.md", "rules.py", "simple.py")


def read_draft(side, d, lib=None, parent=None, readme=True):
    """{card, files, readme, modules, module_errors}. A problem of an existing type may leave out its solver: then it gets that of
    its parent, or the latest one of the type. modules: {"code": {path: text}, "solver": {...}}, what the code and the solver
    import from the side's kb/ as it is now."""
    card, files = lint.read_card(d / "card.yaml"), {CODE_FILE[side]: (d / CODE_FILE[side]).read_text(encoding="utf-8")}
    kb, inherited = pathlib.Path(d).parent.parent / "kb", None
    if side == "problem" and isinstance(card, dict) and str(card.get("class")) not in REGISTRY:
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
            found[part], e = modules.resolve(files[f], kb, lint.ALLOWED_IMPORTS)
            errors += [f"{f}: {x}" for x in e]
    errors += [f"kb/{m} has changed since the solver.py this entry inherits was accepted, and one entry holds one version of "
               f"a module: hand in solver.py again, or import another module" for m in found["code"]
               if m in found["solver"] and found["code"][m] != found["solver"][m]]
    return {"card": card, "files": files, "readme": (d / "README.md").read_text(encoding="utf-8") if readme else None,
            "modules": found, "module_errors": errors}


def defined_here(drafts):
    """{class: draft} of the drafts that define a problem type."""
    return {x["card"]["class"]: x for x in drafts if isinstance(x["card"], dict) and "type" in x["card"]}


def definer_of(x, defined, types):
    """The draft that defines the type of problem x in this same round, if x is another problem of that type; else None."""
    card = x["card"]
    if not isinstance(card, dict) or "type" in card or str(card.get("class")) in types:
        return None
    return defined.get(str(card.get("class")))


def with_type_of(x, definer):
    """(the draft as it is entered, the draft as it is checked) for a problem of the type that `definer` defines in the same
    round. Without a solver of its own it takes the definer's, as it would take the latest of the type in a later round. For
    the checks it also carries the type, so that it is checked and tried as the definer is."""
    if SOLVER not in x["files"] and SOLVER in definer["files"]:
        x = x | {"files": x["files"] | {SOLVER: definer["files"][SOLVER]},
                 "modules": (x.get("modules") or {}) | {"solver": (definer.get("modules") or {}).get("solver", {})}}
    checked = x | {"card": x["card"] | {"type": definer["card"]["type"]},
                   "files": {f: definer["files"][f] for f in TYPE_FILES if f in definer["files"]} | x["files"]}
    return x, checked


def read_roster(side, out, lib, plan):
    """(selected entries, drafts, problems) from roster.json"""
    roster = read_json(out / "roster.json", [])
    selected, drafts, problems = [], [], []
    for item in (roster if isinstance(roster, list) else [])[:plan[f"{side}_roster"]]:
        item = item if isinstance(item, dict) else {}
        mode, name, parent = item.get("mode"), str(item.get("dir")), None
        if mode == "select":
            if lib.playable(str(item.get("id"))):
                selected.append(item["id"])
            else:
                problems.append(f"cannot select {str(item.get('id'))[:60]}")
            continue
        if mode == "refine":
            parent = str(item.get("parent"))
        if mode not in ("refine", "create"):
            problems.append(f"bad roster item {str(item)[:100]}")
        elif not re.fullmatch(r"\w[\w.-]{0,79}", name) or name in [x["name"] for x in drafts]:
            problems.append(f"bad or repeated folder name {name[:60]}")
        elif parent and parent not in lib.cards:
            problems.append(f"{name}: unknown parent {parent[:60]}")
        else:
            try:
                draft = {"name": name, "mode": mode, "parent": parent} | read_draft(side, out / name, lib, parent)
                cls = draft["card"].get("class") if isinstance(draft["card"], dict) and "type" in draft["card"] else None
                if cls and cls in [x["card"]["class"] for x in drafts if isinstance(x["card"], dict) and "type" in x["card"]]:
                    raise ValueError("another entry of this roster defines the same type")
                drafts.append(draft)
            except (OSError, ValueError, yaml.YAMLError) as e:
                problems.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
    return selected, drafts, problems


def read_replies(out, requests):
    """Every request of this round with the side's answer to it."""
    given = read_json(out / "replies.json", [])
    given = {r.get("request"): r for r in (given if isinstance(given, list) else [])
             if isinstance(r, dict) and isinstance(r.get("request"), int)}
    return [{"request": r, "done": given.get(n, {}).get("done") is True, "note": text(given.get(n, {}).get("note"), 500) or "no answer"}
            for n, r in enumerate(requests, 1)]


def read_message(out):
    """What a side wants the league to know."""
    p = out / "to_league.md"
    return p.read_text(encoding="utf-8", errors="replace")[:4000] if p.is_file() else ""


def tidy(side, out, lib):
    """A side keeps its own library: it retires entries and corrects summaries and READMEs.
    Returns (what was done, problems)."""
    done, problems = [], []
    changes = read_json(out / "library.json", [])
    for x in changes if isinstance(changes, list) else []:
        x = x if isinstance(x, dict) else {}
        entry_id, why, summary = str(x.get("id")), text(x.get("retire"), 300), x.get("summary")
        if why and entry_id in lib.cards and lib.cards[entry_id]["status"] == "active":
            lib.update(entry_id, why, status="retired")
            done.append({"id": entry_id, "retired": why})
        elif entry_id in lib.cards and lint.good_line(summary):
            lib.update(entry_id, "corrected by its side", summary=summary)
            done.append({"id": entry_id, "summary": summary})
        else:
            problems.append(f"library.json: cannot do {str(x)[:100]}")
    for p in sorted(p for p in out.glob("*.md") if p.stem in lib.cards and p.is_file()):
        readme, target = p.read_text(encoding="utf-8", errors="replace"), lib.dir(p.stem) / "README.md"
        errors = lint.check_readme(side, readme)
        if errors:
            problems.append(f"{p.name}: {'; '.join(errors)}")
        elif readme != target.read_text(encoding="utf-8"):
            write(target, readme)
            if lib.cards[p.stem]["status"] == "published":       # approved with another README
                lib.update(p.stem, "new README, to be approved again", status="active")
            lib.log(f"{p.stem}: README corrected by its side")
            done.append({"id": p.stem, "readme": True})
    return done, problems
