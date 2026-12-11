"""Create or continue a run.

  python run.py NAME [--rounds N]              play N more rounds (default 1; 0 = until runs/NAME/STOP exists)
  python run.py NAME --from OTHER VERSION      create NAME from a version of another run: hour-024, round-00012, ...
  python run.py NAME --costs                   show what each agent has cost so far, also while the run is active
  python run.py NAME --accept-new-code         continue although the code or the prompts changed since the run began

A run can be interrupted at any time and continued with the same command.
"""
import argparse
import ctypes
import logging
import math
import os
import pathlib
import sys
import time

from seos import views
from seos.agents import AgentsUnavailable, ClaudeAgents
from seos.loop import FORMAT, NoScores, System
from seos.store import Store, fingerprint
from seos.transport import ClusterUnavailable, Local, Slurm

ROOT = pathlib.Path(__file__).resolve().parent
WAIT_S = (60, 600)               # after the first and after every further failure in a row
log = logging.getLogger("seos")


class NotRestored(Exception):
    """The files could not be taken back to the last commit."""


def hold(path):
    """A lock the operating system releases when this process ends, however it ends."""
    fh = open(path, "a+")
    for _ in range(10):                                          # a process that was just killed needs a moment to go
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            time.sleep(0.5)
    sys.exit(f"{path.parent.name} is already running")


def end_children_with_me():
    """If this process is killed, its agents must die too, or they would write into the restored directories."""
    if os.name != "nt":
        return
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = k.CreateJobObjectW(None, None)
    info = (ctypes.c_byte * 144)()                               # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit
    ctypes.c_uint32.from_buffer(info, 16).value = 0x2000         # KILL_ON_JOB_CLOSE
    if not (k.SetInformationJobObject(job, 9, info, 144) and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        raise ctypes.WinError(ctypes.get_last_error())


def open_system(store, a):
    if store.exists():
        if a.source:
            sys.exit(f"{a.name} exists already")
        store.restore()
    elif a.source:
        store.fork(Store(ROOT / "runs" / a.source[0]), a.source[1])
    else:
        store.create(a.config, ROOT / "config" / "sealed.yaml")
    if (store.load_state() or {"format": FORMAT}).get("format") != FORMAT:
        sys.exit(f"{a.name} was made by an older version of this system and cannot go on; its records stay readable.")
    if fingerprint(store.setup) != fingerprint(ROOT):
        if not a.accept_new_code:
            sys.exit("The code or the prompts differ from those this run was started with (--accept-new-code to go on).")
        log.warning("new code or prompts accepted")
        store.freeze_code()
        store.commit("new code or prompts")
    cfg, _ = store.settings()
    transport = Slurm(a.name, cfg["hpc"]) if cfg["backend"] == "slurm" else Local()
    system = System(store, ClaudeAgents(cfg["agents"], store.setup / "prompts"), transport)
    if system.state is None:
        system.seed(ROOT / "seeds")
    return system


def play(system, rounds, stop, max_usd=math.inf, hours=math.inf):
    """Stage by stage until enough rounds are complete. Outages are waited out; nothing is lost or scored meanwhile."""
    store, transport = system.store, system.transport
    goal, outages, crashes = system.state["round"] + rounds, 0, 0
    prepared, undo, ask_service = False, False, False            # what must be done before the next stage
    while (rounds == 0 or system.state["round"] < goal) and not stop.exists():
        spent, ran = store.spent()["usd"], system.state["elapsed_s"] / 3600
        if spent >= max_usd or ran >= hours:
            log.warning("stopped: the run has cost $%.2f and has run for %.2f hours", spent, ran)
            break
        try:
            if undo:
                try:
                    store.restore()
                    system.load()
                except (OSError, RuntimeError) as e:             # e.g. another program holds a file open
                    raise NotRestored(e)
                undo = False
            if ask_service:
                system.check_service()                           # costs next to nothing, a repeated stage would not
                ask_service = False
            if not prepared:
                transport.prepare()
                prepared = True
            transport.ready()                                    # before any agent is paid
            undo = True
            system.step()
            undo = False
            outages = crashes = 0
            continue
        except (AgentsUnavailable, ClusterUnavailable, NotRestored) as e:
            outages, ask_service = outages + 1, ask_service or isinstance(e, AgentsUnavailable)
            wait = WAIT_S[min(outages, 2) - 1]
            log.error("%s: %s; next try in %d s", type(e).__name__, e, wait)
        except NoScores:
            raise
        except Exception:
            crashes += 1
            if crashes == 3:
                raise
            wait = WAIT_S[crashes - 1]
            log.exception("stage failed; going back to the last commit")
        until = time.time() + wait
        while time.time() < until and not stop.exists():
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--config", default=ROOT / "config" / "default.yaml", help="settings for a new run")
    ap.add_argument("--from", dest="source", nargs=2, metavar=("RUN", "VERSION"))
    ap.add_argument("--accept-new-code", action="store_true")
    ap.add_argument("--hours", type=float, default=math.inf, help="stop once the whole run has run this long, without pauses")
    ap.add_argument("--max-usd", type=float, default=math.inf, help="stop once the whole run has cost this much")
    ap.add_argument("--costs", action="store_true")
    a = ap.parse_args()
    store = Store(ROOT / "runs" / a.name)
    if a.costs:
        state = store.load_state() or sys.exit(f"there is no run {a.name}")
        print(f"{a.name}: round {state['round']}, {state['elapsed_s'] / 3600:.1f} running hours")
        print(views.costs(store.costs(), state["elapsed_s"] / 3600))
        return
    store.path.mkdir(parents=True, exist_ok=True)
    lock = hold(store.path / "lock")
    end_children_with_me()
    stop = store.path / "STOP"
    stop.unlink(missing_ok=True)                                 # it ended the last session, not this one
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
        logging.StreamHandler(sys.stdout), logging.FileHandler(store.path / "run.log", encoding="utf-8")])
    system = open_system(store, a)
    log.info("%s at round %d, stage %s", a.name, system.state["round"], system.state["stage"])
    play(system, a.rounds, stop, a.max_usd, a.hours)
    lock.close()


if __name__ == "__main__":
    main()
