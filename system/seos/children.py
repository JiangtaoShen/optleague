"""Long-lived children (agents, local jobs) die with the run, however it ends.

A small watcher process leads a process group of its own and holds one end of a pipe; the run holds the other.
Children are started in that group. When the run ends in any way, even by SIGKILL, the pipe closes and the watcher kills
the whole group, itself included. The run itself stays in the group it was started in, so Ctrl-C and the
terminal reach it as before.
"""
import os
import subprocess
import sys

_group = None                    # the watcher's process group, once end_with_me() has run
_keep = None                     # the run's end of the pipe and the watcher, open until the run ends

WATCHER = """
import os, signal, sys
for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
    signal.signal(s, signal.SIG_IGN)
sys.stdin.buffer.read()
os.killpg(0, signal.SIGKILL)
"""


def end_with_me():
    global _group, _keep
    if _group is not None:
        return
    r, w = os.pipe()                                             # both ends close on exec; only the run keeps w
    watcher = subprocess.Popen([sys.executable, "-I", "-c", WATCHER], stdin=r, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, process_group=0)
    os.close(r)
    _group = watcher.pid
    _keep = (w, watcher)


def group():
    """Keyword arguments for subprocess that put a long-lived child where it dies with the run."""
    return {"process_group": _group} if _group is not None else {}
