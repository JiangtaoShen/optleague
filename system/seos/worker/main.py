"""Entry point on the compute node: python -m seos.worker.main <bundle.json> <result.json>

Bundle "check": {"mode": "check", "deadline_s", "entries": [{"key", "side", "class", "code"}], "seeds"}
Bundle "bench": {"mode": "bench", "deadline_s", "code", "seconds"}: a script an agent runs for itself
Bundle "match": {"mode": "match", "deadline_s", "problems": {id: {class, tier, code}},
                 "algorithms": {id: {class, code}}, "pairs": [[evaluation, prob, alg]], "seeds": [...], "preview"?}:
                 fresh instances with a reference each; with "preview" (a problem side's trial) the solver of a problem
                 of a type of its own also runs with the algorithms' time ("solver_short"), for the interval check
Bundle "league": {"mode": "league", "deadline_s", "problems", "algorithms", "pairs": [[evaluation, prob, alg, pools?]],
                  "instances": {prob: [[pool_key, seed], ...]}}: the league's own matches and trials, on the fixed instances
                  of each problem and without a reference: the league keeps the best known solution of each instance. A
                  pair with pools plays only the instances of those pools
Bundle "reference": {"mode": "reference", "deadline_s", "problems": {id: {class, tier, code, solver, type?}},
                     "tasks": [{"key", "problem", "seed", "kind": "short" | "long", "seconds", "solver_seed"}]}:
                     the problem's own solver on the instance generate(seed), with the algorithms' time (short) or for
                     `seconds` (long); a built-in type without a solver of the problem side uses its outside solver
Entries of a type the problem side defined also have "type" {rules, seconds, objective}; its problems have "solver" and
"reference_time" (its time, as a multiple of the algorithms'), in the check also "simple" when they define the type; its algorithms have "sample" in the check, the code of a generator.
"""
import contextlib
import hashlib
import json
import multiprocessing as mp
import os
import sys
import time

import numpy as np

from seos.classes import TIERS, relative_gap
from seos.worker import host

END = None          # absolute time after which no new task starts
LEAST_MARGIN = 0.01 # by which the solver of a new type must beat its simple method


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
    spec = e.get("type")
    cls = host.type_of(e["class"], spec, strict=e["side"] == "problem")     # an algorithm is not tested on the rules
    if e["side"] == "algorithm":
        samples = [host.generate(e["sample"], e["class"], s, spec) if spec else cls.sample(np.random.default_rng(s)) for s in seeds]
        return {"info": {"sample_objectives": [host.play(e["code"], cls, inst, 1.0, algorithm_seed(s, "check"))["objective"]
                                               for inst, s in zip(samples, seeds)]}}
    instances = []
    for s in seeds:
        instances.append(host.generate(e["code"], e["class"], s, spec))
        if digest(instances[-1]) != digest(host.generate(e["code"], e["class"], s, spec)):
            raise host.RunError("generate(seed) is not reproducible")
    if len({digest(i) for i in instances}) < len(instances):
        raise host.RunError("different seeds give identical instances")
    return {"info": {"size": cls.size(instances[-1])} | (check_type(e, cls, instances) if spec else {})}


def part(name, *args):
    """A run of one file of a type; its errors say which file it was."""
    try:
        return host.play(*args)
    except host.RunError as e:
        raise host.RunError(f"{name}: {e}")


def check_type(e, cls, instances):
    """The problem side must solve its own problem. When it defines the type, its solver must also beat its simple method:
    where that is as good as anything known, nothing shows that there is something to find."""
    solver = [part("solver.py", e["solver"], cls, inst, 2.0, 0)["objective"] for inst in instances]
    if min(map(abs, solver)) < 1e-9:
        raise host.RunError("the objective of your solver is 0, so no relative gap can be computed")
    info = {"solver_objectives": [abs(v) for v in solver]}
    if "simple" not in e:
        return info
    with host.referee(cls, instances[0], 60) as evaluate:
        for nonsense in host.NONSENSE:
            with contextlib.suppress(ValueError):
                if evaluate(nonsense) < solver[0]:
                    raise host.RunError(f"evaluate() accepts {json.dumps(nonsense)} as a solution better than your solver's")
    simple = [part("simple.py", e["simple"], cls, inst, 1.0, 0)["objective"] for inst in instances]
    info["simple_gaps"] = [round(relative_gap(a, b), 4) for a, b in zip(simple, solver)]
    if sum(info["simple_gaps"]) / len(instances) < LEAST_MARGIN:
        raise host.RunError(f"simple.py comes within {info['simple_gaps']} of solver.py (gap per instance); on average it must be at "
                            f"least {LEAST_MARGIN} behind, otherwise nothing shows that the problem is hard")
    return info


def make_instance(prob, seed):
    return {"instance": host.generate(prob["code"], prob["class"], seed, prob.get("type"))}


def make_reference(prob, inst):
    return {"reference": host.reference(prob["class"], inst, prob["tier"], max(1.0, END - time.time()), prob.get("type"), prob.get("solver"),
                                        prob.get("reference_time", 2.0))}


def reference_run(prob, inst, task):
    """One run of a problem's solver: objective at the end and at half time, to tell whether it was still improving."""
    cls = host.type_of(prob["class"], prob.get("type"))
    seconds = cls.budget(inst, TIERS[prob["tier"]]) if task["kind"] == "short" else float(task["seconds"])
    if time.time() + seconds > END + 60:
        raise NotRun("not enough time left in this job")
    if prob.get("solver"):
        r = host.play(prob["solver"], cls, inst, seconds / cls.budget(inst, 1.0), int(task["solver_seed"]))
        return {"objective": r["objective"], "objective50": r["objective50"], "seconds": seconds}
    if task["kind"] == "short":
        raise NotRun("a built-in type has no solver of its own to run with the algorithms' time")
    return {"objective": float(cls.reference(inst, seconds)), "objective50": None, "seconds": seconds,
            "bound": getattr(cls, "REFERENCE_IS_BOUND", False)}


def references(pool, b):
    """All tasks of a reference job; every instance is made once, however many runs it gets."""
    probs, tasks = b["problems"], b["tasks"]
    made = {k: pool.apply_async(_guard, (make_instance, probs[k[0]], k[1])) for k in dict.fromkeys((t["problem"], t["seed"]) for t in tasks)}
    made = {k: _result(j) for k, j in made.items()}
    jobs = [(t, pool.apply_async(_guard, (reference_run, probs[t["problem"]], made[t["problem"], t["seed"]]["instance"], t)))
            for t in tasks if made[t["problem"], t["seed"]]["status"] == "ok"]
    done = [(t, _result(j)) for t, j in jobs]
    rows = [t | {"instance_hash": digest(made[t["problem"], t["seed"]]["instance"])} | r for t, r in done]
    rows += [t | {"status": made[t["problem"], t["seed"]]["status"], "error": made[t["problem"], t["seed"]].get("error")}
             for t in tasks if made[t["problem"], t["seed"]]["status"] != "ok"]
    return rows, sum(r["wall_s"] for r in [*made.values(), *(r for _, r in done)])


def solver_short(prob, inst):
    """The problem's own solver with the algorithms' time: the short run of the interval check."""
    cls = host.type_of(prob["class"], prob.get("type"))
    return {"objective": host.play(prob["solver"], cls, inst, TIERS[prob["tier"]], 0)["objective"]}


def run_match(prob, alg, inst, seed):
    cls, factor = host.type_of(prob["class"], prob.get("type")), TIERS[prob["tier"]]
    if time.time() + cls.budget(inst, factor) > END + 60:                   # would be cut off half-way: do not start
        raise NotRun("not enough time left in this round")
    return host.play(alg["code"], cls, inst, factor, seed)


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
        if b["mode"] == "bench":
            out["bench"] = _result(pool.apply_async(_guard, (host.bench, b["code"], b["seconds"])))
            out["busy_core_s"] = out["bench"]["wall_s"]
        elif b["mode"] == "check":
            jobs = [(e["key"], pool.apply_async(_guard, (check_entry, e, b["seeds"]))) for e in b["entries"]]
            out["checks"] = {k: _result(j) for k, j in jobs}
            out["busy_core_s"] = sum(r["wall_s"] for r in out["checks"].values())
        elif b["mode"] == "league":
            out["runs"], out["busy_core_s"] = league(pool, b)
        elif b["mode"] == "reference":
            out["runs"], out["busy_core_s"] = references(pool, b)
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
    refs, shorts, jobs = {}, {}, []
    for i, seed in enumerate(seeds):                       # instance 0 of every pair first, if time should run out
        for k in [k for k in good if k[1] == i]:
            refs[k] = pool.apply_async(_guard, (make_reference, probs[k[0]], inst[k]["instance"]))
            if b.get("preview") and probs[k[0]].get("type") and probs[k[0]].get("solver"):   # its reference is that solver too
                shorts[k] = pool.apply_async(_guard, (solver_short, probs[k[0]], inst[k]["instance"]))
        jobs += [(ev, p, a, i, pool.apply_async(_guard, (run_match, probs[p], algs[a], inst[p, i]["instance"], algorithm_seed(seed, a))))
                 for ev, p, a in b["pairs"] if (p, i) in refs]
    runs = [(ev, p, a, i, _result(j)) for ev, p, a, i, j in jobs]
    refs = {k: _result(j) for k, j in refs.items()}
    shorts = {k: _result(j) for k, j in shorts.items()}
    busy = sum(r["wall_s"] for r in [*inst.values(), *refs.values(), *shorts.values(), *(r[4] for r in runs)])

    rows = [{"evaluation": ev, "problem": p, "algorithm": a, "instance": i, "error": inst[p, i]["error"],
             "status": "not_run" if inst[p, i]["status"] == "not_run" else "problem_failed"}
            for i in range(len(seeds)) for ev, p, a in b["pairs"] if (p, i) not in refs]
    for k in good:
        mine = [r for r in runs if (r[1], r[3]) == k]
        ref = refs[k].get("reference")                     # None if the reference solver ran out of time
        for ev, p, a, i, r in mine:
            if ref is None and (r["status"] == "ok" or r["status"] == "failed" and probs[p].get("type")):
                # in a type of its own the problem side has not even shown that there is a solution
                why = "the problem side's solver did not finish" if probs[p].get("type") else refs[k].get("error", "")[-300:]
                r |= {"status": "no_reference", "error": "not scored, no reference: " + why}      # solver.py stays hidden
            elif r["status"] == "ok":
                r |= host.gaps(r, ref)
            elif r["status"] == "failed":
                r |= {"gap": 1.0, "gap10": 1.0, "gap50": 1.0}
            short = shorts[k].get("objective") if k in shorts else None
            rows.append({"evaluation": ev, "problem": p, "algorithm": a, "instance": i, "reference": ref,
                         "instance_hash": digest(inst[k]["instance"]), **({"solver_short": short} if k in shorts else {}), **r})
    return rows, busy


def league(pool, b):
    """Runs on fixed instances, the first instance of every pair first, should time run out."""
    probs, algs, instances = b["problems"], b["algorithms"], b["instances"]
    made = {(p, k): pool.apply_async(_guard, (make_instance, probs[p], seed)) for p, ks in instances.items() for k, seed in ks}
    made = {key: _result(j) for key, j in made.items()}
    seeds = {(p, k): seed for p, ks in instances.items() for k, seed in ks}
    jobs, rows = [], []
    mine = [(pair[:3], [x for x in instances[pair[1]] if len(pair) < 4 or x[0].split("/")[0] in pair[3]]) for pair in b["pairs"]]
    for i in range(max(map(len, instances.values()), default=0)):
        for (ev, p, a), ks in mine:
            if i >= len(ks):
                continue
            k = ks[i][0]
            base = {"evaluation": ev, "problem": p, "algorithm": a, "instance": i, "pool_key": k}
            if made[p, k]["status"] != "ok":
                rows.append(base | {"status": "not_run" if made[p, k]["status"] == "not_run" else "problem_failed",
                                    "error": made[p, k].get("error")})
                continue
            inst = made[p, k]["instance"]
            jobs.append((base | {"instance_hash": digest(inst)},
                         pool.apply_async(_guard, (run_match, probs[p], algs[a], inst, algorithm_seed(seeds[p, k], a)))))
    done = [(base, _result(j)) for base, j in jobs]
    rows += [base | r for base, r in done]
    return rows, sum(r["wall_s"] for r in [*made.values(), *(r for _, r in done)])


if __name__ == "__main__":
    main(*sys.argv[1:3])
