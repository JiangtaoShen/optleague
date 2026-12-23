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
        host.generate(code, 1)
    assert "FOUND[]" in str(e.value), str(e.value)


def test_rules_of_an_agent_are_confined_too():
    code = PROBE.format(home=os.path.expanduser("~")).replace("def generate(seed)", "def check_instance(instance)")
    with pytest.raises(host.RunError) as e:
        host.generate("def generate(seed):\n    return {'a': 1}", 1, host.Type({"rules": code, "seconds": 5, "objective": "minimize"}))
    assert "FOUND[]" in str(e.value)


def test_memory_is_limited():
    code = "import numpy as np\ndef generate(seed):\n    return np.ones(10**9).sum()"
    with pytest.raises(host.RunError) as e:
        host.generate(code, 1)
    assert "MemoryError" in str(e.value) or "allocate" in str(e.value), str(e.value)


def test_numba_works_inside():
    code = ("import numba\n@numba.njit\ndef g(n):\n    s = 0\n    for i in range(n): s += i\n    return s\n"
            "def generate(seed):\n    assert g(10) == 45\n"
            "    return {'coords': [[float(i), float(i * i)] for i in range(10)]}")
    assert len(host.generate(code, 1)["coords"]) == 10


def test_one_process_on_one_core():
    """Threads work; a second process or a change of core is refused."""
    code = ("import os, subprocess, threading\ndef generate(seed):\n    found = []\n"
            "    threading.Thread(target=found.append, args=('thread',)).start()\n"
            "    for name, act in (('fork', os.fork), ('cores', lambda: os.sched_setaffinity(0, range(os.cpu_count()))),\n"
            "                      ('spawn', lambda: subprocess.run(['/usr/bin/true']))):\n"
            "        try: act(); found.append(name)\n        except OSError as e: found.append(e.errno)\n"
            "    raise SystemError('FOUND' + str(found))")
    with pytest.raises(host.RunError) as e:
        host.generate(code, 1)
    assert "FOUND['thread', 1, 1, 1]" in str(e.value), str(e.value)


def test_nothing_survives_a_run():
    host.generate("def generate(seed):\n    return {'coords': [[float(i), float(i * i)] for i in range(10)]}", 1)
    left, here = [], open("/proc/self/cgroup").read()
    for pid in os.popen("pgrep -u $USER -f /work/entry.py").read().split():
        try:
            left += [pid] if open(f"/proc/{pid}/cgroup").read() == here else []      # another job on this node may be playing
        except OSError:
            pass                                                         # gone meanwhile
    assert not left


LIST = ("import os\n%s\n"
        "    files = [os.path.join(d, f) for d, _, names in os.walk('/env/lib') for f in names]\n"
        "    assert len(files) > 1000\n"
        "    raise SystemError('FOUND' + str(sorted({x for f in files for x in ('/elkai', '/pyvrp') if x in f.split('site-packages')[-1].lower()\n"
        "                                            and os.path.isfile(f) and os.path.getsize(f)})))")


def test_outside_solvers_are_there_for_a_solver_only():
    typ = host.Type({"rules": "def check_instance(i): pass\ndef evaluate(i, s): return 1.0", "seconds": 5, "objective": "minimize"})
    with pytest.raises(host.RunError) as e:
        host.generate(LIST % "def generate(seed):", 1)
    assert "FOUND[]" in str(e.value), str(e.value)
    for solver, found in ((False, "FOUND[]"), (True, "FOUND['/elkai', '/pyvrp']")):
        with pytest.raises(host.RunError) as e:
            host.play(LIST % "def solve(i, b, s, report):", typ, {"n": 1}, 20, 1, solver=solver)
        assert found in str(e.value), str(e.value)


def test_the_first_types_solve_inside():
    import pathlib
    for d in (pathlib.Path(__file__).parents[1] / "seeds/types").iterdir():
        f = {p.name: p.read_text() for p in d.iterdir()}
        typ = host.Type({"rules": f["rules.py"], "seconds": 5, "objective": "minimize"})
        inst = host.generate(f["generator.py"], 1, typ)
        assert host.play(f["solver.py"], typ, inst, 5, 1, solver=True)["objective"] < host.play(f["simple.py"], typ, inst, 5, 1)["objective"]


def test_self_test_passes_here():
    from seos.worker import main
    main.self_test()


def test_own_modules_are_importable_but_not_writable():
    """An entry's modules from kb/ lie beside it in the sandbox, read-only like the entry itself."""
    from seos.modules import pack
    tool = "import os\ndef probe():\n    try:\n        open(__file__, 'a').close()\n        return 'writable'\n    except OSError:\n        return 'read-only'\n"
    code = pack("from tools import probe\ndef generate(seed):\n    raise SystemError('STATE' + probe.probe())\n", {"tools/probe.py": tool})
    with pytest.raises(host.RunError) as e:
        host.generate(code, 1)
    assert "STATEread-only" in str(e.value), str(e.value)


def test_a_bench_is_confined_like_an_entry():
    script = "def main():\n    print('hello')\n    try:\n        open('/work/x.txt', 'w').close()\n        return 'writable'\n    except OSError:\n        return 'read-only'\n"
    r = host.bench(script, 20)
    assert r["value"] == "read-only" and "hello" in r["printed"], r
