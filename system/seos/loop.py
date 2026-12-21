"""The round: plan -> write -> admit -> match -> reflect (plan v5, reports/框架修改方案v5.md).

plan     The Meta-Agent reads the dashboard and plans: focus types, opponents, revisit, new type, states, requests. Code
         checks the plan and sends it back once with what is wrong.
write    Both sides write, at once, one entry for each type of the round (the focus types and the revisit), the problem
         side one more if it is to define a new type. Each side sees its opponents in each type and the results of its
         entries there, per instance.
admit    Checks and one repair; the entries are entered, and each new problem gets its fixed instances. The long references
         of its instances are computed on the cluster in the background, while the rounds go on.
match    In each type of the round, the new entries of both sides against the opponents the Meta-Agent named, the newest
         and the strongest entries of the other side and a sample of older ones, on fixed instances of the score pool.
reflect  Each side whose entries played reflects on the results and consolidates its kb/, in one call.

Scores are regrets against the best solution known for each instance (references.py). Each stage reads the state and the
files, changes them, and ends with a commit. If a stage is interrupted, or the cluster or the model service is away, the
run returns to the last commit and repeats that stage only.
"""
import concurrent.futures as cf
import dataclasses
import hashlib
import itertools
import json
import logging
import pathlib
import random
import secrets
import time
import uuid

from . import dashboard, export, governance, ids, kb, lint, outbox, references, skills, tasks, views
from .agents import AgentsUnavailable
from .catalogue import Catalogue
from .classes import REGISTRY
from .files import empty_dir, now, read_json, write, write_yaml
from .governance import items
from .library import CODE_FILE, OTHER, SIDES, SOLVER, Library, code_hash
from .transport import ClusterUnavailable, JobFailed
from .trial import SEED_BELOW, BenchDesk, TrialDesk

log = logging.getLogger("seos")
FORMAT = 7                      # of the state; a run of another format cannot be continued
STAGES = ("plan", "write", "admit", "play", "reflect")
AGENTS = ("meta", *SIDES)       # each in its own folder, with its own conversation
SESSIONS = "sessions"           # in the run's folder: the conversations as of the last commit
REFERENCE_RESULTS = "references"  # in the run's folder: the rows of finished reference jobs, taken into world/ by collect
RETRY_AGENT_S = 30
LEAST_JOB_S = 100
CLUSTER_FAULT = {"NODE_FAIL", "PREEMPTED", "BOOT_FAIL"}   # a job ending so is the node's fault, never its entries': the stage
                                                         # waits and runs again. Any other end counts towards NoScores
FEEDBACK_ROUNDS = 3             # a side's feedback in a type shows the runs of its entries in the last rounds it played there


def entry_bundle(lib, types, entry_id, reference_time):
    """What the worker needs of an entry. reference_time(type): of the reference solver, where it can be set."""
    cls = ids.class_of(entry_id)
    b = {"class": cls, "code": lib.code(entry_id)}
    if cls not in REGISTRY:
        b["type"] = types.spec(cls)
    if lib.side == "problem":
        b |= {"tier": lib.cards[entry_id]["tier"], "solver": lib.solver(entry_id)}
        if types.adjustable(cls):
            b["reference_time"] = reference_time(cls)
    return b


def draft_bundle(side, x, types, reference_time, sample=None):
    """What the worker needs of a draft that passed the local checks. sample: the code of a generator of the type, which
    the check of an algorithm of a type the problem side defined needs."""
    card, files = x["card"], x["files"]
    cls = card["class"]
    code, solver = lint.draft_code(side, x)
    b = {"class": cls, "code": code}
    if side == "problem":
        b |= {"tier": card["tier"], "solver": solver}
        if "type" in card:
            return b | {"type": {"rules": files["rules.py"], **{k: card["type"][k] for k in ("seconds", "objective")}}, "simple": files["simple.py"]}
        if types.adjustable(cls):                                # trials meet the reference the match uses
            b["reference_time"] = reference_time(cls)
    elif sample:
        b["sample"] = sample
    return b if cls in REGISTRY else b | {"type": types.spec(cls)}


class NoScores(Exception):
    """Several rounds in a row without a single score: something is broken, so stop spending."""


def newest(cards_by_side, limit):
    """IDs of the latest entries, taken from both sides in turn."""
    sides = [sorted(cards, key=lambda c: c["id"].split("-")[3], reverse=True) for cards in cards_by_side]
    mixed = [c["id"] for pair in itertools.zip_longest(*sides) for c in pair if c]
    return mixed[:limit]


def uses_of(card):
    """The knowledge a card.yaml declares under uses: up to 30 short strings."""
    x = card.get("uses") if isinstance(card, dict) else None
    return [" ".join(u.split())[:120] for u in x if isinstance(u, str) and u.strip()][:30] if isinstance(x, list) else []


class ReferenceJobs:
    """Reference jobs on the cluster, with their core hours in the ledger. They are not hurried: one may wait in the queue
    for references.queue_hours."""

    def __init__(self, system):
        self.sys = system

    def submit(self, job, bundle, limit, cores):
        s = self.sys
        handle = s.transport.submit(job, bundle, limit, cores)
        return {"name": job, "transport": handle, "round": s.state["round"] if s.state else 0, "start": time.time(),
                "stop": time.time() + limit + 3600 * s.cfg["references"]["queue_hours"]}

    def wait(self, h):
        info = {"status": "crashed", "cost_complete": False}
        try:
            res = self.sys.transport.wait(h["transport"], h["stop"])
            info = {"status": "ok", "job": res.get("job"), "node": res["node"], "cores": res["cores"],
                    "core_hours": res["cores"] * res["job_s"] / 3600, "busy_core_hours": res["busy_core_s"] / 3600}
            return res
        except (ClusterUnavailable, JobFailed) as e:
            info = {"status": type(e).__name__, "job": e.job, "error": str(e)[-500:], "cost_complete": e.job is None}
            raise
        finally:
            self.sys.store.charge(round=h["round"], kind="reference", name=h["name"],
                                  seconds=round(time.time() - h["start"], 1), **info)


class System:
    def __init__(self, store, agents, transport):
        self.store, self.agents, self.transport = store, agents, transport
        self.cfg = store.settings()
        self.background = references.Background(ReferenceJobs(self), store.path / REFERENCE_RESULTS, self.cfg)
        self.load()
        self.background.resume()

    def load(self):
        """Everything in memory comes from world/, so this also follows a restore."""
        w = self.store.world
        self.meta = w / "meta"
        self.side = {s: w / f"{s}_side" for s in SIDES}
        self.lib = {s: Library(self.side[s] / "library", s) for s in SIDES}
        self.types = Catalogue(self.lib["problem"].root)
        self.book = references.Book(self.store.system / "references")
        self.state, self.rows = self.store.load_state(), self.store.read("results")
        self.holdout = self.store.read("holdout")                # runs on held-out instances: never in any feedback
        self._ended = []                                          # conversations to remove once the stage is committed
        if self.state and self.agents.label_of(self.store.path / SESSIONS) == self._label():
            self.agents.put_back(self._sessions(), self.store.path / SESSIONS)   # as they were at the last commit

    # ---------- life of a run ----------
    def seed(self, seeds_dir):
        """Fill both libraries. Round 0 plays the seeds against each other, so it starts at the match."""
        for side in SIDES:
            for d in sorted((pathlib.Path(seeds_dir) / f"{side}s").iterdir()):
                draft = outbox.read_draft(side, d)
                errors = lint.check_draft(side, draft, self.lib[side], self.types)
                if errors:
                    raise ValueError(f"seed {d.name}: {errors}")
                self._enter(side, draft | {"mode": "seed", "parent": None, "checks": {}}, 0)
            self.lib[side].rebuild_index()
        plan = {"focus": sorted(REGISTRY), "focus_reasons": {}, "revisit": None, "opponents": {}, "new_type": False, "states": [],
                "requests": {s: [] for s in SIDES}, "reasons": "the seeds play each other"}
        self.state = self._new_round(0) | {
            "format": FORMAT, "stage": "play", "plan": plan,
            "type_states": {c: "open" for c in REGISTRY},
            "rosters": {s: sorted(self.lib[s].cards) for s in SIDES},
            "messages": {s: "" for s in SIDES},                  # from each side to the Meta-Agent
            "replies": {s: [] for s in SIDES},
            "feedback": {s: {"not_accepted": []} for s in SIDES}, "rounds_without_scores": 0,
            "kb_seen": {},                                       # per agent, its kb/ {path: [bytes, digest]} when its last round began
            "kb_used": {s: {} for s in SIDES},                   # per side, {path in kb/: last round it was read, imported, called up or changed}
            "last_revisit": 0, "elapsed_s": 0.0,
            "conversations": {who: self._conversation() for who in AGENTS},
            "judged": [i for s in SIDES for i in self.lib[s].cards]}             # seeds are ours
        self.store.save_state(self.state)
        self.store.commit("seeded")
        self._keep_sessions()

    @staticmethod
    def _new_round(t):
        return {"round": t, "stage": "plan", "used_s": 0.0, "record": {"round": t, "started": now(), "seconds": {}, "agents": {}}}

    def step(self):
        """Run the next stage and commit it."""
        s = self.state
        t, stage, start = s["round"], s["stage"], time.time()
        self.deadline = start - s["used_s"] + self.cfg["round_minutes"] * 60       # pauses between stages do not count
        if stage != "reflect":
            self.deadline -= self.cfg["minutes"]["reflect"] * 60
        self._references()
        {"plan": self._plan, "write": self._write, "admit": self._admit, "play": self._play, "reflect": self._reflect}[stage]()
        took = time.time() - start
        s["record"]["seconds"][stage] = round(took, 1)
        s["used_s"] += took
        s["elapsed_s"] += took
        tags = []
        round_s = sum(s["record"]["seconds"].values())
        if stage == STAGES[-1]:
            tags = self._close_round()
        else:
            s["stage"] = STAGES[STAGES.index(stage) + 1]
        self.store.save_state(s)
        self.store.commit(f"round {t}: {stage}", tags)
        self._keep_sessions()
        for session in self._ended:
            self.agents.forget(session)
        self._ended = []
        if stage == STAGES[-1]:
            self.store.pack(before=t + 1)
        log.info("round %d: %s done in %.1f min", t, stage, took / 60)
        paid = self.store.costs(t) if stage == STAGES[-1] else {}
        if paid:
            log.info("round %d: %.1f min, $%.2f (%s); the run so far $%.2f in %.1f hours", t, round_s / 60,
                     sum(a["usd"] for a in paid.values()), ", ".join(f"{name} {a['usd']:.2f}" for name, a in paid.items()),
                     self.store.spent()["usd"], s["elapsed_s"] / 3600)

    def _close_round(self):
        """Evidence, indexes and records of a finished round; returns the tag for its commit."""
        s, t = self.state, self.state["round"]
        self.store.record("rounds", t, [s["record"] | {k: s[k] for k in ("plan", "rosters", "replies")}])
        rows = self.regrets([r for r in self.rows if self.legitimate(r)])
        for side in SIDES:
            self.lib[side].set_evidence(views.evidence(rows, side, OTHER[side]))
            self.lib[side].rebuild_index()
        s |= self._new_round(t + 1)
        return [f"round-{t:05d}"]

    # ---------- references ----------
    def _references(self):
        """Takes in the reference jobs that have finished, runs the checks they complete, and starts the jobs still missing."""
        t = self.state["round"]
        touched = self.background.collect(self.book, t)
        for p in sorted(touched):
            if self.lib["problem"].playable(p):
                self._checks(p)
        for p in self.book.problems():
            if self.lib["problem"].playable(p):
                tasks_ = self.book.pending(p, self.cfg, has_solver=bool(self.lib["problem"].solver(p)))
                self.background.submit(p, self.bundle("problem", p), tasks_, f"r{t:05d}-{p}-{len(self.book.get(p)['jobs'])}")

    def _checks(self, p):
        """The interval check once a problem's references are in, and the headroom check against the algorithms that were
        there before it, on what is known now."""
        self.book.interval(p, self.cfg, has_solver=bool(self.lib["problem"].solver(p)))
        born = self.lib["problem"].cards[p]["round"]
        alg = self.lib["algorithm"].cards
        older = [r for r in self.rows if r["problem"] == p and r.get("pool_key") and r["algorithm"] in alg
                 and alg[r["algorithm"]]["status"] != "rejected"
                 and (alg[r["algorithm"]]["round"] < born or alg[r["algorithm"]]["mode"] == "seed")]
        if older:
            references.headroom(self.book, p, older, self.cfg)

    def regrets(self, rows):
        """Rows on fixed instances, each with its regret against the best known now."""
        return references.with_regret(self.book, [r for r in rows if r.get("pool_key")])

    # ---------- shared ----------
    def _enter(self, side, x, rnd):
        """A checked draft becomes an entry. If it defines a type, the simple method that comes with it is the type's first
        algorithm: what the type starts from, as the seeds are for the first types. A problem gets its fixed instances."""
        card, files = x["card"], x["files"]
        if "type" in card and side == "problem":
            cls = card["class"]
            self.types.add(cls, card["type"], files["statement.md"], files["rules.py"], rnd)
            readme = (f"# The first algorithm for {cls}\n\n## Idea\nThe simple method that came with the problem type: where the "
                      "type starts from.\n\n## Works well on\nNothing in particular.\n\n## Weaknesses\nWhatever the type is about.\n\n## Usage\nAs it is.\n")
            first = self.lib["algorithm"].add({"name": "simple-method", "class": cls, "summary": "Simple method that came with the type"},
                                              files["simple.py"], readme, rnd, "seed", None, {})
            if self.state:
                self.state["judged"].append(first)               # judged together with the type
                self.state["type_states"][cls] = "open"
        entry_id = self.lib[side].add(card, files[CODE_FILE[side]], x["readme"], rnd, x["mode"], x["parent"], x["checks"],
                                      files.get(SOLVER), x.get("modules"))
        declared = uses_of(card)
        if declared:
            self.lib[side]._save(self.lib[side].cards[entry_id] | {"uses": declared})
        if side == "problem":
            self.book.add(entry_id, rnd, self.cfg["references"]["pools"])
        return entry_id

    def bundle(self, side, entry_id):
        return entry_bundle(self.lib[side], self.types, entry_id, self.reference_time)

    def reference_time(self, cls):
        """Of the problem side's solver in its trials of drafts, as a multiple of the algorithms' time."""
        return self.cfg["reference_time"][0]

    def newest(self, side, cls, before=None):
        """The newest entry of a type that may play, of a round before `before` if given."""
        return max((i for i, c in self.lib[side].cards.items() if c["class"] == cls and self.lib[side].playable(i)
                    and (before is None or c["round"] < before)), default=None)

    def latest(self, side, classes):
        return [i for c in classes for i in [self.newest(side, c)] if i]

    def _seeds(self, side, cls):
        return sorted(i for i, c in self.lib[side].cards.items() if c["mode"] == "seed" and c["class"] == cls and self.lib[side].playable(i))

    def legitimate(self, row):
        return self.lib["problem"].playable(row["problem"]) and self.lib["algorithm"].playable(row["algorithm"])

    def _lib_of(self, entry_id):
        return self.lib["problem" if entry_id.startswith("PRB") else "algorithm"]

    def open_types(self):
        return [c for c, x in self.state["type_states"].items() if x == "open"]

    def round_types(self):
        """The types both sides write for in this round: the focus types and the revisit."""
        p = self.state["plan"]
        return [c for c in [*p["focus"], *([p["revisit"]] if p.get("revisit") else [])] if self.state["type_states"].get(c) != "closed"]

    def sign(self, cls):
        """-1 where a type is maximised: objectives are minimised inside the league and shown as the statement defines them."""
        return -1 if cls in self.types.own and self.types.own[cls]["objective"] == "maximize" else 1

    def entries(self):
        return dashboard.entries_of(self.lib, self.book)

    def scored(self):
        """All rows that count, each with its regret, as the dashboard sees them."""
        entries = self.entries()
        return dashboard.scored(self.rows, entries, dashboard.known_best(self.rows, entries, self.book.best_by_hash()))

    # ---------- the agents' conversations ----------
    @staticmethod
    def _conversation(heir=False):
        return {"id": str(uuid.uuid4()), "context": 0, "window": 0, "heir": heir}

    def _home(self, who):
        return self.meta if who == "meta" else self.side[who]

    def _who(self, cwd):
        return next(who for who in AGENTS if pathlib.Path(cwd).resolve() == self._home(who).resolve())

    def _session(self, cwd):
        """The conversation of the agent working in cwd; a fork of the run, elsewhere, has other ones."""
        c = self.state["conversations"][self._who(cwd)]
        return str(uuid.uuid5(uuid.UUID(c["id"]), str(pathlib.Path(cwd).resolve())))

    def _sessions(self):
        return [self._session(self._home(who)) for who in AGENTS]

    def _label(self):
        return f"round {self.state['round']}: {self.state['stage']}"

    def _keep_sessions(self):
        """After each commit: the conversations as they are, so that a restore can bring them back with world/."""
        self.agents.keep(self._sessions(), self.store.path / SESSIONS, self._label())

    def _due(self, who):
        """(context, limit) if the agent's conversation goes on and has reached its limit: it hands over in this round."""
        c, role = self.state["conversations"][who], "meta" if who == "meta" else f"{who}_generator"
        limit = self.cfg["agents"][role]["handover_tokens"]
        if c["context"] >= limit and self.agents.has_session(self._session(self._home(who))):
            return c["context"], limit
        return None

    def _renew(self, who, heir):
        """The agent's next call starts a new conversation; the old one is removed once the stage is committed.
        heir: the old one handed over in kb/handover.md."""
        self._ended.append(self._session(self._home(who)))
        self.state["conversations"][who] = self._conversation(heir)
        if heir:
            self.state["record"].setdefault("handovers", []).append(who)

    def call(self, role, cwd, task, until, name=None, **options):
        """One agent call with its prompts, transcript and cost on record. Later calls of the same agent in a round
        continue its conversation. No answer: it is tried again, and once more if the service answers a simple
        question. If it still fails, the fault lies in this call, not in the service: it counts as cut short, and the
        round goes on."""
        t, name = self.state["round"], name or role
        for attempt in (1, 2, 3):
            d, session, c = self.store.open_call(t, name), self._session(cwd), self.state["conversations"][self._who(cwd)]
            res = self.agents.call(role, cwd, task, d, max(30, until - time.time()), session=session,
                                   context=c["context"] if self.agents.has_session(session) else 0,
                                   skills=pathlib.Path(cwd) / "kb" / "skills", **options)
            if res.context:                                  # a call cut short knows no window: the last one stays
                c["context"], c["window"] = res.context, res.window or c["window"]
            info = {"status": res.status, "seconds": res.seconds, "usd": res.usd, "estimated": res.estimated, "tokens": res.tokens,
                    "models": res.models, "cost_complete": res.cost_complete, "context": res.context, "error": res.error}
            self.store.close_call(t, d, info)
            log.info("%s: %s, %.0f s, $%.3f %s", name, res.status, res.seconds, res.usd, res.error)
            if res.status != "unavailable":
                self.state["record"]["agents"][name] = {k: info[k] for k in ("status", "seconds", "usd")}
                if role != "meta":
                    self._note_use(cwd, res.read, d)
                return res
            if attempt == 3 or until - time.time() < 120 + RETRY_AGENT_S:
                break
            if attempt == 2:
                self.check_service()
            time.sleep(RETRY_AGENT_S)
        self.check_service()
        self.state["record"]["agents"][name] = {"status": "cut", "seconds": res.seconds, "usd": res.usd, "error": res.error}
        res.status = "cut"
        return res

    def check_service(self):
        """Raises AgentsUnavailable unless the model answers a simple question."""
        t = self.state["round"]
        d = self.store.open_call(t, "service_check")
        res = self.agents.call("meta", d, "Reply with the single word: ready", d, 60, writable=(), system="Answer briefly.")
        self.store.close_call(t, d, dataclasses.asdict(res))
        if res.status != "ok":
            raise AgentsUnavailable(res.error)

    def job(self, kind, key, bundle, limit, **options):
        """One cluster job with its core hours on record. A match or check that breaks down is tried twice."""
        t = self.state["round"]
        for attempt in (1, 2):
            bundle = bundle | {"deadline_s": limit}
            start, res, info = time.time(), None, {"status": "crashed", "cost_complete": False}
            record = self.store.open_job(t, kind, key, bundle)
            try:
                res = self.transport.run(key, bundle, limit, **options)
                info = {"status": "ok", "job": res.get("job"), "node": res["node"], "cores": res["cores"],
                        "core_hours": res["cores"] * res["job_s"] / 3600, "busy_core_hours": res["busy_core_s"] / 3600}
                return res
            except (ClusterUnavailable, JobFailed) as e:
                info = {"status": type(e).__name__, "job": e.job, "error": str(e)[-500:], "cost_complete": e.job is None}
                log.warning("%s: %s", key, info["error"])
                limit = min(limit, self.deadline - time.time() - 60)             # what is left for the second attempt
                if isinstance(e, ClusterUnavailable) or kind in ("trial", "bench"):
                    raise
                if attempt == 2 or limit < LEAST_JOB_S:
                    if e.state in CLUSTER_FAULT:     # the node's fault, not the entries': the stage is done again later
                        raise ClusterUnavailable(f"{key}: {e}") from e
                    raise
            finally:
                self.store.close_job(t, record, res, seconds=round(time.time() - start, 1), **info)


    def _space_before(self, who, root):
        """Before an agent's round: (its kb/ as it is, (files, bytes), what changed in it since its last round, why
        skills of it are not loaded)."""
        notes, files = kb.tidy(root / "kb"), kb.snapshot(root / "kb")
        now, seen = {k: [len(v), hashlib.sha1(v).hexdigest()[:12]] for k, v in files.items()}, self.state["kb_seen"].get(who)
        self.state["kb_seen"][who] = now
        return files, notes, kb.changes(seen, now) if seen is not None else [], skills.read(root / "kb" / "skills")[1]

    def _space_after(self, root, before):
        kb.tidy(root / "kb")
        kb.keep_lost(root / "kb", before, root / "attic")
        who = self._who(root)
        if who in SIDES:                                     # what it changed, it used
            after = kb.snapshot(root / "kb")
            kb.used([p for p, v in after.items() if before.get(p) != v], root / "kb", self.state["round"], self.state["kb_used"][who])

    def _note_use(self, cwd, read, log_dir):
        """What a side's call read of its kb/ and which of its skills it called up."""
        who = self._who(cwd)
        root, usage = pathlib.Path(cwd) / "kb", self.state["kb_used"][who]
        kb.used(read, root, self.state["round"], usage)
        called = export.skills_called(pathlib.Path(log_dir) / "transcript.jsonl")
        kb.used([f"skills/{n.split(':')[-1]}/SKILL.md" for n in called], root, self.state["round"], usage)
        self.state["record"].setdefault("skills_called", {}).setdefault(who, []).extend(called)
        self.state["record"].setdefault("kb_read", {}).setdefault(who, []).extend(
            sorted({p for p in read if str(p).startswith(str(root.resolve())) or str(p).startswith("kb/")}))

    def _health(self, side, moved=()):
        root = self.side[side] / "kb"
        return kb.health(root, self.state["kb_used"][side], self.state["round"], self.cfg, moved, skills.read(root / "skills")[1])

    def _show_types(self, inbox, own):
        write(inbox / "types.csv", views.types(self.types, self.lib, self.state["type_states"]))
        self.types.export(inbox / "types", own)

    # ---------- stage 1: the Meta-Agent plans ----------
    def league(self):
        """What check_plan needs to know of the league."""
        states = self.state["type_states"]
        entries = {side: {} for side in SIDES}
        for side in SIDES:
            for i, c in self.lib[side].cards.items():
                if self.lib[side].playable(i) and c["class"] in states:
                    entries[side].setdefault(c["class"], []).append(i)
        return {"states": dict(states), "entries": entries,
                "newest": {side: {c: max(v) for c, v in entries[side].items()} for side in SIDES}}

    def _dashboard(self, inbox):
        """The tables the Meta-Agent plans from, and the reminders."""
        records = self.store.read("rounds")
        cat, states = self.types, self.state["type_states"]
        born = {c: 0 for c in REGISTRY} | {c: v["round"] for c, v in cat.own.items()}
        tables, reminders = dashboard.build(self.rows, records, self.entries(), born, states, extra_best=self.book.best_by_hash(),
                                            holdout=self.holdout, h=self.cfg["references"]["headroom"]) \
            if records else ({}, [])
        since = self.state["round"] - self.state["last_revisit"]
        if since >= self.cfg["governance"]["revisit_every"] and "plateau" in states.values():
            reminders.append(f"no type in plateau has been revisited for {since} rounds")
        for name, text in tables.items():
            write(inbox / "dashboard" / ("matrices" if name.startswith("matrix_") else "") / f"{name.removeprefix('matrix_')}.csv", text)
        status = [{"type": c, "state": x} for c, x in sorted(states.items())]
        write(inbox / "dashboard" / "states.csv", views.table(["type", "state"], status))
        checks = [{"problem": p, **{f"{k}_{x}": v for k, c in (self.book.get(p) or {}).get("checks", {}).items() for x, v in c.items()
                                     if x != "strongest"}, "references_complete": self.book.complete(p)} for p in self.book.problems()]
        write(inbox / "dashboard" / "checks.csv", views.table(
            ["problem", "references_complete", "interval_gain", "interval_passed", "interval_reason", "headroom_headroom",
             "headroom_passed", "headroom_reason"], checks))
        write(inbox / "dashboard" / "reminders.md", "".join(f"- {r}\n" for r in reminders) or "No reminders.\n")
        return reminders

    def _plan(self):
        s, t, inbox, out = self.state, self.state["round"], self.meta / "inbox", self.meta / "outbox"
        empty_dir(inbox)
        empty_dir(out)
        reminders = self._dashboard(inbox)
        for side in SIDES:
            write(inbox / "health" / f"{side}.md", self._health(side))
            write(inbox / f"from_{side}_side.md", s["messages"][side] or "No message.\n")
        write_yaml(inbox / "replies.yaml", s["replies"])
        write(inbox / "last_plan.json", json.dumps(s["plan"], indent=1))
        before, notes, changed, refused = self._space_before("meta", self.meta)
        judged, has_played = set(s["judged"]), {r[side] for r in self.rows for side in SIDES}
        to_judge = newest([[c for i, c in self.lib[side].cards.items() if i in has_played - judged] for side in SIDES], self.cfg["judge_at_once"])
        minutes = self.cfg["minutes"]["meta"]
        end = time.time() + minutes * 60
        resumed, handover = self.agents.has_session(self._session(self.meta)), self._due("meta")
        league = self.league()
        task = tasks.meta(t, self.cfg, {side: self.lib[side].root.as_posix() for side in SIDES},
                          [f"{i} (defines the type {ids.class_of(i)})" if self._defines(i) else i for i in to_judge],
                          {"n_open": len(self.open_types()), "since_revisit": t - s["last_revisit"]}, minutes,
                          (notes, changed, refused), resumed=resumed, handover=bool(handover), heir=s["conversations"]["meta"]["heir"])
        options = {"readable": [self.lib[side].root for side in SIDES]}
        self.call("meta", self.meta, task, end, **options)
        missing = self._left_undone(out, to_judge)
        if missing and end - time.time() > 60:                   # once; what is missing then waits for the next round
            again = tasks.unfinished(missing, (end - time.time()) / 60)
            if not self.agents.has_session(self._session(self.meta)):        # the first call never got going
                again += "\nThis was the task:\n\n" + task
            self.call("meta", self.meta, again, end, name="meta_again", **options)
        answer = read_json(out / "plan.json", {})
        errors, plan = governance.check_plan(answer, league, self.cfg, s["plan"])
        first_errors = errors
        if errors:                                               # sent back once
            until = time.time() + self.cfg["minutes"]["plan_again"] * 60
            self.call("meta", self.meta, tasks.plan_back(errors, self.cfg["minutes"]["plan_again"]), until, name="meta_plan_back", **options)
            answer = read_json(out / "plan.json", {})
            errors, plan = governance.check_plan(answer, league, self.cfg, s["plan"])
        if handover:                                             # the next round starts a new conversation
            self._renew("meta", heir=True)
        self._space_after(self.meta, before)

        answer = answer if isinstance(answer, dict) else {}
        verdicts, open_to_verdict = [], {*to_judge, *self.lib["problem"].cards, *self.lib["algorithm"].cards}   # any entry, judged again
        for v in items(answer, "verdicts"):
            v = v if isinstance(v, dict) else {}
            entry_id, fair, reason = str(v.get("id")), v.get("legitimate"), str(v.get("reason") or "")[:600]
            if entry_id in self.types.own and entry_id in self.types.open() and fair is False and reason:
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                self._close_type(entry_id, reason)
                continue
            if entry_id in open_to_verdict and isinstance(fair, bool) and reason:
                open_to_verdict.remove(entry_id)
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                if fair != self._lib_of(entry_id).playable(entry_id) and ids.class_of(entry_id) in self.types.open():
                    self._lib_of(entry_id).update(entry_id, f"league: {tasks.as_league(reason)}", status="active" if fair else "rejected")
                    if not fair and entry_id in self.lib["algorithm"].cards:      # its solutions no longer set the bar
                        for p in self.book.drop({entry_id}):
                            self._checks(p)
        s["judged"] = sorted({*s["judged"], *(v["id"] for v in verdicts if v["id"] not in self.types.own)})
        for change in plan["states"]:
            if s["type_states"].get(change["type"]) != "closed":     # a verdict may have closed it meanwhile
                s["type_states"][change["type"]] = change["to"]
                if change["to"] == "closed" and change["type"] in self.types.own:
                    self.types.close(change["type"], tasks.as_league(change["evidence"]))
        plan["focus"] = [c for c in plan["focus"] if s["type_states"].get(c) == "open"]
        if plan["revisit"]:
            s["last_revisit"] = t
        for side in SIDES:
            self.lib[side].rebuild_index()
        s["plan"] = plan
        s["record"] |= {"reasons": plan["reasons"] or "no usable plan was received", "verdicts": verdicts,
                        "plan_errors": first_errors, "plan_errors_after_return": errors if first_errors else [],
                        "reminders": reminders}

    def _defines(self, entry_id):
        cls = ids.class_of(entry_id)
        return entry_id.startswith("PRB") and cls in self.types.own and entry_id == min(
            i for i in self.lib["problem"].cards if ids.class_of(i) == cls)

    def _close_type(self, cls, reason):
        """Faulty rules cannot be mended, because earlier scores rest on them. Nothing of the type plays any more."""
        reason = tasks.as_league(reason)                         # the sides read it in their libraries and in lint errors
        self.types.close(cls, reason)
        self.state["type_states"][cls] = "closed"
        for side in SIDES:
            for i in [i for i in self.lib[side].cards if ids.class_of(i) == cls and self.lib[side].playable(i)]:
                self.lib[side].update(i, f"type closed: {reason}", status="rejected")

    def _left_undone(self, out, to_judge):
        """The duties code can check: a plan and the verdicts."""
        answer = read_json(out / "plan.json")
        if not isinstance(answer, dict):
            return ["a readable outbox/plan.json"]
        named = {str(x.get("id")) for x in items(answer, "verdicts") if isinstance(x, dict)}
        unjudged = [i for i in to_judge if i not in named]
        return [f"verdicts on {', '.join(unjudged)}"] if unjudged else []

    # ---------- stage 2: both generators write ----------
    def opponents(self, side, cls):
        """The entries of the other side that a side's new entry in a type must face: those the Meta-Agent named, and the other
        side's newest of the type."""
        other = OTHER[side]
        named = self.state["plan"]["opponents"].get(cls, {}).get(other, [])
        return list(dict.fromkeys([*(i for i in named if self.lib[other].playable(i)), *([self.newest(other, cls)] if self.newest(other, cls) else [])]))

    def _write(self):
        s, keep = self.state, (self.cfg["minutes"]["match"] + self.cfg["minutes"]["repair"]) * 60
        end = min(time.time() + self.cfg["minutes"]["write"] * 60, self.deadline - keep)
        s["record"]["trials"], s["record"]["trials_ran_out"] = {}, {}
        for side in SIDES:                                       # last round's outbox must not be fielded again
            empty_dir(self.side[side] / "outbox")
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._generate, side, end) for side in SIDES]:
                job.result()

    def _generate(self, side, end):
        s, d, opp, t = self.state, self.side[side], OTHER[side], self.state["round"]
        empty_dir(d / "inbox")
        kinds = self.round_types()
        opponents = []
        scored = self.scored()
        entries = self.entries()
        for c in kinds:
            for i in self.opponents(side, c):                    # each side sees the other's code, but no solver.py
                self.lib[opp].export(i, d / "inbox" / "opponents" / c)
                opponents.append(i)
            mine = [r for r in self.regrets(self.rows) if r[side] in self.lib[side].cards and ids.class_of(r["problem"]) == c]
            last = sorted({r["round"] for r in mine})[-FEEDBACK_ROUNDS:]
            write(d / "inbox" / "feedback" / f"{c}.csv", views.per_instance([r for r in mine if r["round"] in last], side, self.book, self.sign(c)))
            write(d / "inbox" / "matrices" / f"{c}.csv", dashboard.matrix(scored, entries, c))
        if side == "problem":
            mine = [p for p in self.book.problems() if p in self.lib["problem"].cards and ids.class_of(p) in kinds]
            write(d / "inbox" / "feedback" / "checks.csv", views.table(
                ["problem", "references_complete", "interval_gain", "interval_passed", "interval_reason", "headroom", "headroom_passed",
                 "headroom_reason"],
                [{"problem": p, "references_complete": self.book.complete(p),
                  **{f"interval_{k}": v for k, v in self.book.get(p)["checks"].get("interval", {}).items()},
                  **{("headroom" if k == "headroom" else f"headroom_{k}"): v for k, v in self.book.get(p)["checks"].get("headroom", {}).items()}}
                 for p in mine]))
        self._show_types(d / "inbox", own=side == "algorithm")    # the problem side has the others in its own library
        brief = self.meta / "outbox" / f"to_{side}_side.md"
        write(d / "inbox" / "brief.md", tasks.as_league(brief.read_text(encoding="utf-8", errors="replace")[:8000]) if brief.exists()
              else "No message from the league this round.\n")
        feedback = {k: v for k, v in s["feedback"][side].items() if v} | {
            "illegitimate": [{"id": v["id"], "reason": tasks.as_league(v["reason"])} for v in s["record"].get("verdicts", []) if not v["legitimate"]]}
        if any(feedback.values()):
            write_yaml(d / "inbox" / "feedback.yaml", {k: v for k, v in feedback.items() if v})
        c = s["conversations"][side]
        if c["window"] and c["context"] > 0.8 * c["window"]:     # it should have handed over in a reflection by now
            self._renew(side, heir=False)
        resumed = self.agents.has_session(self._session(d))
        before, notes, changed, refused = self._space_before(side, d)
        desk, bench = TrialDesk(self, side, t, opponents, self.cfg["trial"]["per_round"], end), BenchDesk(self, side, t, end)
        answered = {x["class"] for x in self.lib["algorithm"].cards.values() if x["mode"] != "seed" and x["status"] != "rejected"}
        listed = [(c, self.types.title(c), self.types.structure(c), side == "problem" or c in answered) for c in kinds]
        self.call(f"{side}_generator", d, tasks.generator(side, t, s["plan"], self.cfg, (notes, changed, refused), (end - time.time()) / 60,
                                                          listed, resumed=resumed, heir=s["conversations"][side]["heir"]),
                  end, tool={"trial": desk, "bench": bench})
        self._space_after(d, before)
        s["record"]["trials"][side] = desk.used
        s["record"]["trials_ran_out"][side] = desk.ran_out
        s["record"].setdefault("benches", {})[side] = bench.used

    # ---------- stage 3: checks, one repair, admission ----------
    def _one_to_one(self, side, selected, drafts):
        """Keeps one entry for each type of the round, and for the problem side the definition of a new type if it was asked
        for; the rest is refused. Returns (selected, drafts, problems)."""
        kinds, taken, keep_sel, keep, problems = self.round_types(), set(), [], [], []
        new_type = side == "problem" and self.state["plan"]["new_type"]
        for i in selected:
            c = ids.class_of(i)
            if c in kinds and c not in taken:
                taken.add(c)
                keep_sel.append(i)
            else:
                problems.append(f"{i}: not one of this round's types, or a second entry for {c}")
        for x in drafts:
            card = x["card"] if isinstance(x["card"], dict) else {}
            c = str(card.get("class"))
            if "type" in card and side == "problem":
                if new_type and "new type" not in taken:
                    taken.add("new type")
                    keep.append(x)
                else:
                    problems.append(f"{x['name']}: the league did not ask for a new type this round, or another entry defines one")
            elif c in kinds and c not in taken:
                taken.add(c)
                keep.append(x)
            else:
                problems.append(f"{x['name']}: {c[:20]} is not one of this round's types ({', '.join(kinds)}), or it has an entry already")
        problems += [f"no entry for {c}, one of this round's types" for c in kinds if c not in taken]
        if new_type and "new type" not in taken:
            problems.append("no new type, which the league asked for")
        return keep_sel, keep, problems

    @staticmethod
    def _kind_of(x):
        card = x["card"] if isinstance(x["card"], dict) else {}
        return str(card.get("class")), "type" in card

    def _admit(self):
        s, record = self.state, self.state["record"]
        out = {side: (self.side[side] / "outbox").resolve() for side in SIDES}
        selected, drafts, problems = {}, {}, {}
        for side in SIDES:
            sel, dr, pr = outbox.read_roster(side, out[side], self.lib[side], len(self.round_types()) + 3)
            selected[side], drafts[side], more = self._one_to_one(side, sel, dr)
            problems[side] = pr + more
        passed = {side: {} for side in SIDES}
        failed = record["first_check_failures"] = self._check(1, drafts, passed)
        until = min(time.time() + self.cfg["minutes"]["repair"] * 60, self.deadline - (self.cfg["minutes"]["match"] + 2) * 60)
        if any(failed.values()) and until - time.time() > 60:
            with cf.ThreadPoolExecutor(2) as ex:
                for job in [ex.submit(self.call, f"{side}_generator", self.side[side],
                                      tasks.repair(failed[side], (until - time.time()) / 60), until,
                                      name=f"{side}_generator_repair") for side in SIDES if failed[side]]:
                    job.result()
            again = {side: [x for x in outbox.read_roster(side, out[side], self.lib[side], len(self.round_types()) + 3)[1]
                            if x["name"] in failed[side]] for side in SIDES}
            for side in SIDES:                                   # a repair mends the entry; it does not make another one
                was = {x["name"]: self._kind_of(x) for x in drafts[side]}
                problems[side] += [f"{x['name']}: the repair changed its type, which it may not" for x in again[side] if self._kind_of(x) != was.get(x["name"])]
                again[side] = [x for x in again[side] if self._kind_of(x) == was.get(x["name"])]
            record["second_check_failures"] = self._check(2, again, passed)
        second = record.get("second_check_failures", {side: {} for side in SIDES})

        s["rosters"], s["replies"], s["feedback"], record["library_changes"] = {}, {}, {}, {}
        record["new_entries"], record["new_types"], record["uses"] = {}, [], {}
        for side in SIDES:
            lib, new = self.lib[side], []
            for x in sorted(passed[side].values(), key=lambda x: "type" not in x["card"]):    # a type before its other problems
                if not lib.find_hash(code_hash(*lint.draft_code(side, x))):    # the same may come twice in one round
                    new.append(self._enter(side, x, s["round"]))
                    record["new_types"] += [x["card"]["class"]] if "type" in x["card"] and side == "problem" else []
            changes, refused = outbox.tidy(side, out[side], lib)
            rewritten = {x["id"] for x in changes if x.get("readme")}              # the Meta-Agent judges these once more
            s["judged"] = [i for i in s["judged"] if i not in rewritten]
            s["rosters"][side] = list(dict.fromkeys(selected[side] + new))
            s["messages"][side] = outbox.read_message(out[side])
            s["replies"][side] = outbox.read_replies(out[side], s["plan"]["requests"][side])
            s["feedback"][side] = {"not_accepted": [
                {"entry": n, "errors": second[side].get(n, e), "outcome": "accepted after repair" if n in passed[side] else "not accepted"}
                for n, e in failed[side].items()] + [{"errors": [e], "outcome": "ignored"} for e in problems[side] + refused]}
            record["new_entries"][side], record["library_changes"][side] = new, changes
            record["uses"][side] = {i: self._uses(side, i) for i in new if lib.cards[i]["mode"] != "seed"}
        for side in SIDES:
            self.lib[side].rebuild_index()
        self._references()                                       # the new problems' references start now

    def _uses(self, side, entry_id):
        """What an entry declared under uses, set against what was seen: the kb/ modules it imports, the files of kb/ its
        side read and the skills it called up in this round."""
        card, used = self.lib[side].cards[entry_id], self.state["kb_used"][side]
        imported = sorted({f"{p}" for paths in (card.get("modules") or {}).values() for p in paths})
        kb.used(imported, self.side[side] / "kb", self.state["round"], used)
        seen = {p for p, t in used.items() if t == self.state["round"]}
        names = {pathlib.PurePosixPath(p).stem for p in seen} | {p.split("/")[1] for p in seen if p.startswith("skills/")}
        declared = card.get("uses", [])
        unseen = [u for u in declared if u.strip("/") not in seen and pathlib.PurePosixPath(u).stem not in names and u not in names]
        return {"declared": declared, "imported": imported, "declared_not_seen": unseen,
                "imported_not_declared": [m for m in imported if not any(m in u or pathlib.PurePosixPath(m).stem in u for u in declared)]}

    def _check(self, attempt, drafts, passed):
        """Local checks, then the contract test on the cluster. Fills `passed`, returns the errors of the rest."""
        failed, entries = {side: {} for side in SIDES}, {}
        for side in SIDES:
            defined = outbox.defined_here([*passed[side].values(), *drafts[side]]) if side == "problem" else {}
            for x in drafts[side]:
                definer = outbox.definer_of(x, defined, self.types) if defined else None
                x, checked = outbox.with_type_of(x, definer) if definer else (x, x)
                errors = lint.check_draft(side, checked, self.lib[side], self.types, self.cfg["new_types"])
                if errors:
                    failed[side][x["name"]] = errors
                else:
                    entries[f"{side}/{x['name']}"] = (side, x, checked, definer)
        if not entries:
            return failed
        limit = min(240, max(60, self.deadline - time.time() - self.cfg["minutes"]["match"] * 60))
        bundle = {"mode": "check", "seeds": [secrets.randbelow(SEED_BELOW) for _ in range(2)],
                  "entries": [{"key": k, "side": side} | self._check_bundle(side, checked, definer)
                              for k, (side, _, checked, definer) in entries.items()]}
        try:
            checks = self.job("check", f"r{self.state['round']:05d}c{attempt}", bundle, limit)["checks"]
        except JobFailed:
            checks = {}
        for k, (side, x, _, _) in entries.items():
            r = checks.get(k, {"status": "failed", "error": "the test job broke down while this entry was in it"})
            if r["status"] == "ok":
                passed[side][x["name"]] = x | {"checks": r["info"]}
            else:
                failed[side][x["name"]] = [r["error"]]
        for side, x, _, definer in entries.values():                 # no problem of a type that was not accepted
            if definer and definer["name"] not in passed[side] and x["name"] in passed[side]:
                del passed[side][x["name"]]
                failed[side][x["name"]] = [f"its type {x['card']['class']} is defined in this round by {definer['name']}, "
                                           "which was not accepted"]
        return failed

    def _check_bundle(self, side, x, definer):
        """A problem of a type defined in this round is tested as one of a type that is in: without the simple method, which only
        the problem that defines the type must beat."""
        b = self.draft_bundle(side, x)
        if definer:
            b.pop("simple")
        return b

    def draft_bundle(self, side, x):
        cls, sample = x["card"]["class"], None
        if side == "algorithm" and cls not in REGISTRY:
            sample = self.lib["problem"].code(self.newest("problem", cls) or
                                              next(i for i in self.lib["problem"].cards if ids.class_of(i) == cls))
        return draft_bundle(side, x, self.types, self.reference_time, sample)

    # ---------- stage 4: the match ----------
    def _play(self):
        s, t = self.state, self.state["round"]
        rows = self._match()
        held = [r for r in rows if r["evaluation"] == "holdout"]
        rows = [r for r in rows if r["evaluation"] != "holdout"]
        self.rows += rows
        self.holdout += held
        self.store.record("results", t, rows)
        self.store.record("holdout", t, held)
        self.book.note_runs([r for r in held if r.get("pool_key") and self.legitimate(r)])
        moved = self.book.note_runs([r for r in rows if r.get("pool_key") and self.legitimate(r)])
        s["record"]["best_improved"] = sorted(moved)
        for p in {r["problem"] for r in rows if r["problem"] in s["rosters"]["problem"]}:
            self._checks(p)                                      # on what is known now; again once the references are in
        scored = any(r["status"] in views.SCORED for r in rows)
        if rows or not any(s["rosters"].values()):               # no rows although both sides fielded something: no type in common
            s["rounds_without_scores"] = 0 if scored else s["rounds_without_scores"] + 1
        if s["rounds_without_scores"] >= 3:
            raise NoScores(f"rounds {t - 2} to {t}")

    def strongest(self, cls, scored=None):
        """The algorithm of a type with the lowest mean regret over the problems it played, if it played enough of them."""
        a, _, _ = dashboard.strongest(scored if scored is not None else self.scored(), self.entries(), cls)
        return a if a and self.lib["algorithm"].playable(a) else None

    def pairs(self):
        """{(problem, algorithm): evaluation} of this round. In each type of the round, the new entries of each side meet the
        other side's new entries ("new"), the opponents the Meta-Agent named ("opponent"), the other side's newest and the
        strongest algorithm ("newest", "strongest") and a sample of older entries ("sample"). A type defined this round meets
        its first algorithm ("first")."""
        s, t, plan = self.state, self.state["round"], self.state["plan"]
        if t == 0:                                               # the seeds
            return {(p, a): "seed" for p in s["rosters"]["problem"] for a in s["rosters"]["algorithm"] if ids.class_of(p) == ids.class_of(a)}
        new = {side: [i for i in s["rosters"][side] if self.lib[side].playable(i)] for side in SIDES}
        scored, n = self.scored(), self.cfg["match"]["sample"]
        pairs = {}
        for c in self.round_types():
            mine = {side: [i for i in new[side] if ids.class_of(i) == c] for side in SIDES}
            for side in SIDES:
                other, older = OTHER[side], {}
                named = [i for i in plan["opponents"].get(c, {}).get(other, []) if self.lib[other].playable(i)]
                older |= {i: "opponent" for i in named}
                last = self.newest(other, c, before=t)
                if last:
                    older.setdefault(last, "newest")
                if other == "algorithm" and self.strongest(c, scored):
                    older.setdefault(self.strongest(c, scored), "strongest")
                rest = sorted(i for i, x in self.lib[other].cards.items() if x["class"] == c and x["round"] < t
                              and self.lib[other].playable(i) and i not in older and x["status"] != "retired")
                older |= {i: "sample" for i in random.sample(rest, min(n, len(rest)))}
                for i in mine[side]:
                    for o, ev in [*((o, "new") for o in mine[other]), *older.items()]:
                        p, a = (i, o) if side == "problem" else (o, i)
                        pairs.setdefault((p, a), ev)
        for c in s["record"].get("new_types", []):
            for p in [i for i in new["problem"] if ids.class_of(i) == c]:
                for a in self._seeds("algorithm", c):
                    pairs[p, a] = "first"
        return pairs

    def _match(self):
        t = self.state["round"]
        pairs = self.pairs()
        if not pairs:
            return []
        c = self.cfg["match"]
        n, nh = c["instances"], c["holdout"]
        scored = self.scored()
        keep = set(self.state["rosters"]["algorithm"]) | {self.strongest(x, scored) for x in {ids.class_of(p) for p, _ in pairs}}
        # on held-out instances: the round's new algorithms and each type's strongest, whatever the pair is labelled
        held = lambda: [k for k, ev in pairs.items() if k[1] in keep or ev in ("seed", "first")]
        while len(pairs) * n + len(held()) * nh > c["max_runs"]:  # the sample goes first, then instances, down to 3 and 1
            sample = [k for k, ev in pairs.items() if ev == "sample"]
            if sample:
                del pairs[sample[-1]]
            elif n > 3:
                n -= 1
            elif nh > 1:
                nh -= 1
            else:
                break
        held = held()
        problems = sorted({p for p, _ in pairs})
        instances = {p: [list(x) for x in random.sample(self.book.instances(p, ("score",)), min(n, len(self.book.get(p)["pools"]["score"])))]
                     for p in problems}
        for p in sorted({p for p, _ in held}):                  # always the same ones, so that rounds can be compared
            instances[p] += [list(x) for x in self.book.instances(p, ("holdout",))[:nh]]
        limit = max(120, min(self.cfg["minutes"]["match_longest"] * 60, self.deadline - time.time() - 90))    # 90 s: queue, download
        bundle = {"mode": "league", "pairs": [[ev, p, a, ["score"]] for (p, a), ev in pairs.items()] + [["holdout", p, a, ["holdout"]] for p, a in held],
                  "instances": instances,
                  "problems": {p: self.bundle("problem", p) for p in problems},
                  "algorithms": {a: self.bundle("algorithm", a) for _, a in pairs}}
        try:
            res = self.job("match", f"r{t:05d}m", bundle, limit)
        except JobFailed:
            return [{"round": t, "evaluation": ev, "problem": p, "algorithm": a, "instance": 0, "status": "not_run",
                     "error": "the match job broke down"} for (p, a), ev in pairs.items()]      # nothing of the holdout
        seeds = {(p, k): seed for p, ks in instances.items() for k, seed in ks}
        return [{"round": t, **r, "seed": seeds[r["problem"], r["pool_key"]], "node": res["node"]} for r in res["runs"]]

    # ---------- stage 5: each side reflects and consolidates ----------
    def _reflect(self):
        """Each side whose entries played reflects on the round and consolidates its kb/, in the conversation it wrote them in."""
        s, t = self.state, self.state["round"]
        rows = [r for r in self.rows if r["round"] == t]
        end = min(time.time() + self.cfg["minutes"]["reflect"] * 60, self.deadline)
        sides = [side for side in SIDES if any(r["status"] in views.SCORED for r in rows if r[side] in s["rosters"][side])]
        s["record"]["moved_to_attic"] = {}
        for side in SIDES:                                       # scratch/ is cleaned every round, whoever played
            s["record"]["moved_to_attic"][side] = kb.clean_scratch(self.side[side] / "kb", s["kb_used"][side], t,
                                                                  self.cfg["kb"]["scratch_rounds"], self.side[side] / "attic")
        if t == 0 or end - time.time() < 60:                     # round 0 plays the seeds, which are nobody's work
            return
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._look_back_on, side, rows, end) for side in sides]:
                job.result()

    def _look_back_on(self, side, rows, end):
        s, t, d, other = self.state, self.state["round"], self.side[side], OTHER[side]
        classes = {ids.class_of(i) for i in s["rosters"][side]}
        mine = [r for r in self.regrets(rows) if ids.class_of(r["problem"]) in classes and r[side] in s["rosters"][side]]
        empty_dir(d / "inbox")
        empty_dir(d / "outbox")
        for c in sorted(classes):
            write(d / "inbox" / "results" / f"{c}.csv",
                  views.per_instance([r for r in mine if ids.class_of(r["problem"]) == c], side, self.book, self.sign(c)))
        for i in s["rosters"][other]:
            if ids.class_of(i) in classes:
                self.lib[other].export(i, d / "inbox" / "opponent")
        write(d / "inbox" / "health.md", self._health(side, s["record"]["moved_to_attic"].get(side, [])))
        before, handover = kb.snapshot(d / "kb"), self._due(side)
        self.call(f"{side}_generator", d, tasks.reflect(side, t, (end - time.time()) / 60, bool(handover)), end, name=f"{side}_reflect")
        if handover:
            self._renew(side, heir=True)
        self._space_after(d, before)

