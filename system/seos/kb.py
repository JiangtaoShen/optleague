"""Knowledge bases: the agents write the notes, code generates the indexes."""
import pathlib

from .files import write
from .lint import EMAIL

TOPICS = {"principles": "General lessons that held across many rounds",
          "structures": "What works for one kind of structure, in whatever problem it occurs, and where that was seen to hold or fail",
          "techniques": "Reusable techniques, with code if short, and when they pay off",
          "failures": "What went wrong, and why",
          "opponent": "How the opponents behave"}


def rebuild_index(root):
    """Returns the number of notes. An emptied note is a deleted one, because agents cannot remove files."""
    root, total = pathlib.Path(root), 0
    top = ["# Knowledge base", ""]
    for topic, what in TOPICS.items():
        d = root / topic
        d.mkdir(parents=True, exist_ok=True)
        notes = sorted(p for p in d.glob("*.md") if p.name != "index.md")
        rows = []
        for p in list(notes):
            text = p.read_text(encoding="utf-8", errors="replace")
            if not text.strip():
                p.unlink()
                notes.remove(p)
                continue
            if EMAIL.search(text):
                text = EMAIL.sub("[address removed]", text)
                write(p, text)
            lines = text.strip().splitlines()
            first = next((l.lstrip("# ").strip() for l in lines if l.strip() and l.strip() != "---"), "(empty)")
            rows.append(f"- [{p.stem}]({p.name}): {first[:80]}")
        write(d / "index.md", f"# {topic}\n\n{what}\n\n" + "\n".join(rows) + "\n")
        top.append(f"- [{topic}]({topic}/index.md): {what} ({len(notes)})")
        total += len(notes)
    write(root / "index.md", "\n".join(top) + "\n")
    return total
