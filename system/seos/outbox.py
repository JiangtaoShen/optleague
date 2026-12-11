"""What a side hands in: its roster with the new entries, its answers to requests, and changes to its own library.

Everything here was written by an agent. What cannot be used is refused with a reason the side gets to read.
"""
import re

import yaml

from . import ids, lint
from .files import read_json, write
from .governance import text
from .library import CODE_FILE


def read_entry(side, d):
    return (lint.read_card(d / "card.yaml"),
            (d / CODE_FILE[side]).read_text(encoding="utf-8"), (d / "README.md").read_text(encoding="utf-8"))


def read_roster(side, out, lib, plan):
    """(selected entries, drafts, problems) from roster.json"""
    roster = read_json(out / "roster.json", [])
    selected, drafts, problems = [], [], []
    for item in (roster if isinstance(roster, list) else [])[:plan[f"{side}_roster"]]:
        item = item if isinstance(item, dict) else {}
        mode, name, parent = item.get("mode"), str(item.get("dir")), None
        if mode == "select":
            if lib.playable(str(item.get("id"))) and ids.class_of(item["id"]) in plan["classes"]:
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
                card, code, readme = read_entry(side, out / name)
                drafts.append({"name": name, "mode": mode, "parent": parent, "card": card, "code": code, "readme": readme})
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


def tidy(side, out, lib, sealed):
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
        elif entry_id in lib.cards and lint.good_summary(summary) and not lint.sealed_text(summary, sealed):
            lib.update(entry_id, "corrected by its side", summary=summary)
            done.append({"id": entry_id, "summary": summary})
        else:
            problems.append(f"library.json: cannot do {str(x)[:100]}")
    for p in sorted(p for p in out.glob("*.md") if p.stem in lib.cards):
        readme, target = p.read_text(encoding="utf-8", errors="replace"), lib.dir(p.stem) / "README.md"
        errors = [lint.NOT_ACCEPTED] if lint.sealed_text(readme, sealed) else lint.check_readme(side, readme)
        if errors:
            problems.append(f"{p.name}: {'; '.join(errors)}")
        elif readme != target.read_text(encoding="utf-8"):
            write(target, readme)
            if lib.cards[p.stem]["status"] == "published":       # approved with another README
                lib.update(p.stem, "new README, to be approved again", status="active")
            lib.log(f"{p.stem}: README corrected by its side")
            done.append({"id": p.stem, "readme": True})
    return done, problems
