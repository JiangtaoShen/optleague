"""One side's library: entries, statuses and the generated tree index. Only scripts write here."""
import hashlib
import pathlib
import shutil

import yaml

from . import ids
from .files import now, write, write_yaml
from .modules import pack

SOLVER = "solver.py"            # the problem side's own solution, in types it defined; never shown to the other side
CODE_FILE = {"problem": "generator.py", "algorithm": "algorithm.py"}
PREFIX = {"problem": "PRB", "algorithm": "ALG"}
SIDES = ("problem", "algorithm")
OTHER = {"problem": "algorithm", "algorithm": "problem"}
# active: passed the automatic checks. published: proven, approved by the Meta-Agent. retired: taken out by its own side,
# may still play. rejected: illegitimate in the eyes of the Meta-Agent, may not play.
STATUSES = ("active", "published", "retired", "rejected")
IN_USE = STATUSES[:2]
INDEX_ROWS = 60                 # an index longer than this is more than an agent can read every round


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
        if self.side == "problem":
            card["tier"] = meta["tier"]
        card |= {"mode": mode, "parent": parent, "round": rnd, "created": now(),
                 "hash": code_hash(pack(code, modules["code"]), pack(solver, modules["solver"]) if solver else None),
                 "checks": checks, "evidence": {}}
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

    def set_evidence(self, evidence):
        for entry_id, card in list(self.cards.items()):
            if card["evidence"] != evidence.get(entry_id, {}):
                self._save(card | {"evidence": evidence.get(entry_id, {})})

    def log(self, line):
        with open(self.root / "CHANGELOG.md", "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"- {now()} {line}\n")

    def rebuild_index(self):
        top = []
        for fam in sorted(p for p in self.root.iterdir() if p.is_dir()):
            fam_rows = []
            for cls in sorted(p for p in fam.iterdir() if p.is_dir()):
                cards = sorted((c for c in self.cards.values() if c["class"] == f"{fam.name}.{cls.name}"),
                               key=lambda c: c["id"])
                live = [c for c in cards if c["status"] in IN_USE]
                other = [c for c in cards if c not in live]
                shown, rest = live + other, ""
                if len(shown) > INDEX_ROWS:
                    played = [c for c in live if c["evidence"]]
                    strongest = sorted(played, key=lambda c: c["evidence"]["median_gap"], reverse=self.side == "problem")[:INDEX_ROWS // 2]
                    newest = [c for c in live if c not in strongest][-(INDEX_ROWS - len(strongest)):]
                    shown = [c for c in cards if c in strongest or c in newest]
                    rest = (f"The {len(strongest)} strongest and the {len(newest)} newest active entries. "
                            f"All {len(cards)}: [all.md](all.md)\n\n")
                write(cls / "all.md", f"# {fam.name}.{cls.name}: all entries\n\n" + self._table(live + other))
                write(cls / "index.md", f"# {fam.name}.{cls.name}\n\n" + rest + self._table(shown))
                fam_rows.append(f"- [{cls.name}]({cls.name}/index.md): {len(live)} active, {len(other)} other")
            write(fam / "index.md", f"# {fam.name}\n\n" + "\n".join(fam_rows) + "\n")
            top += [r.replace("](", f"]({fam.name}/") for r in fam_rows]
        write(self.root / "index.md", f"# {self.side.capitalize()} library\n\n" + "\n".join(top) + "\n")

    @staticmethod
    def _table(cards):
        rows = ["| id | status | median gap | runs | summary |", "|---|---|---|---|---|"]
        rows += [f"| [{c['id']}]({c['id']}/README.md) | {c['status']} | {c['evidence'].get('median_gap', '-')} "
                 f"| {c['evidence'].get('runs', 0)} | {c['summary']} |" for c in cards]
        return "\n".join(rows) + "\n"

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
