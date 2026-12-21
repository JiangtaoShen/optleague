"""How bundles reach a worker: a Slurm job on the HPC, or a local process for tests."""
import gzip
import io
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
GZIP = b"\x1f\x8b"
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

    def submit(self, key, bundle, limit_s, cores=None):
        """A job to wait for later (reference jobs). Locally it runs only when waited for, and again after a restart."""
        return {"key": key, "bundle": bundle, "limit": limit_s, "cores": cores}

    def wait(self, handle, stop_at=None, poll_s=None):
        return self.run(handle["key"], handle["bundle"], handle["limit"], cores=handle["cores"])

    def run(self, key, bundle, limit_s, stop_at=None, poll_s=None, cores=None):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "b.json"), os.path.join(d, "r.json")
            with open(src, "w", encoding="utf-8") as fh:
                json.dump(bundle | {"cores": min(cores or self.cores, self.cores)}, fh)   # never more than this machine gives
            env = os.environ | {"SEOS_SANDBOX": "none", "PYTHONPATH": str(PACKAGE.parent)}
            try:
                subprocess.run([sys.executable, "-m", "seos.worker.main", src, dst], env=env, check=True, timeout=limit_s + 120,
                               **children.group())
            except subprocess.SubprocessError as e:
                raise JobFailed(str(e)[-500:], "TIMEOUT" if isinstance(e, subprocess.TimeoutExpired) else "FAILED")
            with open(dst, encoding="utf-8") as fh:
                return json.load(fh)


class Slurm:
    """One Slurm job per bundle.

    The login node must never compute: it may only run the commands in LOGIN_COMMANDS. Anything else, including
    unpacking archives, belongs in the job script, which runs on a compute node.
    """

    LOGIN_COMMANDS = {"mkdir", "cat", "ls", "sbatch", "squeue", "sacct", "scancel"}

    def __init__(self, run_name, cfg):
        self.cfg, self.base = cfg, f"seos/runs/{run_name}"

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

    def run(self, key, bundle, limit_s, stop_at=None, poll_s=None, cores=None):
        """A job that starts late in the queue still gets its whole limit, but never past stop_at."""
        handle = self.submit(key, bundle, limit_s, cores)
        return self.wait(handle, min(time.time() + limit_s + self.cfg["queue_allowance_s"], stop_at or 1e12), poll_s,
                         hard=stop_at)

    def submit(self, key, bundle, limit_s, cores=None):
        """Uploads and submits a job: {"job", "dir"}, which wait() takes, also in a later process.
        cores: for this job instead of the usual number, with memory in proportion (reference jobs)."""
        key = f"{key}-{int(time.time())}"          # a replayed round must never read an old result
        c, d = self.cfg, f"{self.base}/jobs/{key}"
        n = cores or c["cores"]
        mem = max(c["mem_gb"], -(-c["mem_gb"] * n // c["cores"]))
        minutes = int(limit_s // 60) + 4
        script = f"""#!/bin/bash
#SBATCH -J seos-{key}
#SBATCH -p {c['partition']}
#SBATCH -C {c['constraint']}
#SBATCH -c {n}
#SBATCH --mem={mem}G
#SBATCH -t {minutes}
#SBATCH -o {d}/log.txt
set -e
export SEOS_T0=$(date +%s)
find /tmp -mindepth 1 -maxdepth 1 -user "$(id -un)" -name 'seos_job.*' -mmin +120 -exec rm -rf {{}} + || true
W=$(mktemp -d /tmp/seos_job.XXXXXX)
trap 'rm -rf "$W"' EXIT
export TMPDIR=$W
tar xzf seos/env.tar.gz -C "$W"
tar xf {self.base}/code.tar -C "$W"
gunzip -c {d}/bundle.json.gz > "$W/bundle.json"
rm -f {d}/bundle.json.gz
export SEOS_ENV=$W/env SEOS_SANDBOX=bwrap PYTHONPATH=$W PYTHONWARNINGS=ignore
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
"$SEOS_ENV/bin/python3.12" -m seos.worker.main "$W/bundle.json" "$W/result.json"
gzip "$W/result.json"
cp "$W/result.json.gz" {d}/result.tmp
mv {d}/result.tmp {d}/result.json.gz
find {self.base}/jobs -mindepth 1 -maxdepth 1 -type d -mtime +2 -exec rm -rf {{}} + || true
"""
        # a retried upload must not submit twice, so upload and submit are separate and sbatch is not retried
        self.ssh(f"mkdir -p -m 700 {d} && cat > {d}/bundle.json.gz", gzip.compress(json.dumps(bundle).encode()))
        self.ssh(f"cat > {d}/job.sh", script.encode())
        try:
            job = self.ssh(f"sbatch --parsable {d}/job.sh", tries=1).decode().strip().split(";")[0]
        except ClusterUnavailable:                   # it may have gone through all the same: then it must not run unseen
            try:
                for job in self.ssh(f"squeue -h -n seos-{key} -o %i", tries=1).decode().split():
                    self.ssh(f"scancel {job}", tries=1)
            except ClusterUnavailable:
                pass
            raise
        log.info("%s: job %s submitted", key, job)
        return {"job": job, "dir": d, "limit": limit_s}

    def wait(self, handle, stop_at, poll_s=None, hard=None):
        """The result of a submitted job; a job that is not done by stop_at is cancelled. Once it runs it gets its whole
        limit from then on, up to hard."""
        job, d = handle["job"], handle["dir"]
        try:
            return self._wait(job, d, stop_at, poll_s or self.cfg["poll_s"], handle.get("limit"), hard or 1e12) | {"job": job}
        except (ClusterUnavailable, JobFailed) as e:
            e.job = job
            try:
                self.ssh(f"scancel {job}", tries=1)   # only ever the job submitted above
            except ClusterUnavailable:
                pass
            raise

    def _wait(self, job, d, stop, poll_s, limit=None, hard=1e12):
        """Looks for the result file at every poll but asks the queue only once a minute. The home folder is NFS: the
        login node may go on missing a file a compute node has just written, for up to a minute, unless it rereads the
        folder first. So every look lists the folder, and a job that has left the queue gets result_wait_s more before it
        counts as failed, unless Slurm says it broke off."""
        state, asked, reached, left = "PENDING", time.time(), True, None
        look = f"ls {d} >/dev/null 2>/dev/null; cat {d}/result.json.gz 2>/dev/null || "
        while time.time() < stop:
            time.sleep(poll_s if left is None else min(poll_s, 10))
            ask = left is None and time.time() - asked >= 55
            try:
                r = self.ssh(look + (f"squeue -h -j {job} -o %T" if ask else "cat /dev/null"), tries=1)
                reached = True
            except ClusterUnavailable:
                reached = False
                continue
            if r[:2] == GZIP:
                return json.loads(gzip.decompress(r))
            if ask:
                state, asked = r.decode(errors="replace").strip(), time.time()
                if state == "RUNNING" and limit:   # started late in the queue: it still gets its limit
                    stop = max(stop, min(hard, time.time() + limit + 120))
                if not state:                  # left the queue: how did it end?
                    left = time.time()
                    state = self._ended(job)
            elif left is not None and not state:   # accounting may lag: ask again
                state = self._ended(job)
            if left is not None and (time.time() - left >= self.cfg.get("result_wait_s", 120)
                                     or state in UNFINISHED):
                tail = self.ssh(f"cat {d}/log.txt 2>/dev/null || cat /dev/null", tries=1).decode(errors="replace")[-800:]
                raise JobFailed(f"job {job} ended ({state or 'state unknown'}) without a result: {tail}", state)
        raise (JobFailed if reached and state != "PENDING" else ClusterUnavailable)(
            f"job {job} not finished in time, last seen {state}" + ("" if reached else ", cluster out of reach"))

    def _ended(self, job):
        """Slurm's final state of a job that has left the queue, such as COMPLETED or FAILED; "" if not known yet."""
        try:
            out = self.ssh(f"sacct -n -X -P -j {job} -o State", tries=1).decode(errors="replace").split()
        except ClusterUnavailable:
            return ""
        return out[0] if out else ""
