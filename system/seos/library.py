"""One side's library: entries, statuses and the generated tree index. Only scripts write here."""
import difflib
import hashlib
import pathlib
import shutil

import yaml

from . import ids
from .files import now, write, write_yaml
from .modules import pack

SOLVER = "solver.py"            # the problem's own solver, from which gaps are measured; never shown to the other side
CODE_FILE = {"problem": "generator.py", "algorithm": "algorithm.py"}
PREFIX = {"problem": "PRB", "algorithm": "ALG"}
SIDES = ("problem", "algorithm")
OTHER = {"problem": "algorithm", "algorithm": "problem"}
STATUSES = ("active", "rejected")   # rejected: illegitimate in the eyes of the Meta-Agent, or of a closed type; may not play
CONTEXT = 10                    # unchanged lines a diff shows around each change


def code_hash(code, solver=None):
    code = f"{code}\n{solver}" if solver else code
    return hashlib.sha256("\n".join(l.rstrip() for l in code.strip().splitlines()).encode()).hexdigest()


class Library:
    def __init__(self, root, side):
        self.root, self.side = pathlib.Path(root), side
        self.root.mkdir(parents=True, exist_ok=True)
        self.cards = {}
        for p in self.root.glob("*/*/*/card.yaml"):
            c = yaml.safe_load(p.read_text(encoding="utf-8"))
            self.cards[c["id"]] = c

    def dir(self, entry_id):
        family, code = ids.class_of(entry_id).split(".")
        return self.root / family / code / entry_id

    def code(self, entry_id):
        """The entry's code with the modules of kb/ it was accepted with: what the worker runs."""
        return pack((self.dir(entry_id) / CODE_FILE[self.side]).read_text(encoding="utf-8"), self.modules(entry_id, "code"))

    def solver(self, entry_id):
        raw, modules = self.solver_source(entry_id)
        return pack(raw, modules) if raw else None

    def solver_source(self, entry_id):
        """(solver.py, its modules) or (None, {})."""
        p = self.dir(entry_id) / SOLVER
        return (p.read_text(encoding="utf-8"), self.modules(entry_id, "solver")) if p.exists() else (None, {})

    def modules(self, entry_id, part):
        """{path: text} of the modules of kb/ that the code ("code") or the solver ("solver") of an entry imports."""
        d = self.dir(entry_id) / "modules"
        return {p: (d / p).read_text(encoding="utf-8") for p in self.cards[entry_id].get("modules", {}).get(part, [])}

    def changes(self, entry_id):
        """Every change of an entry's code, modules and solver included, against its parent, as one diff."""
        new, old = ({p.relative_to(d).as_posix(): p.read_text(encoding="utf-8").splitlines() for p in d.rglob("*.py")}
                    for d in (self.dir(entry_id), self.dir(self.cards[entry_id]["parent"])))
        return "\n".join(line for p in sorted({*new, *old})
                         for line in difflib.unified_diff(old.get(p, []), new.get(p, []), f"parent/{p}", f"entry/{p}", n=CONTEXT, lineterm="")) + "\n"

    def find_hash(self, h):
        return next((i for i, c in self.cards.items() if c["hash"] == h), None)

    def playable(self, entry_id):
        return entry_id in self.cards and self.cards[entry_id]["status"] != "rejected"

    def add(self, meta, code, readme, rnd, mode, parent, checks, solver=None, modules=None):
        """modules: {"code": {path: text}, "solver": {path: text}}, the modules of kb/ they import, frozen here."""
        modules = {part: dict((modules or {}).get(part) or {}) for part in ("code", "solver")}
        n = 1 + max((int(i.split("-")[3]) for i in self.cards), default=0)
        entry_id = ids.make_id(PREFIX[self.side], meta["class"], n)
        card = {"id": entry_id, "name": meta["name"], "class": meta["class"], "status": "active",
                "summary": meta["summary"]}
        card |= {"mode": mode, "parent": parent, "round": rnd, "created": now(),
                 "hash": code_hash(pack(code, modules["code"]), pack(solver, modules["solver"]) if solver else None),
                 "checks": checks}
        if any(modules.values()):
            card["modules"] = {part: sorted(m) for part, m in modules.items()}
        d = self.dir(entry_id)
        write(d / CODE_FILE[self.side], code)
        if solver:
            write(d / SOLVER, solver)
        for path, text in {**modules["solver"], **modules["code"]}.items():
            write(d / "modules" / path, text)
        write(d / "README.md", readme)
        self._save(card)
        self.log(f"added {entry_id} ({mode}" + (f" from {parent})" if parent else ")"))
        return entry_id

    def _save(self, card):
        self.cards[card["id"]] = card
        write_yaml(self.dir(card["id"]) / "card.yaml", card)

    def update(self, entry_id, reason, **fields):
        card = self.cards[entry_id] | fields
        if card["status"] not in STATUSES:
            raise ValueError(card["status"])
        self._save(card)
        self.log(f"{entry_id}: " + ", ".join(f"{k}={v}" for k, v in fields.items()) + f" - {reason}")

    def log(self, line):
        with open(self.root / "CHANGELOG.md", "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"- {now()} {line}\n")

    def rebuild_index(self):
        """index.md: the types; <FAMILY>/<CODE>/index.md: the entries of one."""
        top, by = [], {}
        for c in sorted(self.cards.values(), key=lambda c: c["id"]):
            by.setdefault(c["class"], []).append(c)
        for cls, cards in sorted(by.items()):
            where = f"{cls.replace('.', '/')}/index.md"
            write(self.root / where, "\n".join([f"# {cls}", "", "| id | round | status | summary |", "|---|---|---|---|", *(
                f"| [{c['id']}]({c['id']}/README.md) | {c['round']} | {c['status']} | {c['summary']} |" for c in cards)]) + "\n")
            top.append(f"- [{cls}]({where}): {sum(c['status'] == 'active' for c in cards)} active, {sum(c['status'] != 'active' for c in cards)} rejected")
        write(self.root / "index.md", f"# {self.side.capitalize()} library\n\n" + "\n".join(top) + "\n")

    def export(self, entry_id, dest):
        """What the other side gets to see of an entry."""
        dest = pathlib.Path(dest) / entry_id
        dest.mkdir(parents=True, exist_ok=True)
        for f in ("README.md", CODE_FILE[self.side]):
            shutil.copy(self.dir(entry_id) / f, dest / f)
        for path, text in self.modules(entry_id, "code").items():          # not those only solver.py uses
            write(dest / "modules" / path, text)
        card = {k: v for k, v in self.cards[entry_id].items() if k != "checks"}     # the checks hold the solver's results
        if "modules" in card:
            card["modules"] = {"code": card["modules"].get("code", [])}
        write_yaml(dest / "card.yaml", card)
