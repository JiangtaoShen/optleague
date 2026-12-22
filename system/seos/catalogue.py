"""The kinds of problems there are. All have one format; the league starts with those in seeds/types/, and the problem side
defines the others.

A type never changes once it is in: with other rules it would be another type. Its files lie in the problem library under
<FAMILY>/<CODE>/type/: type.yaml, statement.md (for the solver) and rules.py (which instances and solutions are valid, and
what a solution costs).
"""
import re

import yaml

from .files import write, write_yaml

CODE = re.compile(r"[A-Z]{2}\.[A-Z][A-Z0-9]{1,7}")
SECONDS = (5, 20)               # time limit of a run a type may ask for
OBJECTIVES = ("minimize", "maximize")


class Catalogue:
    def __init__(self, library_root):
        self.root, self.own = library_root, {}
        for p in sorted(library_root.glob("*/*/type/type.yaml")):
            t = yaml.safe_load(p.read_text(encoding="utf-8"))
            self.own[t["code"]] = t

    def __contains__(self, code):
        return code in self.own

    def open(self):
        return [c for c, t in self.own.items() if not t["closed"]]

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

    def title(self, code):
        return self.own[code]["title"]

    def structure(self, code):
        return self.own[code]["structure"]

    def sign(self, code):
        """-1 where a type is maximised: objectives are minimised inside the league and shown as the statement defines them."""
        return -1 if self.own[code]["objective"] == "maximize" else 1

    def spec(self, code):
        """What the worker needs to know of a type."""
        t = self.own[code]
        return {"rules": (self.dir(code) / "rules.py").read_text(encoding="utf-8"), "seconds": t["seconds"], "objective": t["objective"]}

    def export(self, dest):
        """The statement and the rules of every open type, for an agent to read."""
        for code in self.open():
            for name, text in self.files(code).items():
                write(dest / name, text)

    def files(self, code):
        """{file name: text} of what an agent reads of a type: its statement and its rules."""
        t, d = self.own[code], self.dir(code)
        return {f"{code}.md": f"# {code} {t['title']}\n\n{t['structure']}\nObjective: {t['objective']}. "
                f"Time limit of a run: {t['seconds']} s.\n\n{(d / 'statement.md').read_text(encoding='utf-8')}",
                f"{code}.rules.py": (d / "rules.py").read_text(encoding="utf-8")}
