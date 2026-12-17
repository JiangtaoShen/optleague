"""Each agent's own space, kb/: notes, code, data and tools, kept in whatever form the agent chooses.

Code does not order it. It only deletes emptied files (agents cannot remove files) and e-mail addresses in text.
"""
import pathlib

from .files import write
from .lint import EMAIL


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
