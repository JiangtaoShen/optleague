"""Entry point on the compute node: python -m seos.worker.main <bundle.json> <result.json>

Bundle "check": {"mode": "check", "deadline_s", "entries": [{"key", "side", "class", "tier", "code"}], "seeds"}
Bundle "match": {"mode": "match", "deadline_s", "problems": {id: {class, tier, code}},
                 "algorithms": {id: {class, code}}, "pairs": [[evaluation, prob, alg]], "seeds": [...]}
"""
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time

import numpy as np

from seos.classes import REGISTRY, TIERS
from seos.worker import host

END = None          # absolute time after which no new task starts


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
    host.generate("def generate(seed):\n    return {'coords': [[i, i * i] for i in range(9)]}", "RT.TSP", 1)


def algorithm_seed(seed, alg):
    """Unrelated to the instance's seed, with which an algorithm could rebuild the instance from the generator's code."""
    return int.from_bytes(hashlib.sha256(f"{seed} {alg}".encode()).digest()[:4]) % 2**31


def digest(inst):
    return hashlib.sha256(json.dumps(inst, sort_keys=True).encode()).hexdigest()


def check_entry(e, seeds):
    cls = REGISTRY[e["class"]]
    if e["side"] == "problem":
        hashes = []
        for s in seeds:
            a = host.generate(e["code"], e["class"], s)
            if digest(a) != digest(host.generate(e["code"], e["class"], s)):
                raise host.RunError("generate(seed) is not reproducible")
            hashes.append(digest(a))
        if len(set(hashes)) < len(hashes):
            raise host.RunError("different seeds give identical instances")
        return {"info": {"size": cls.size(a)}}
    objectives = []
    for s in seeds:
        inst = cls.sample(np.random.default_rng(s))
        objectives.append(host.run(e["code"], e["class"], inst, "standard", s)["objective"])
    return {"info": {"sample_objectives": objectives}}


def make_instance(prob, seed):
    return {"instance": host.generate(prob["code"], prob["class"], seed)}


def make_reference(prob, inst):
    return {"reference": host.reference(prob["class"], inst, prob["tier"], max(1.0, END - time.time()))}


def run_match(prob, alg, inst, seed):
    cls, factor = REGISTRY[prob["class"]], TIERS[prob["tier"]]
    longest = (cls.wall_limit if cls.KIND == "blackbox" else cls.budget)(inst, factor)
    if time.time() + longest > END + 60:                   # would be cut off half-way: do not start
        raise NotRun("not enough time left in this round")
    return host.run(alg["code"], prob["class"], inst, prob["tier"], seed)


def core_list(n):
    ids = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
    if not ids:
        return None
    return mp.Array("i", [0] + [ids[i % len(ids)] for i in range(n)])


def main(bundle_path, result_path):
    global END
    t0 = time.time()
    with open(bundle_path, encoding="utf-8") as fh:
        b = json.load(fh)
    n = int(os.environ.get("SLURM_CPUS_PER_TASK", b.get("cores", 4)))
    self_test()
    END = t0 + b["deadline_s"]
    out = {"mode": b["mode"], "cores": n, "node": os.environ.get("SLURMD_NODENAME", "local")}
    with mp.Pool(n, initializer=_init, initargs=(core_list(n), END)) as pool:
        if b["mode"] == "check":
            jobs = [(e["key"], pool.apply_async(_guard, (check_entry, e, b["seeds"]))) for e in b["entries"]]
            out["checks"] = {k: _result(j) for k, j in jobs}
            out["busy_core_s"] = sum(r["wall_s"] for r in out["checks"].values())
        else:
            out["runs"], out["busy_core_s"] = match(pool, b)
    out["job_s"] = time.time() - float(os.environ.get("SEOS_T0", t0))      # from the start of the job script
    tmp = result_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    os.replace(tmp, result_path)


def match(pool, b):
    probs, algs, seeds = b["problems"], b["algorithms"], b["seeds"]
    keys = [(p, i) for i in range(len(seeds)) for p in probs]
    inst = {k: pool.apply_async(_guard, (make_instance, probs[k[0]], seeds[k[1]])) for k in keys}
    inst = {k: _result(j) for k, j in inst.items()}
    good = [k for k in keys if inst[k]["status"] == "ok"]
    refs, jobs = {}, []
    for i, seed in enumerate(seeds):                       # instance 0 of every pair first, if time should run out
        for k in [k for k in good if k[1] == i]:
            refs[k] = pool.apply_async(_guard, (make_reference, probs[k[0]], inst[k]["instance"]))
        jobs += [(ev, p, a, i, pool.apply_async(_guard, (run_match, probs[p], algs[a], inst[p, i]["instance"], algorithm_seed(seed, a))))
                 for ev, p, a in b["pairs"] if (p, i) in refs]
    runs = [(ev, p, a, i, _result(j)) for ev, p, a, i, j in jobs]
    refs = {k: _result(j) for k, j in refs.items()}
    busy = sum(r["wall_s"] for r in [*inst.values(), *refs.values(), *(r[4] for r in runs)])

    rows = [{"evaluation": ev, "problem": p, "algorithm": a, "instance": i, "error": inst[p, i]["error"],
             "status": "not_run" if inst[p, i]["status"] == "not_run" else "problem_failed"}
            for i in range(len(seeds)) for ev, p, a in b["pairs"] if (p, i) not in refs]
    for k in good:
        mine = [r for r in runs if (r[1], r[3]) == k]
        found = [r[4]["objective"] for r in mine if r[4]["status"] == "ok"]
        solver = refs[k].get("reference")                  # None if the reference solver ran out of time
        ref, source, blackbox = solver, "solver", REGISTRY[probs[k[0]]["class"]].KIND == "blackbox"
        if not blackbox and found and solver is not None and min(found) < solver * (1 - 1e-9):
            ref, source = min(found), "best_found"
        for ev, p, a, i, r in mine:
            if r["status"] == "ok" and solver is None and not blackbox:
                r |= {"status": "no_reference", "error": "not scored, no reference: " + refs[k].get("error", "")[-300:]}
            elif r["status"] == "ok":
                r |= host.gaps(r, ref)
            elif r["status"] == "failed":
                r |= {"gap": 1.0, "gap10": 1.0, "gap50": 1.0}
            rows.append({"evaluation": ev, "problem": p, "algorithm": a, "instance": i, "reference": ref,
                         "reference_source": source, "solver_reference": solver, "instance_hash": digest(inst[k]["instance"]), **r})
    return rows, busy


if __name__ == "__main__":
    main(*sys.argv[1:3])
