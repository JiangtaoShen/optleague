"""Each agent's own space, kb/: notes, code, data and tools, kept in whatever form the agent chooses, and each side's
archive: per type, what it recorded after every round, which nobody can change.

Code does not order kb/. It deletes emptied files (agents cannot remove files) and e-mail addresses in text, and keeps in
attic/ what an agent emptied or cut to less than half, so that nothing is lost by a careless rewrite.
"""
import pathlib
import re

from .files import write
from .lint import EMAIL

ARCHIVE_CHARS = 6000            # one round's record of one type
TYPE_FILE = re.compile(r"[A-Z]{2}\.[A-Z0-9]{2,8}\.md")


def tidy(root):
    """Returns (number of files, bytes)."""
    root, files, size = pathlib.Path(root), 0, 0
    root.mkdir(parents=True, exist_ok=True)
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        data = p.read_bytes()
        if not data.strip():
            p.unlink()
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None and EMAIL.search(text):
            write(p, EMAIL.sub("[address removed]", text))
            data = p.read_bytes()
        files, size = files + 1, size + len(data)
    return files, size


def snapshot(root):
    """{path: content} of every file under root."""
    root = pathlib.Path(root)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()} if root.is_dir() else {}


def sizes(root):
    return {k: len(v) for k, v in snapshot(root).items()}


def keep_lost(root, before, attic):
    """After a call: what was emptied or cut to less than half goes to attic/ as it was. Returns the paths."""
    root, kept = pathlib.Path(root), []
    for rel, data in before.items():
        p = root / rel
        if len(data.strip()) and (not p.is_file() or 2 * p.stat().st_size < len(data)):
            kept.append(_keep(pathlib.Path(attic), rel, data))
    return kept


def _keep(attic, rel, data):
    """Writes data to attic/rel, or beside it as rel.2, rel.3, ... if an earlier rescue or a folder is in the way."""
    for n in range(1, 1000):
        name = rel if n == 1 else f"{rel}.{n}"
        target = attic / name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(data)
                return name
        except OSError:                                          # a file where a folder must go: try the flat name
            target = attic / f"{rel.replace('/', '__')}.{n}"
            if not target.exists():
                target.write_bytes(data)
                return target.name
    raise OSError(f"no place in attic/ for {rel}")


def kilo(n):
    return f"{n / 1000:.1f} KB"


def changes(before, now, limit=15):
    """What changed in kb/ between two {path: bytes}, one phrase each."""
    out = [f"new {p} ({kilo(n)})" for p, n in now.items() if p not in before] + \
          [f"{p} {kilo(before[p])} -> {kilo(n)}" for p, n in now.items() if p in before and n != before[p]] + \
          [f"emptied {p} (kept in attic/)" for p in before if p not in now]
    return out[:limit] + ([f"and {len(out) - limit} more"] if len(out) > limit else [])


def file_archive(out, archive, t, facts, known):
    """Appends outbox/archive/<type>.md to archive/<type>.md under the round and the facts code adds {type: text}.
    Returns (types filed, problems)."""
    filed, problems = [], []
    for p in sorted(pathlib.Path(out).glob("*")):
        cls = p.name[:-3]
        if not p.is_file() or not TYPE_FILE.fullmatch(p.name) or cls not in known:
            problems.append(f"archive/{p.name[:60]}: not <type code>.md of a known type")
            continue
        text = p.read_text(encoding="utf-8", errors="replace").strip()[:ARCHIVE_CHARS]
        if not text:
            continue
        target = pathlib.Path(archive) / p.name
        old = target.read_text(encoding="utf-8") if target.is_file() else f"# {cls}\n"
        write(target, f"{old}\n## Round {t}\n{facts.get(cls, 'None of your entries played this type in this round.')}\n\n"
                      f"{EMAIL.sub('[address removed]', text)}\n")
        filed.append(cls)
    return filed, problems
