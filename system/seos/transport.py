"""How bundles reach a worker: a Slurm job on the HPC, or a local process for tests."""
import dataclasses
import gzip
import io
import itertools
import json
import logging
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import time

from . import children

log = logging.getLogger("seos")
PACKAGE = pathlib.Path(__file__).parent
UNFINISHED = {"FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE"}   # Slurm: no result to come


class ClusterUnavailable(Exception):
    """The cluster cannot be reached or does not start the job: wait and try again."""
    job = None                  # Slurm job id, if one was submitted


class JobFailed(Exception):
    """The job ran but gave no result. state: how Slurm says it ended, "" if it did not say."""
    job = None

    def __init__(self, message, state=""):
        super().__init__(message)
        self.state = state


class Local:
    """Runs trusted code without a sandbox. Never use it with agent-written code."""

    def __init__(self, cores=8):
        self.cores = cores

    def prepare(self):
        pass

    def ready(self):
        pass

    def run(self, key, bundle, limit_s, poll_s=None, cores=1):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "b.json"), os.path.join(d, "r.json")
            with open(src, "w", encoding="utf-8") as fh:
                json.dump(bundle | {"cores": min(cores, self.cores)}, fh)   # never more than this machine gives
            env = os.environ | {"SEOS_SANDBOX": "none", "PYTHONPATH": str(PACKAGE.parent)}
            try:
                subprocess.run([sys.executable, "-m", "seos.worker.main", src, dst], env=env, check=True, timeout=limit_s + 120,
                               **children.group())
            except subprocess.SubprocessError as e:
                raise JobFailed(str(e)[-500:], "TIMEOUT" if isinstance(e, subprocess.TimeoutExpired) else "FAILED")
            with open(dst, encoding="utf-8") as fh:
                res = json.load(fh)
            return res | {"ran_s": res["job_s"]}

    def abandon(self):
        pass


@dataclasses.dataclass
class Job:
    """A Slurm job with its share of a bundle."""
    number: int
    work: list                  # the places of its runs or entries in the bundle
    cores: int
    gb: int
    again: bool                 # the second attempt
    since: float                # when it was submitted
    started: bool = False
    left: float = 0.0           # when it was seen to have left the queue


def sizes(need, free, cfg):
    """[(cores, GB)] of the jobs for work that can use so many cores, given what the nodes have free [(cores, GB)]: all of it side by
    side, with the most memory per core that allows this. If there is no room for that, what there is, and at the least one job of
    the least size: the work is then done one after the other."""
    least, memory = cfg["cores"]["least"], cfg["gb_per_core"]
    for each in range(memory["most"], memory["least"] - 1, -1):
        jobs, left = [], need
        for n in sorted((min(cores, gb // each) for cores, gb in free), reverse=True):
            if left > 0 and n >= least:
                jobs.append((min(n, max(left, least)), each * min(n, max(left, least))))
                left -= jobs[-1][0]
        if left <= 0:
            break
    return jobs or [(least, least * memory["least"])]


class Slurm:
    """A bundle as one or more Slurm jobs.

    The login node must never compute: it may only run the commands in LOGIN_COMMANDS. Anything else, including
    unpacking archives, belongs in the job script, which runs on a compute node.
    """

    LOGIN_COMMANDS = {"mkdir", "cat", "ls", "sbatch", "squeue", "sacct", "scancel", "sinfo"}

    def __init__(self, run_name, cfg):
        self.cfg, self.base, self.open = cfg, f"seos/runs/{run_name}", []        # open: the jobs of each bundle under way

    def ssh(self, command, data=None, timeout=90, tries=3):
        for part in re.split(r"&&|\|\||[;|&\n]", command):
            if part.split()[:1] and part.split()[0] not in self.LOGIN_COMMANDS:
                raise ValueError(f"not allowed on the login node: {part.strip()}")
        for attempt in range(tries):
            try:
                r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", self.cfg["host"], command],
                                   input=data, capture_output=True, timeout=timeout,
                                   **({} if data is not None else {"stdin": subprocess.DEVNULL}))
                if r.returncode == 0:
                    return r.stdout
                err = r.stderr.decode(errors="replace")[-400:]
            except subprocess.TimeoutExpired:
                err = "ssh timed out"
            log.warning("ssh attempt %d failed: %s", attempt + 1, err.strip())
            if attempt + 1 < tries:
                time.sleep(5 * 2**attempt)
        raise ClusterUnavailable(err.strip())

    def prepare(self):
        """Upload the trusted worker code as one file; each job unpacks it on its compute node."""
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for p in sorted(PACKAGE.rglob("*.py")):
                tar.add(p, arcname=str(pathlib.PurePosixPath("seos", *p.relative_to(PACKAGE).parts)))
        self.ssh(f"mkdir -p {self.base}/jobs && cat > {self.base}/code.tar", buf.getvalue())

    def ready(self):
        self.ssh("ls seos/env.tar.gz")

    def run(self, key, bundle, limit_s, poll_s=None, cores=1):
        """The result of a bundle whose work can use so many cores and needs at most limit_s on them. Its runs or entries are shared
        out among jobs (sizes(), above); one with fewer cores than work does it one after the other and has longer for it. A job that
        does not start soon is taken back for one of the least size, which waits as long as it takes. One that breaks off, or runs
        out of memory, is done once more with more memory. ran_s: how long it all ran, but never more than limit_s; the rest was
        for want of free nodes."""
        c, key = self.cfg, f"{key}-{int(time.time())}"          # a replayed round must never read an old result
        d, least, part = f"{self.base}/jobs/{key}", c["cores"]["least"], next((k for k in ("runs", "entries") if k in bundle), None)
        jobs, ids, outs, done, count = {}, [], [], {}, itertools.count(1)
        work = list(range(len(bundle[part]))) if part else [0]
        cores = min(cores, c["cores"]["most"])
        waves = lambda work, cores: -(-len(work) // cores)      # how many times in a row the cores are filled
        poll_s, asked, heard = poll_s or c["poll_s"], time.time(), time.time()

        def submit(todo, sizes, again=False):
            """Shares the work out, one piece to a core, in the order given."""
            slots = [n for n, (size, _) in enumerate(sizes) for _ in range(size)]
            for n, (size, gb) in enumerate(sizes):
                share = [x for i, x in enumerate(todo) if slots[i % len(slots)] == n]
                if share:
                    j = Job(next(count), share, size, gb, again, time.time())
                    ids.append(self._submit(key, d, j, limit_s * max(1, waves(share, size) / waves(work, cores)), bool(part)))
                    jobs[ids[-1]] = j

        def broke(i, j, state):
            """Once more, or the end."""
            log.warning("%s: job %s ended without a result (%s)", key, i, state or "state unknown")
            if j.again:
                tail = self.ssh(f"cat {d}/log-{j.number}.txt 2>/dev/null || cat /dev/null", tries=1).decode(errors="replace")[-800:]
                raise JobFailed(f"job {i} ended ({state or 'state unknown'}) without a result: {tail}", state)
            submit(j.work, [(least, least * c["gb_per_core"]["again"])], again=True)

        self.ssh(f"mkdir -p -m 700 {d} && cat > {d}/bundle.json.gz", gzip.compress(json.dumps(bundle).encode()))
        self.open.append(jobs)
        try:
            submit(work, sizes(cores, self._free(), c))
            wait = poll_s
            while jobs:
                time.sleep(wait)
                gone = any(j.left for j in jobs.values())
                ask = gone or time.time() - asked >= 55         # the queue only once a minute
                try:                                            # the folder is NFS: only listing it makes a new file show
                    names = ",".join(f"seos-{key}.{j.number}" for j in jobs.values())
                    seen = self.ssh(f"ls {d}" + (f" && squeue -h -n {names} -o '%i %T'" if ask else ""), tries=1).decode().splitlines()
                except ClusterUnavailable as e:                 # the jobs run on: their results are collected later
                    if time.time() - heard > c["queue_hours"] * 3600:
                        raise ClusterUnavailable(f"{key}: cluster out of reach") from e
                    wait = min(2 * wait, 300)
                    continue
                heard = time.time()
                asked, states = heard if ask else asked, dict(x.split()[:2] for x in seen if " " in x)
                for i, j in list(jobs.items()):
                    if f"result-{j.number}.json.gz" in seen:
                        out = json.loads(gzip.decompress(self.ssh(f"cat {d}/result-{j.number}.json.gz")))
                        del jobs[i]
                        outs.append(out)
                        if out.get("oom") and not j.again:      # a run the kernel killed may have been the victim of another one
                            broke(i, j, "OUT_OF_MEMORY")
                        elif part == "runs":
                            done |= {n: r | {"node": out["node"]} for n, r in zip(j.work, out["runs"])}
                        else:
                            done |= out.get("checks", {})
                    elif ask and i not in states:               # left the queue: accounting and the result file may lag
                        j.left, state = j.left or heard, self._ended(i)
                        if state in UNFINISHED or heard - j.left >= c["result_wait_s"]:
                            del jobs[i]
                            broke(i, j, state)
                    elif ask and states[i] != "PENDING":
                        j.started = True
                    elif ask and not j.started and (j.cores, j.gb) > (least, least * c["gb_per_core"]["least"]) and not j.again \
                            and heard - j.since > c["patience_s"]:
                        log.info("%s: job %s (%d cores, %d GB) does not start: one of the least size", key, i, j.cores, j.gb)
                        self.ssh(f"scancel {i}")
                        del jobs[i]
                        submit(j.work, [(least, least * c["gb_per_core"]["least"])])
                    if i in jobs and heard - j.since > c["queue_hours"] * 3600:
                        raise ClusterUnavailable(f"{key}: job {i} did not start in {c['queue_hours']} hours")
                wait = min(poll_s, 10) if any(j.left for j in jobs.values()) else poll_s
        except (ClusterUnavailable, JobFailed) as e:
            e.job = ",".join(ids) or None
            raise
        finally:
            self._cancel(jobs)
            self.open.remove(jobs)
        n = sum(o["cores"] for o in outs)
        return outs[-1] | {"job": ",".join(ids), "node": ",".join(sorted({o["node"] for o in outs})), "cores": n,
                           "job_s": sum(o["cores"] * o["job_s"] for o in outs) / n, "busy_core_s": sum(o["busy_core_s"] for o in outs),
                           "ran_s": min(limit_s, max(o["job_s"] for o in outs))} | (
            {"runs": [done[x] for x in work]} if part == "runs" else {"checks": done} if part else {})

    def _cancel(self, jobs):
        """Takes back jobs submitted here, and only those."""
        if jobs:
            try:
                self.ssh(f"scancel {' '.join(jobs)}", tries=1)
            except ClusterUnavailable:
                log.warning("jobs left behind: %s", " ".join(jobs))

    def abandon(self):
        """The run is being ended from outside: nothing of it may stay in the queue."""
        for jobs in list(self.open):
            self._cancel(dict(jobs))

    def _free(self):
        """[(free cores, free memory in GB)] of the nodes of our CPU type."""
        c = self.cfg
        out = self.ssh(f"sinfo -h -N -p {c['partition']} -t idle,mix -O CPUsState:20,Memory:12,AllocMem:12,Features:200").decode(errors="replace")
        nodes = [x.split() for x in out.splitlines()]
        return [(int(x[0].split("/")[1]), (int(x[1]) - int(x[2])) // 1024) for x in nodes if len(x) == 4 and c["constraint"] in x[3].split(",")]

    def _submit(self, key, d, j, limit_s, shared):
        """Submits a job on the bundle in d; returns its Slurm number. shared: it does only its share of the work."""
        c = self.cfg
        script = f"""#!/bin/bash
#SBATCH -J seos-{key}.{j.number}
#SBATCH -p {c['partition']}
#SBATCH -C {c['constraint']}
#SBATCH -c {j.cores}
#SBATCH --mem={j.gb}G
#SBATCH -t {int(limit_s // 60) + 4}
#SBATCH -o {d}/log-{j.number}.txt
set -e
export SEOS_T0=$(date +%s)
find /tmp -mindepth 1 -maxdepth 1 -user "$(id -un)" -name 'seos_job.*' -mmin +120 -exec rm -rf {{}} + || true
W=$(mktemp -d /tmp/seos_job.XXXXXX)
trap 'rm -rf "$W"' EXIT
export TMPDIR=$W
tar xzf seos/env.tar.gz -C "$W"
tar xf {self.base}/code.tar -C "$W"
gunzip -c {d}/bundle.json.gz > "$W/bundle.json"
export SEOS_ENV=$W/env SEOS_SANDBOX=bwrap PYTHONPATH=$W PYTHONWARNINGS=ignore
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
"$SEOS_ENV/bin/python3.12" -m seos.worker.main "$W/bundle.json" "$W/result.json" {limit_s:.0f} {",".join(map(str, j.work)) if shared else ""}
gzip "$W/result.json"
cp "$W/result.json.gz" {d}/result-{j.number}.tmp
mv {d}/result-{j.number}.tmp {d}/result-{j.number}.json.gz
find {self.base}/jobs -mindepth 1 -maxdepth 1 -type d -mtime +2 -exec rm -rf {{}} + || true
"""
        try:                                         # not retried: it must not submit twice
            job = self.ssh("sbatch --parsable", script.encode(), tries=1).decode().strip().split(";")[0]
        except ClusterUnavailable:                   # it may have gone through all the same: then it must not run unseen
            try:
                for job in self.ssh(f"squeue -h -n seos-{key}.{j.number} -o %i", tries=1).decode().split():
                    self.ssh(f"scancel {job}", tries=1)
            except ClusterUnavailable:
                pass
            raise
        log.info("%s: job %s submitted, %d cores, %d GB", key, job, j.cores, j.gb)
        return job

    def _ended(self, job):
        """Slurm's final state of a job that has left the queue, such as COMPLETED or FAILED; "" if not known yet."""
        try:
            out = self.ssh(f"sacct -n -X -P -j {job} -o State", tries=1).decode(errors="replace").split()
        except ClusterUnavailable:
            return ""
        return out[0] if out else ""
