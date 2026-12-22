"""Each agent's own space, kb/: notes, code, data and tools. The league sets the skeleton of a side's kb/ (see health);
the content is the side's.

Code does not rewrite kb/. It deletes emptied files (agents cannot remove files), scripts left in scratch/, and e-mail
addresses in text. Nothing is lost: history.git has kb/ as it was after every stage.
"""
import collections
import hashlib
import pathlib
import re

from .files import foreign, write
from .lint import EMAIL
from .skills import MOST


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


def line_changes(before, after):
    """(lines added, lines removed) between two snapshots, scratch/ and empty lines left out. A line that only moved, also to
    another file, is neither."""
    was, now = (collections.Counter(line for f, data in files.items() if not f.startswith("scratch/")
                                    for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()) for files in (before, after))
    return (now - was).total(), (was - now).total()


def kilo(n):
    return f"{n / 1000:.1f} KB"


def digests(files):
    """{path: [bytes, digest]} of a snapshot."""
    return {p: [len(v), hashlib.sha1(v).hexdigest()[:12]] for p, v in files.items()}


def changes(before, now, limit=15):
    """What changed in kb/ between two digests, one phrase each."""
    out = [f"new {p} ({kilo(n[0])})" for p, n in now.items() if p not in before] + \
          [f"{p} {kilo(before[p][0])} -> {kilo(n[0])}" for p, n in now.items() if p in before and n != before[p]] + \
          [f"deleted {p}" for p in before if p not in now]
    return out[:limit] + ([f"and {len(out) - limit} more"] if len(out) > limit else [])


# ---------- the skeleton of a side's kb/ and the health report ----------
SKELETON = ("README.md", "lib", "types", "scratch", "skills", "handover.md")
LIMITS = {"README.md": 150, "card.md": 40}     # lines
VERSIONED = re.compile(r"(.+?)(?:[_-]?v\d+|[_-](?:old|new|copy|backup|final|\d))(\.\w+)?$", re.I)


def used(paths, root, t, usage):
    """Notes the round t in usage {path: round} for every file of kb/ in paths (absolute, or relative to kb/)."""
    root = pathlib.Path(root).resolve()
    for x in paths:
        p = pathlib.Path(x)
        try:
            rel = (p if p.is_absolute() else root / p).resolve().relative_to(root)
        except (ValueError, OSError):
            continue
        if rel.parts:
            usage[rel.as_posix()] = t
    return usage


def clean_scratch(root, usage, t, rounds):
    """Deletes the files in scratch/ that nobody used or changed for `rounds` rounds. Returns their paths."""
    root, deleted = pathlib.Path(root), []
    for p in sorted((root / "scratch").rglob("*")) if (root / "scratch").is_dir() else []:
        rel = p.relative_to(root).as_posix()
        if p.is_file() and t - usage.setdefault(rel, t) >= rounds:
            p.unlink()
            usage.pop(rel)
            deleted.append(rel)
    return deleted


def health(root, usage, t, cfg, deleted=(), skill_problems=(), lines=()):
    """What code sees in a side's kb/, as facts in markdown: the side decides what to do about them. usage {path: round
    last used} gains the files it has not seen yet, as used now. lines [[round, added, removed]]: line_changes of each round."""
    root, k = pathlib.Path(root), cfg["kb"]
    files = {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()} if root.is_dir() else {}
    size = sum(p.stat().st_size for p in files.values())
    readme = files.get("README.md")
    index = readme.read_text(encoding="utf-8", errors="replace") if readme else ""
    lib = [f for f in files if f.startswith("lib/") and f.endswith(".py") and not f.split("/")[-1].startswith("test")]
    skills = sorted({f.split("/")[1] for f in files if f.startswith("skills/") and f.count("/") >= 2})
    out = [f"# Health of kb/ after round {t}", "",
           f"- {len(files)} files, {size / 1e6:.2f} MB of {k['max_bytes'] / 1e6:.0f} MB",
           f"- lib/: {len(lib)} modules of about {k['lib_modules']}",
           f"- skills: {len(skills)}; at most {k['skills_soft']} is the aim, {MOST} the limit"]
    if lines:
        out.append(f"- lines without scratch/: {lines[-1][1]} added and {lines[-1][2]} removed in round {lines[-1][0]}; "
                   f"{sum(x[1] for x in lines)} added and {sum(x[2] for x in lines)} removed since the start")

    def section(title, lines):
        if lines:
            out.extend(["", f"## {title}", *[f"- {x}" for x in lines[:40]], *([f"- and {len(lines) - 40} more"] if len(lines) > 40 else [])])

    section("Outside the skeleton (README.md, lib/, types/<type>/, scratch/, skills/, handover.md)",
            [f for f in files if f.split("/")[0] not in SKELETON])
    section("Missing from README.md", [] if not readme else
            [f for f in files if f != "README.md" and not f.startswith(("scratch/", "skills/")) and f not in index and f.split("/")[-1] not in index])
    if not readme:
        section("Missing", ["README.md, the index of kb/"])
    long = []
    for f, p in files.items():
        limit = LIMITS["README.md"] if f == "README.md" \
            else LIMITS["card.md"] if f.startswith("types/") and f.endswith("/card.md") else None
        n = p.read_bytes().count(b"\n") + 1
        if limit and n > limit:
            long.append(f"{f}: {n} lines, at most {limit}")
    section("Too long", long)
    groups, same = {}, {}
    for f, p in files.items():
        m = VERSIONED.match(f)
        groups.setdefault(m.group(1) + (m.group(2) or "") if m else f, []).append(f)
        same.setdefault(p.read_bytes(), []).append(f)
    section("Possibly the same thing twice", [", ".join(g) for g in groups.values() if len(g) > 1] +
            [f"same content: {', '.join(g)}" for g in same.values() if len(g) > 1])
    section(f"Not read, imported, called up or changed for {k['unused_rounds']} rounds or more",
            [f"{f} (last in round {usage[f]})" for f in files                     # a file first seen now counts from now
             if not f.startswith("scratch/") and f not in ("README.md", "handover.md") and t - usage.setdefault(f, t) >= k["unused_rounds"]])
    section("Not in English (the whole league works in English)", [f for f, p in files.items() if foreign(p.read_text(encoding="utf-8", errors="replace"))])
    section("Skills not loaded", list(skill_problems))
    section("Deleted from scratch/ by code this round", list(deleted))
    return "\n".join(out) + "\n"
