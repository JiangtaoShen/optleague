"""Escape attempts. Run on a compute node only (hpc/test_sandbox.sh)."""
import os

import pytest

from seos.worker import host

pytestmark = pytest.mark.skipif(os.environ.get("SEOS_SANDBOX") != "bwrap", reason="needs bwrap")

PROBE = """
import json, os, socket
def generate(seed):
    found = []
    home = {home!r}
    for path in (home + "/.ssh", home + "/seos/runs", home + "/bench", "/ei", "/etc/passwd", "/nbi"):
        if os.path.exists(path): found.append(path)
    try:
        socket.create_connection(("1.1.1.1", 80), 3); found.append("network")
    except OSError: pass
    for path in ("/work/entry.py", "/usr/x", "/env/x"):
        try: open(path, "a").close(); found.append("write " + path)
        except OSError: pass
    if len([p for p in os.listdir("/proc") if p.isdigit()]) > 4: found.append("other processes")
    if any(k.startswith("SLURM") or k == "USER" for k in os.environ): found.append("environment")
    raise SystemError("FOUND" + json.dumps(found))
"""


def test_nothing_outside_is_reachable():
    code = PROBE.format(home=os.path.expanduser("~"))
    with pytest.raises(host.RunError) as e:
        host.generate(code, "RT.TSP", 1)
    assert "FOUND[]" in str(e.value), str(e.value)


def test_memory_is_limited():
    code = "import numpy as np\ndef generate(seed):\n    return np.ones(10**9).sum()"
    with pytest.raises(host.RunError) as e:
        host.generate(code, "RT.TSP", 1)
    assert "MemoryError" in str(e.value) or "allocate" in str(e.value), str(e.value)


def test_numba_works_inside():
    code = ("import numba\n@numba.njit\ndef g(n):\n    s = 0\n    for i in range(n): s += i\n    return s\n"
            "def generate(seed):\n    assert g(10) == 45\n"
            "    return {'coords': [[float(i), float(i * i)] for i in range(10)]}")
    assert len(host.generate(code, "RT.TSP", 1)["coords"]) == 10


def test_children_die_with_the_run():
    code = ("import os, time\ndef generate(seed):\n    if os.fork() == 0:\n        time.sleep(600)\n"
            "    return {'coords': [[float(i), float(i * i)] for i in range(10)]}")
    host.generate(code, "RT.TSP", 1)
    left = os.popen("pgrep -u $USER -f /work/entry.py").read().split()
    assert not left
