"""One side's library: entries, statuses and the generated tree index. Only scripts write here."""
import hashlib
import pathlib
import shutil

import yaml

from . import ids
from .files import now, write, write_yaml

CODE_FILE = {"problem": "generator.py", "algorithm": "algorithm.py"}
PREFIX = {"problem": "PRB", "algorithm": "ALG"}
# checked: passed the automatic checks; returned: sent back by the curator; reviewed: approved by the curator;
# published: approved by the Meta-Agent. Retired entries may still play; rejected ones (illegitimate) may not.
ACTIVE = ("checked", "returned", "reviewed", "published")
RETIRED = ("archived", "superseded")
REJECTED = "rejected"


def code_hash(code):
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
        return (self.dir(entry_id) / CODE_FILE[self.side]).read_text(encoding="utf-8")

    def find_hash(self, h):
        return next((i for i, c in self.cards.items() if c["hash"] == h), None)

    def playable(self, entry_id):
        return entry_id in self.cards and self.cards[entry_id]["status"] != REJECTED

    def add(self, meta, code, readme, rnd, mode, parent, checks):
        n = 1 + max((int(i.split("-")[3]) for i in self.cards), default=0)
        entry_id = ids.make_id(PREFIX[self.side], meta["class"], n)
        card = {"id": entry_id, "name": meta["name"], "class": meta["class"], "status": "checked",
                "summary": meta["summary"]}
        if self.side == "problem":
            card["tier"] = meta["tier"]
        card |= {"mode": mode, "parent": parent, "round": rnd, "created": now(), "hash": code_hash(code),
                 "checks": checks, "evidence": {}}
        d = self.dir(entry_id)
        write(d / CODE_FILE[self.side], code)
        write(d / "README.md", readme)
        self._save(card)
        self.log(f"added {entry_id} ({mode}" + (f" from {parent})" if parent else ")"))
        return entry_id

    def _save(self, card):
        self.cards[card["id"]] = card
        write_yaml(self.dir(card["id"]) / "card.yaml", card)

    def update(self, entry_id, reason, **fields):
        card = self.cards[entry_id] | fields
        if card["status"] not in (*ACTIVE, *RETIRED, REJECTED):
            raise ValueError(card["status"])
        self._save(card)
        self.log(f"{entry_id}: " + ", ".join(f"{k}={v}" for k, v in fields.items()) + f" - {reason}")

    def set_evidence(self, evidence):
        for entry_id, e in evidence.items():
            if entry_id in self.cards and self.cards[entry_id]["evidence"] != e:
                self._save(self.cards[entry_id] | {"evidence": e})

    def log(self, line):
        with open(self.root / "CHANGELOG.md", "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"- {now()} {line}\n")

    def rebuild_index(self):
        top = []
        for fam in sorted(p for p in self.root.iterdir() if p.is_dir()):
            fam_rows = []
            for cls in sorted(p for p in fam.iterdir() if p.is_dir()):
                cards = sorted((c for c in self.cards.values() if c["class"] == f"{fam.name}.{cls.name}"),
                               key=lambda c: c["id"])
                live = [c for c in cards if c["status"] in ACTIVE]
                other = [c for c in cards if c not in live]
                body = [f"# {fam.name}.{cls.name}", "", "| id | status | median gap | runs | summary |", "|---|---|---|---|---|"]
                for c in live + other:
                    e = c["evidence"]
                    body.append(f"| [{c['id']}]({c['id']}/README.md) | {c['status']} | {e.get('median_gap', '-')} "
                                f"| {e.get('runs', 0)} | {c['summary']} |")
                write(cls / "index.md", "\n".join(body) + "\n")
                fam_rows.append(f"- [{cls.name}]({cls.name}/index.md): {len(live)} active, {len(other)} other")
            write(fam / "index.md", f"# {fam.name}\n\n" + "\n".join(fam_rows) + "\n")
            top += [r.replace("](", f"]({fam.name}/") for r in fam_rows]
        write(self.root / "index.md", f"# {self.side.capitalize()} library\n\n" + "\n".join(top) + "\n")

    def export(self, entry_id, dest):
        """What the other side gets to see of an entry."""
        dest = pathlib.Path(dest) / entry_id
        dest.mkdir(parents=True, exist_ok=True)
        for f in ("README.md", CODE_FILE[self.side]):
            shutil.copy(self.dir(entry_id) / f, dest / f)
        # the curator's remarks are between it and its own side
        write_yaml(dest / "card.yaml", {k: v for k, v in self.cards[entry_id].items() if k != "returned"})

