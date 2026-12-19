"""Everything a run keeps on disk.

runs/<name>/
  world/                versioned: one commit per finished stage
    meta/  problem_side/  algorithm_side/                  the agents' directories
    system/             state, results, round records, snapshots list and the frozen setup; agents cannot see it
  history.git           the versions of world/
  ledger.jsonl          what every agent call and cluster job cost, including work that was undone
  archive/              per round: what each agent was asked and did, and the code and result of every cluster job
  run.log, lock, STOP

A stage changes world/ freely. Only commit() makes the changes permanent; restore() returns to the last commit.
The ledger and the archive are records of what happened, so they are never undone.
"""
import hashlib
import io
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import threading

import yaml

from .agents import TOKENS, price, read_transcript
from .files import empty_dir, now, read_jsonl, write

log = logging.getLogger("seos")
PACKAGE = pathlib.Path(__file__).parent
ROOT = PACKAGE.parent
GIT_FILES = (".git", ".gitignore", ".gitattributes", ".gitmodules")


def fingerprint(root):
    """Identifies the code and the prompts under a directory."""
    h = hashlib.sha256()
    for p in sorted([*(root / "seos").rglob("*.py"), *(root / "prompts").glob("*.md")]):
        h.update(p.relative_to(root).as_posix().encode() + p.read_bytes())
    return h.hexdigest()[:12]


class Store:
    def __init__(self, path):
        self.path = pathlib.Path(path).resolve()
        self.world, self.system, self.setup = self.path / "world", self.path / "world/system", self.path / "world/system/setup"
        self.git_dir, self.archive, self.ledger = self.path / "history.git", self.path / "archive", self.path / "ledger.jsonl"
        self.lock = threading.Lock()

    # ---------- versions ----------
    def _git(self, *args, text=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}         # no influence from user settings
        r = subprocess.run(["git", "--git-dir", str(self.git_dir), "--work-tree", str(self.world), *args], cwd=self.world,
                           env=env, capture_output=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise RuntimeError(f"git {args[0]}: {r.stderr.decode(errors='replace')[-500:]}")
        return r.stdout.decode() if text else r.stdout

    def exists(self):
        return (self.git_dir / "refs/heads/main").exists() or (self.git_dir / "packed-refs").exists()

    def create(self, config):
        """A new run with its own frozen copy of the settings, the prompts and the code."""
        self._init()
        write(self.setup / "config.yaml", pathlib.Path(config).read_text(encoding="utf-8"))
        self.freeze_code()

    def _init(self):
        for d in (self.git_dir, self.world):                     # left over from a creation that did not finish
            empty_dir(d)
        self.archive.mkdir(parents=True, exist_ok=True)
        self.setup.mkdir(parents=True, exist_ok=True)
        self._git("init", "-q", "-b", "main")
        for key, value in (("user.name", "seos"), ("user.email", "seos@localhost"), ("core.excludesFile", ""),
                           ("gc.autoDetach", "false"), ("maintenance.autoDetach", "false"), ("core.fsync", "committed")):
            self._git("config", key, value)

    def freeze_code(self):
        for name in ("seos", "prompts"):
            shutil.rmtree(self.setup / name, ignore_errors=True)
            shutil.copytree(ROOT / name, self.setup / name, ignore=shutil.ignore_patterns("__pycache__"))

    def fork(self, source, version):
        """A new run that starts from any version of another one, e.g. a snapshot tag or round-00012."""
        source.commit_of(version)                                # an unknown version fails before anything is made
        self._init()
        source.extract(version, self.world)
        self.commit(f"forked from {source.path.name} at {version}")

    def commit_of(self, version):
        return self._git("rev-parse", "--verify", f"{version}^{{commit}}").strip()

    def versions(self):
        """The tags, such as round-00012 and hour-024."""
        return self._git("tag").split()

    def extract(self, version, dest, paths=()):
        """world/ as it was at a version, or only the folders and files under paths, into dest."""
        data = self._git("archive", "--format=tar", version, "--", *paths, text=False)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(dest, filter="data")

    def commit(self, message, tags=()):
        for p in [p for p in self.world.rglob(".git*") if p.name in GIT_FILES]:      # an agent must not steer git
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", "\n".join([message, "", *(f"tag: {t}" for t in tags)]))
        self._tag()

    def _tag(self):
        """The last commit names its own tags, so a run that was killed between the two can make up for it."""
        for line in self._git("log", "-1", "--format=%b").splitlines():
            if line.startswith("tag: "):
                self._git("tag", "-f", line[5:])

    def restore(self):
        """Back to the last commit. Also brings the records in order after a crash."""
        for p in self.git_dir.rglob("*.lock"):                   # we hold the run's lock, so these are leftovers
            p.unlink()
        self._git("reset", "-q", "--hard")
        self._git("clean", "-q", "-ffdx")
        self._tag()
        self._close_interrupted()

    # ---------- versioned records ----------
    def settings(self):
        load = lambda name: yaml.safe_load((self.setup / name).read_text(encoding="utf-8"))
        return load("config.yaml")

    def load_state(self):
        p = self.system / "state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def save_state(self, state):
        write(self.system / "state.json", json.dumps(state, indent=1, ensure_ascii=False))

    # One file per round, because git stores a changed file as a whole: one growing file would be stored every round.
    def read(self, name):
        return [r for p in sorted((self.system / name).glob("round_*.jsonl")) for r in read_jsonl(p)]

    def record(self, name, t, records):
        write(self.system / name / f"round_{t:05d}.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))

    # ---------- permanent records ----------
    def charge(self, **entry):
        line = json.dumps({"time": now()} | entry, ensure_ascii=False) + "\n"
        with self.lock, open(self.ledger, "ab+") as fh:
            if fh.tell() and fh.seek(-1, os.SEEK_END) and fh.read(1) != b"\n":
                line = "\n" + line                               # the last line was cut off by a crash
            fh.write(line.encode(errors="replace"))

    def spent(self):
        rows = read_jsonl(self.ledger)
        return {k: round(sum(r.get(k) or 0 for r in rows), 3) for k in ("usd", "core_hours", "busy_core_hours")} \
            | {"cost_unknown": sum(not r.get("cost_complete", True) and not r.get("estimated") for r in rows)}

    def costs(self, t=None):
        """Per agent: calls, USD and tokens, in the whole run or in round t. Undone work is included, because it was paid."""
        out = {}
        for r in read_jsonl(self.ledger):
            if r["kind"] == "agent" and t in (None, r["round"]):
                agent = re.sub(r"^\d+_|_(repair|again)$", "", r["name"])
                a = out.setdefault(agent, {"calls": 0, "usd": 0.0, "estimated": 0, "price_unknown": 0} | dict.fromkeys(TOKENS, 0))
                a["calls"] += 1
                a["usd"] += r.get("usd") or 0
                a["estimated"] += bool(r.get("estimated"))
                a["price_unknown"] += not r.get("cost_complete", True) and not r.get("estimated")
                for k in TOKENS:
                    a[k] += (r.get("tokens") or {}).get(k) or 0
        return out

    def by_round(self):
        """Per round: USD of each agent, as meta, problem and algorithm, and the cluster's core hours."""
        out = {}
        for r in read_jsonl(self.ledger):
            t = out.setdefault(r["round"], {"meta": 0.0, "problem": 0.0, "algorithm": 0.0, "core_hours": 0.0})
            if r["kind"] == "agent":
                who = next((k for k in ("meta", "problem", "algorithm") if k in r["name"]), None)
                if who:
                    t[who] += r.get("usd") or 0
            else:
                t["core_hours"] += r.get("core_hours") or 0
        return out

    def _round_dir(self, t):
        return self.archive / f"round_{t:05d}"

    def open_call(self, t, name):
        """A directory for the prompts and the transcript of one agent call."""
        with self.lock:
            root = self._round_dir(t)
            root.mkdir(parents=True, exist_ok=True)
            d = root / f"{1 + sum(p.is_dir() for p in root.iterdir()):02d}_{name}"
            d.mkdir()
        return d

    def close_call(self, t, d, info):
        write(d / "result.json", json.dumps(info, indent=1, ensure_ascii=False))
        self.charge(round=t, kind="agent", name=d.name, **info)

    def open_job(self, t, kind, key, bundle):
        """Registers a cluster job before it starts."""
        with self.lock:
            same = len(list(self._round_dir(t).glob(f"{key}*.json")))             # an undone attempt used the same key
            p = self._round_dir(t) / (f"{key}_{same + 1}.json" if same else f"{key}.json")
            write(p, json.dumps({"kind": kind, "bundle": bundle, "result": None}))
        return p

    def close_job(self, t, p, result, **info):
        d = json.loads(p.read_text(encoding="utf-8"))
        write(p, json.dumps(d | {"result": result or info}))
        self.charge(round=t, kind=d["kind"], name=p.stem, **info)

    def _close_interrupted(self):
        for d in self.archive.glob("round_*/*_*/"):
            if not (d / "result.json").exists():
                _, tokens, models, messages = read_transcript(d / "transcript.jsonl") if (d / "transcript.jsonl").exists() else (0, {}, [], [])
                usd = price(messages, self.settings()["agents"].get("prices") or {})
                self.close_call(int(d.parent.name[6:]), d, {"status": "interrupted", "usd": usd or 0.0, "estimated": usd is not None,
                                                            "tokens": tokens, "models": models, "cost_complete": False})
        for p in self.archive.glob("round_*/*.json"):
            if json.loads(p.read_text(encoding="utf-8"))["result"] is None:
                self.close_job(int(p.parent.name[6:]), p, None, status="interrupted", cost_complete=False)

    def pack(self, before):
        """Compress the archive of every round that is over. What fails now is done after the next round."""
        try:
            self._pack(before)
        except OSError as e:
            log.warning("archive not packed yet: %s", e)

    def _pack(self, before):
        for d in self.archive.glob("trash_*"):
            shutil.rmtree(d, ignore_errors=True)
        for d in [d for d in self.archive.glob("round_*") if d.is_dir() and int(d.name[6:]) < before]:
            tmp = d.with_name(d.name + ".tmp")
            with tarfile.open(tmp, "w:gz") as tar:
                tar.add(d, arcname=d.name)
            tmp.replace(d.with_name(d.name + ".tar.gz"))
            trash = d.replace(d.with_name(d.name.replace("round", "trash")))     # never pack a half-deleted directory
            shutil.rmtree(trash, ignore_errors=True)
