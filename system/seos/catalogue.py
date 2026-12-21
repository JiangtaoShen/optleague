"""The kinds of problems there are: those the system starts with and those the problem side has defined since.

A type never changes once it is in: with other rules it would be another type. Its files lie in the problem library under
<FAMILY>/<CODE>/type/: type.yaml, statement.md (for the solver) and rules.py (which instances and solutions are valid, and
what a solution costs).
"""
import re

import yaml

from .classes import REGISTRY
from .files import write, write_yaml

CODE = re.compile(r"[A-Z]{2}\.[A-Z][A-Z0-9]{1,7}")
SECONDS = (5, 20)               # standard time limit a new type may ask for
OBJECTIVES = ("minimize", "maximize")


class Catalogue:
    def __init__(self, library_root):
        self.root, self.own = library_root, {}
        for p in sorted(library_root.glob("*/*/type/type.yaml")):
            t = yaml.safe_load(p.read_text(encoding="utf-8"))
            self.own[t["code"]] = t

    def __contains__(self, code):
        return code in REGISTRY or code in self.own

    def open(self):
        return [*REGISTRY, *(c for c, t in self.own.items() if not t["closed"])]

    def dir(self, code):
        return self.root.joinpath(*code.split("."), "type")

    def add(self, code, about, statement, rules, rnd):
        d = self.dir(code)
        write(d / "statement.md", statement)
        write(d / "rules.py", rules)
        self._save({"code": code, **about, "round": rnd, "closed": ""})

    def _save(self, t):
        self.own[t["code"]] = t
        write_yaml(self.dir(t["code"]) / "type.yaml", t)

    def close(self, code, reason):
        self._save(self.own[code] | {"closed": reason})

    def adjustable(self, code):
        """Whether the league sets the time of the type's reference: a solver that uses all the time it gets."""
        return code in self.own or code in REGISTRY and REGISTRY[code].REFERENCE_USES_ALL_TIME

    def title(self, code):
        return REGISTRY[code].NAME if code in REGISTRY else self.own[code]["title"]

    def structure(self, code):
        return REGISTRY[code].STRUCTURE if code in REGISTRY else self.own[code]["structure"]

    def spec(self, code):
        """What the worker needs to know of a type that is not built in."""
        if code in REGISTRY:
            return None
        t = self.own[code]
        return {"rules": (self.dir(code) / "rules.py").read_text(encoding="utf-8"), "seconds": t["seconds"], "objective": t["objective"]}

    def export(self, dest, own=True):
        """The statement of every open type, with its rules, for an agent to read. own=False: only the types the league
        started with, for one who reads the others in the problem library itself."""
        for code in self.open():
            if own or code in REGISTRY:
                for name, text in self.files(code).items():
                    write(dest / name, text)

    def files(self, code):
        """{file name: text} of what an agent reads of a type: its statement, and the rules of one the problem side defined."""
        if code in REGISTRY:
            m = REGISTRY[code]
            return {f"{code}.md": f"# {code} {m.NAME}\n\n{m.STRUCTURE}\n\n{m.INTERFACE}\nWhat the regrets mean: {m.SCALE}\n"}
        t, d = self.own[code], self.dir(code)
        return {f"{code}.md": f"# {code} {t['title']}\n\n{t['structure']}\nObjective: {t['objective']}. "
                f"Standard time limit: {t['seconds']} s.\n\n{(d / 'statement.md').read_text(encoding='utf-8')}",
                f"{code}.rules.py": (d / "rules.py").read_text(encoding="utf-8")}
