"""Entry point on the compute node: python -m seos.worker.main <bundle.json> <result.json> [deadline_s [places of the runs or entries to do, e.g. 0,2,5]]

Bundle "play":  {"mode": "play", "deadline_s", "problems": {id: {code, type}}, "algorithms": {id: {code, solver?}},
                 "instances": {id of a problem: {key: seed}},
                 "runs": [{"problem", "algorithm", "key", "seconds"?, "seed"?}]}
                Every run anywhere: matches with the solvers of new problems, trials, evaluations. The instance is generate(its seed); a run
                has the type's own time unless it names its seconds, and a seed made from the instance's unless it names one.
                Runs start in the order given. An algorithm with "solver" is a problem's solver.py, which may use the outside
                solvers. An algorithm that says beforehand that it does not handle an instance gets the status "na".
Bundle "check": {"mode": "check", "deadline_s", "entries": [{"key", "side", "type", "code", ...}]}: the contract test. A problem
                has "solver", the "seeds" of all its instances and, if it defines its type, "simple"; an algorithm has "sample",
                the code of a generator of its type
Bundle "bench": {"mode": "bench", "deadline_s", "code", "seconds"}: a script an agent runs for itself
A type is {rules, seconds, objective}.
"""
import contextlib
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time

from seos.worker import host

END = None          # absolute time after which no new task starts
LEAST_MARGIN = 0.01 # by which the solver of a new type must beat its simple method
TESTED = 2          # instances on which the contract test also runs code; the others are only made and checked


class NotRun(Exception):
    pass


def _init(cores, end):
    global END
    END = end
    if cores and hasattr(os, "sched_setaffinity"):
        with cores.get_lock():
            os.sched_setaffinity(0, {int(cores[1 + int(cores[0]) % (len(cores) - 1)])})
            cores[0] += 1                        # also counts replacements of workers that died


def _guard(fn, *args):
    t0 = time.time()
    return _run(fn, *args) | {"wall_s": time.time() - t0}


def _run(fn, *args):
    if time.time() > END:
        return {"status": "not_run", "error": "round deadline"}
    try:
        return {"status": "ok", **fn(*args)}
    except NotRun as e:
        return {"status": "not_run", "error": str(e)}
    except (host.RunError, ValueError, TypeError, OverflowError) as e:
        return {"status": "failed", "error": f"{type(e).__name__}: {e}"[-1500:]}
    except Exception as e:                       # fault in trusted code: never blame the entry
        return {"status": "system_error", "error": f"{type(e).__name__}: {e}"[-1500:]}


def _result(job):
    """A worker that was killed, e.g. for lack of memory, never answers: do not let it take the whole job along."""
    try:
        return job.get(max(1.0, END + 100 - time.time()))
    except mp.TimeoutError:
        return {"status": "system_error", "error": "the worker process was lost", "wall_s": 0.0}


def self_test():
    """If the sandbox does not work on this node, the job must fail, not the entries in it."""
    host.generate("def generate(seed):\n    return {'n': seed}", 1)


def algorithm_seed(seed, alg):
    """Unrelated to the instance's seed, with which an algorithm could rebuild the instance from the generator's code."""
    return int.from_bytes(hashlib.sha256(f"{seed} {alg}".encode()).digest()[:4]) % 2**31


def digest(inst):
    return hashlib.sha256(json.dumps(inst, sort_keys=True).encode()).hexdigest()


# ---------- the contract test ----------
def check_entry(e):
    typ = host.Type(e["type"], strict=e["side"] == "problem")               # an algorithm is not tested on the rules
    if e["side"] == "algorithm":
        return {"info": {"sample_objectives": [
            typ.sign * host.play(e["code"], typ, host.generate(e["sample"], s, typ), min(typ.seconds, 5.0), algorithm_seed(s, "check"))["objective"]
            for s in e["seeds"][:TESTED]]}}
    instances = [host.generate(e["code"], s, typ) for s in e["seeds"]]      # all it will ever have
    for s, inst in list(zip(e["seeds"], instances))[:TESTED]:
        if digest(inst) != digest(host.generate(e["code"], s, typ)):
            raise host.RunError("generate(seed) is not reproducible")
    if len({digest(i) for i in instances}) < len(instances):
        raise host.RunError("different seeds give identical instances")
    return {"info": {"size": len(json.dumps(instances[0]))} | check_solver(e, typ, instances[:TESTED])}


def part(name, *args, **options):
    """A run of one file of a type; its errors say which file it was."""
    try:
        return host.play(*args, **options)["objective"]
    except host.RunError as e:
        raise host.RunError(f"{name}: {e}")


def check_solver(e, typ, instances):
    """The problem side must solve its own problem. When it defines the type, its solver must also beat its simple method:
    where that is as good, nothing shows that there is something to find."""
    solver = [part("solver.py", e["solver"], typ, inst, 2.0 * typ.seconds, 0, solver=True) for inst in instances]
    if min(map(abs, solver)) < 1e-9:
        raise host.RunError("the objective of your solver is 0, so no gap can be measured from it")
    info = {"solver_objectives": [typ.sign * v for v in solver]}
    if "simple" not in e:
        return info
    with typ.referee(instances[0], 60) as evaluate:
        for nonsense in host.NONSENSE:
            with contextlib.suppress(ValueError):
                if evaluate(nonsense) < solver[0]:
                    raise host.RunError(f"evaluate() accepts {json.dumps(nonsense)} as a solution better than your solver's")
    simple = [part("simple.py", e["simple"], typ, inst, typ.seconds, 0) for inst in instances]
    info["simple_gaps"] = [round((a - b) / abs(b), 4) for a, b in zip(simple, solver)]
    if sum(info["simple_gaps"]) / len(instances) < LEAST_MARGIN:
        raise host.RunError(f"simple.py comes within {info['simple_gaps']} of solver.py (gap per instance); on average it must be at "
                            f"least {LEAST_MARGIN} behind, otherwise nothing shows that the problem is hard")
    return info


# ---------- runs ----------
def make_instance(prob, seed):
    typ = host.Type(prob["type"])
    inst = host.generate(prob["code"], seed, typ)
    return {"instance": inst}


def run_one(prob, alg, inst, seconds, seed):
    typ = host.Type(prob["type"])
    seconds = float(seconds or typ.seconds)
    if time.time() + seconds > END + 60:                   # would be cut off half-way: do not start
        raise NotRun("not enough time left in this job")
    try:
        return host.play(alg["code"], typ, inst, seconds, seed, solver=bool(alg.get("solver")))
    except host.NotApplicable as e:
        return {"status": "na", "note": str(e)}


def play(pool, b):
    """One row per run, in the order given. An instance is made once, however many runs it gets."""
    probs, algs, seeds, runs = b["problems"], b["algorithms"], b["instances"], b["runs"]
    made = {k: pool.apply_async(_guard, (make_instance, probs[k[0]], seeds[k[0]][k[1]])) for k in dict.fromkeys((r["problem"], r["key"]) for r in runs)}
    made = {k: _result(j) for k, j in made.items()}
    jobs = []
    for r in runs:
        m = made[r["problem"], r["key"]]
        if m["status"] != "ok":
            jobs.append((r | {"status": "not_run" if m["status"] == "not_run" else "problem_failed", "error": m.get("error")}, None))
            continue
        seed = r["seed"] if r.get("seed") is not None else algorithm_seed(seeds[r["problem"]][r["key"]], r["algorithm"])
        jobs.append((r | {"instance_hash": digest(m["instance"])},
                     pool.apply_async(_guard, (run_one, probs[r["problem"]], algs[r["algorithm"]], m["instance"], r.get("seconds"), seed))))
    rows = [base | _result(j) if j else base for base, j in jobs]
    return rows, sum(r.get("wall_s", 0.0) for r in [*made.values(), *rows])


def killed_for_memory():
    """How many processes of this job the kernel killed because its memory was used up; 0 if that cannot be told."""
    n = 0
    with contextlib.suppress(OSError, ValueError):
        for line in open("/proc/self/cgroup", encoding="utf-8"):
            _, kinds, path = line.strip().split(":", 2)
            for f in [f"/sys/fs/cgroup{path}/memory.events"] * (not kinds) + [f"/sys/fs/cgroup/memory{path}/memory.oom_control"] * (kinds == "memory"):
                with contextlib.suppress(OSError), open(f, encoding="utf-8") as fh:
                    n += sum(int(x.split()[1]) for x in fh if x.startswith("oom_kill "))
    return n


def core_list(n):
    ids = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
    if not ids:
        return None
    return mp.Array("i", [0] + [ids[i % len(ids)] for i in range(n)])


def main(bundle_path, result_path, deadline_s=None, mine=None):
    global END
    t0 = time.time()
    with open(bundle_path, encoding="utf-8") as fh:
        b = json.load(fh)
    if mine:
        part = "runs" if "runs" in b else "entries"
        b[part] = [b[part][int(i)] for i in mine.split(",")]
    n = int(os.environ.get("SLURM_CPUS_PER_TASK", b.get("cores", 4)))
    self_test()
    END = t0 + float(deadline_s or b["deadline_s"])
    out = {"mode": b["mode"], "cores": n, "node": os.environ.get("SLURMD_NODENAME", "local")}
    with mp.Pool(n, initializer=_init, initargs=(core_list(n), END)) as pool:
        if b["mode"] == "bench":
            out["bench"] = _result(pool.apply_async(_guard, (host.bench, b["code"], b["seconds"])))
            out["busy_core_s"] = out["bench"]["wall_s"]
        elif b["mode"] == "check":
            jobs = [(e["key"], pool.apply_async(_guard, (check_entry, e))) for e in b["entries"]]
            out["checks"] = {k: _result(j) for k, j in jobs}
            out["busy_core_s"] = sum(r["wall_s"] for r in out["checks"].values())
        else:
            out["runs"], out["busy_core_s"] = play(pool, b)
    out["oom"] = killed_for_memory() > 0
    if out["oom"]:
        for r in out.get("runs", []):
            if r["status"] in ("failed", "system_error"):
                r["error"] = f"{r.get('error', '')} (memory ran out during this job)"
    out["job_s"] = time.time() - float(os.environ.get("SEOS_T0", t0))      # from the start of the job script
    tmp = result_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    os.replace(tmp, result_path)


if __name__ == "__main__":
    main(*sys.argv[1:5])
