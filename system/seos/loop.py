"""The round: plan -> write -> admit -> play -> reflect.

Each stage reads the state and the files, changes them, and ends with a commit. If a stage is interrupted, or the
cluster or the model service is away, the run returns to the last commit and repeats that stage only.
"""
import concurrent.futures as cf
import dataclasses
import itertools
import logging
import pathlib
import random
import secrets
import time
import uuid

from . import governance, ids, kb, lint, outbox, skills, tasks, views
from .agents import AgentsUnavailable
from .catalogue import Catalogue
from .classes import REGISTRY
from .files import empty_dir, now, read_json, write, write_yaml
from .governance import items
from .library import CODE_FILE, OTHER, SIDES, SOLVER, Library, code_hash
from .transport import ClusterUnavailable, JobFailed
from .trial import SEED_BELOW, BenchDesk, ExperimentDesk, TrialDesk

log = logging.getLogger("seos")
FORMAT = 6                      # of the state; a run of another format cannot be continued
STAGES = ("plan", "write", "admit", "play", "reflect")
AGENTS = ("meta", *SIDES)       # each in its own folder, with its own conversation
SESSIONS = "sessions"           # in the run's folder: the conversations as of the last commit
RETRY_AGENT_S = 30
LEAST_JOB_S = 100
LIST_LIMIT = 20                 # entries of one kind listed in a task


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


def shelf(cfg):
    """The folders of public problems the problem side may read: (absolute path, what it holds)."""
    here = pathlib.Path(__file__).resolve().parents[1]
    return [(p, x["about"]) for x in cfg.get("shelf") or [] for p in [(here / x["path"]).resolve()] if p.is_dir()]


class NoScores(Exception):
    """Several rounds in a row without a single score: something is broken, so stop spending."""


def newest(cards_by_side, limit):
    """IDs of the latest entries, taken from both sides in turn."""
    sides = [sorted(cards, key=lambda c: c["id"].split("-")[3], reverse=True) for cards in cards_by_side]
    mixed = [c["id"] for pair in itertools.zip_longest(*sides) for c in pair if c]
    return mixed[:limit]


class System:
    def __init__(self, store, agents, transport):
        self.store, self.agents, self.transport = store, agents, transport
        self.cfg = store.settings()
        self.load()

    def load(self):
        """Everything in memory comes from world/, so this also follows a restore."""
        w = self.store.world
        self.meta = w / "meta"
        self.side = {s: w / f"{s}_side" for s in SIDES}
        self.lib = {s: Library(self.side[s] / "library", s) for s in SIDES}
        self.types = Catalogue(self.lib["problem"].root)
        self.state, self.rows = self.store.load_state(), self.store.read("results")
        self._ended = []                                          # conversations to remove once the stage is committed
        if self.state and self.agents.label_of(self.store.path / SESSIONS) == self._label():
            self.agents.put_back(self._sessions(), self.store.path / SESSIONS)   # as they were at the last commit

    # ---------- life of a run ----------
    def seed(self, seeds_dir):
        """Fill both libraries. Round 0 plays the seeds against each other, so it starts at the last stage."""
        for side in SIDES:
            for d in sorted((pathlib.Path(seeds_dir) / f"{side}s").iterdir()):
                draft = outbox.read_draft(side, d)
                errors = lint.check_draft(side, draft, self.lib[side], self.types)
                if errors:
                    raise ValueError(f"seed {d.name}: {errors}")
                self._enter(side, draft | {"mode": "seed", "parent": None, "checks": {}}, 0)
            self.lib[side].rebuild_index()
        plan = {k: v[0] for k, v in self.cfg["plan"].items()} | {
            "third_evaluation": True, "writers": list(SIDES), "requests": {s: [] for s in SIDES}}
        self.state = self._new_round(0) | {
            "format": FORMAT, "stage": "play", "plan": plan, "previous": {s: [] for s in SIDES}, "called": {s: [] for s in SIDES},
            "rosters": {s: sorted(self.lib[s].cards) for s in SIDES},
            "fielded": {s: {} for s in SIDES},                   # per type, what a side fielded before this round
            "current": {s: [] for s in SIDES},                   # types of each side's last roster
            "messages": {s: "" for s in SIDES},                  # from each side to the Meta-Agent
            "replies": {s: [] for s in SIDES}, "last_review": 0, "review_next": False,
            "feedback": {s: {"not_accepted": []} for s in SIDES}, "rounds_without_scores": 0, "standards": {},
            "kb_seen": {},                                       # per agent, its kb/ {path: bytes} when its last round began
            "elapsed_s": 0.0, "snapshots_until_s": 0.0,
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
        {"plan": self._plan, "write": self._write, "admit": self._admit, "play": self._play, "reflect": self._reflect}[stage]()
        took = time.time() - start
        s["record"]["seconds"][stage] = round(took, 1)
        s["used_s"] += took
        s["elapsed_s"] += took
        tags, round_s = [], sum(s["record"]["seconds"].values())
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
        """Evidence, indexes and records of a finished round; returns the tags for its commit."""
        s, t, before, after = self.state, self.state["round"], self.state["snapshots_until_s"], self.state["elapsed_s"]
        self.store.record("rounds", t, [s["record"] | {k: s[k] for k in ("plan", "rosters", "called", "replies")}])
        for side in SIDES:
            fair = [r for r in self.rows if self.lib[OTHER[side]].playable(r[OTHER[side]])]
            self.lib[side].set_evidence(views.evidence(fair, side, OTHER[side]))
            self.lib[side].rebuild_index()
            roster = s["rosters"][side]
            s["fielded"][side] |= {c: [i for i in roster if ids.class_of(i) == c] for c in map(ids.class_of, roster)}
            s["current"][side] = sorted({*map(ids.class_of, roster)}) or s["current"][side]
        step = self.cfg["snapshot_every_hours"]
        marks = {*self.cfg["snapshot_hours"], *range(step, int(after / 3600) + 1, step)}
        hours = [h for h in sorted(marks) if before < h * 3600 <= after or h == t == 0]
        if hours:
            self.store.record("snapshots", t, [{"version": f"hour-{h:03d}", "round": t, "hours": round(after / 3600, 2), "time": now(),
                                             **self.store.spent()} for h in hours])
        s |= self._new_round(t + 1) | {"snapshots_until_s": after}
        return [f"round-{t:05d}", *(f"hour-{h:03d}" for h in hours)]

    # ---------- shared ----------
    def _enter(self, side, x, rnd):
        """A checked draft becomes an entry. If it defines a type, the simple method that comes with it is the type's first
        algorithm: what the type starts from, as the seeds are for the first types."""
        card, files = x["card"], x["files"]
        if "type" in card and side == "problem":
            cls = card["class"]
            self.types.add(cls, card["type"], files["statement.md"], files["rules.py"], rnd)
            readme = (f"# The first algorithm for {cls}\n\n## Idea\nThe simple method that came with the problem type. It serves as a "
                      "yardstick.\n\n## Works well on\nNothing in particular.\n\n## Weaknesses\nWhatever the type is about.\n\n## Usage\nAs it is.\n")
            first = self.lib["algorithm"].add({"name": "simple-method", "class": cls, "summary": "Simple method that came with the type"},
                                              files["simple.py"], readme, rnd, "seed", None, {})
            if self.state:
                self.state["judged"].append(first)               # judged together with the type
        return self.lib[side].add(card, files[CODE_FILE[side]], x["readme"], rnd, x["mode"], x["parent"], x["checks"], files.get(SOLVER),
                                  x.get("modules"))

    def bundle(self, side, entry_id):
        return entry_bundle(self.lib[side], self.types, entry_id, self.reference_time)

    def reference_time(self, cls):
        """Of the reference solver, as a multiple of the algorithms' time, where the league sets it."""
        return self.state["standards"].get(cls, {}).get("reference_time", self.cfg["reference_time"][0])

    def newest(self, side, cls):
        return max((i for i in self.lib[side].cards if ids.class_of(i) == cls and self.lib[side].playable(i)), default=None)

    def _seeds(self, side, cls):
        return sorted(i for i, c in self.lib[side].cards.items() if c["mode"] == "seed" and c["class"] == cls and self.lib[side].playable(i))

    def latest(self, side, classes):
        """What a side fielded last in each type before this round, or its seeds if nothing of that may play any more."""
        return [i for c in classes for i in ([i for i in self.state["fielded"][side].get(c, []) if self.lib[side].playable(i)]
                                             or self._seeds(side, c))]

    def _yardstick(self):
        new = {r["round"]: set(r["rosters"]["algorithm"]) for r in self.store.read("rounds")}
        seeds = {i for i, c in self.lib["algorithm"].cards.items() if c["mode"] == "seed"}
        return views.table(views.YARDSTICK_FIELDS, views.yardstick(self.rows, self.legitimate, seeds, new)[-80:])

    def legitimate(self, row):
        return self.lib["problem"].playable(row["problem"]) and self.lib["algorithm"].playable(row["algorithm"])

    def _lib_of(self, entry_id):
        return self.lib["problem" if entry_id.startswith("PRB") else "algorithm"]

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
            if res.context:
                c["context"], c["window"] = res.context, res.window
            info = {"status": res.status, "seconds": res.seconds, "usd": res.usd, "estimated": res.estimated, "tokens": res.tokens,
                    "models": res.models, "cost_complete": res.cost_complete, "context": res.context, "error": res.error}
            self.store.close_call(t, d, info)
            log.info("%s: %s, %.0f s, $%.3f %s", name, res.status, res.seconds, res.usd, res.error)
            if res.status != "unavailable":
                self.state["record"]["agents"][name] = {k: info[k] for k in ("status", "seconds", "usd")}
                if role == "problem_generator":
                    self._note_shelf_reads(res.read)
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
                if isinstance(e, ClusterUnavailable) or kind in ("trial", "experiment", "bench") or attempt == 2 or limit < LEAST_JOB_S:
                    raise
            finally:
                self.store.close_job(t, record, res, seconds=round(time.time() - start, 1), **info)

    def _space_before(self, who, root):
        """Before an agent's round: (its kb/ as it is, (files, bytes), what changed in it since its last round, why
        skills of it are not loaded)."""
        notes, files = kb.tidy(root / "kb"), kb.snapshot(root / "kb")
        now, seen = {k: len(v) for k, v in files.items()}, self.state["kb_seen"].get(who)
        self.state["kb_seen"][who] = now
        return files, notes, kb.changes(seen, now) if seen is not None else [], skills.read(root / "kb" / "skills")[1]

    @staticmethod
    def _space_after(root, before):
        kb.tidy(root / "kb")
        kb.keep_lost(root / "kb", before, root / "attic")

    def _spaces(self):
        """For the Meta-Agent: the files of each side's own space and archive, without their content."""
        used = {}
        for side in SIDES:
            for i, c in self.lib[side].cards.items():
                for p in {p for paths in (c.get("modules") or {}).values() for p in paths} if self.lib[side].playable(i) else ():
                    used[side, p] = used.get((side, p), 0) + 1
        rows = []
        for side in SIDES:
            d, seen = self.side[side], self.state["kb_seen"].get(side) or {}
            now = kb.sizes(d / "kb")
            rows += [{"side": side, "file": f"kb/{p}", "bytes": n, "change": "" if seen.get(p) == n else "changed" if p in seen else "new",
                      "imported_by": used.get((side, p), "")} for p, n in now.items()]
            rows += [{"side": side, "file": f"kb/{p}", "bytes": 0, "change": "emptied"} for p in seen if p not in now]
            rows += [{"side": side, "file": f"archive/{p}", "bytes": n} for p, n in kb.sizes(d / "archive").items()]
        return views.table(["side", "file", "bytes", "change", "imported_by"], rows[:400])

    def _show_types(self, inbox, own):
        write(inbox / "types.csv", views.types(self.types, self.lib, self.rows, self.state["round"], self.reference_time))
        self.types.export(inbox / "types", own)

    # ---------- stage 1: the Meta-Agent plans ----------
    def _plan(self):
        s, t, inbox, out = self.state, self.state["round"], self.meta / "inbox", self.meta / "outbox"
        empty_dir(inbox)
        empty_dir(out)
        played = s["rosters"]                                    # of the previous round
        write(inbox / "scores.csv", views.scores([r for r in self.rows if r["round"] == t - 1], self.legitimate))
        write(inbox / "history.csv", views.history(self.rows, self.legitimate))
        gov = self.cfg["governance"]
        write(inbox / "yardstick.csv", self._yardstick())
        self._show_types(inbox, own=False)                       # the others are in the problem library, which it reads
        write(inbox / "experiments.csv", views.experiments(self.store.read("experiments")))
        write_yaml(inbox / "replies.yaml", s["replies"])
        for side in SIDES:
            write(inbox / f"from_{side}_side.md", s["messages"][side] or "No message.\n")
        write_yaml(inbox / "last_plan.yaml", s["plan"] | {"opponents": s["called"], "fielded": played})
        write(inbox / "activity.csv", views.activity(self.store.read("rounds"), SIDES))
        write(inbox / "spaces.csv", self._spaces())
        before, notes, changed, refused = self._space_before("meta", self.meta)
        judged, has_played = set(s["judged"]), {r[side] for r in self.rows for side in SIDES}
        to_judge = newest([[c for i, c in self.lib[side].cards.items() if i in has_played - judged] for side in SIDES], self.cfg["judge_at_once"])
        publishable = newest([[c for i, c in self.lib[side].cards.items() if i in judged and c["status"] == "active"
                               and c["evidence"].get("runs", 0) >= self.cfg["publish_min_runs"]] for side in SIDES], LIST_LIMIT)
        review = s["review_next"] or t - s["last_review"] >= gov["review_every"]
        minutes = self.cfg["minutes"]["review" if review else "meta"]
        end, allowed = time.time() + minutes * 60, self.cfg["experiment"]["per_review" if review else "per_round"]
        desk = ExperimentDesk(self, t, allowed, end)
        resumed, handover = self.agents.has_session(self._session(self.meta)), self._due("meta")
        task = tasks.meta(t, self.cfg, {side: self.lib[side].root.as_posix() for side in SIDES},
                          [f"{i} (defines the type {ids.class_of(i)})" if self._defines(i) else i for i in to_judge], publishable,
                          s, review, allowed, minutes, notes, changed, refused, resumed=resumed, handover=handover,
                          heir=s["conversations"]["meta"]["heir"])
        options = {"readable": [self.lib[side].root for side in SIDES], "tool": {"experiment": desk}}
        self.call("meta", self.meta, task, end, **options)
        missing = self._left_undone(out, to_judge)
        if missing and end - time.time() > 60:                   # once; what is missing then waits for the next round
            again = tasks.unfinished(missing, (end - time.time()) / 60)
            if not self.agents.has_session(self._session(self.meta)):        # the first call never got going
                again += "\nThis was the task:\n\n" + task
            self.call("meta", self.meta, again, end, name="meta_again", **options)
        if handover:                                             # the next round starts a new conversation
            self._renew("meta", heir=True)
        self._space_after(self.meta, before)
        if desk.done:
            self.store.record("experiments", t, desk.done)

        answer = read_json(out / "plan.json", {})
        answer = answer if isinstance(answer, dict) else {}
        s["plan"] = governance.read_plan(answer, s["plan"], self.cfg)
        s["standards"], standard_changes = governance.read_standards(answer, s["standards"], self.cfg["reference_time"], self.types.adjustable, t)
        s["review_next"], s["last_review"] = answer.get("review_next") is True, t if review else s["last_review"]
        verdicts, open_to_verdict = [], {*to_judge, *played["problem"], *played["algorithm"]}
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
        s["judged"] = sorted({*s["judged"], *(v["id"] for v in verdicts if v["id"] not in self.types.own)})
        published = [i for i in publishable if i in items(answer, "publish") and self._lib_of(i).playable(i)]
        for entry_id in published:
            self._lib_of(entry_id).update(entry_id, "the league approved publication", status="published")
        for side in SIDES:
            self.lib[side].rebuild_index()
        in_play = [c for c in self.types.open() if c in {*s["current"]["problem"], *s["current"]["algorithm"]}]
        s["previous"] = {side: self.latest(side, in_play) for side in SIDES}
        s["called"] = {side: list(dict.fromkeys(
            i for i in governance.opponents(answer) if self.lib[side].playable(i) and i not in s["previous"][side]))[:gov["max_opponents"]] for side in SIDES}
        s["record"] |= {"reasons": str(answer.get("reasons", "no usable plan was received"))[:2000],
                        "verdicts": verdicts, "published": published, "review": review, "standards": standard_changes,
                        "experiments": len(desk.done)}

    def _defines(self, entry_id):
        cls = ids.class_of(entry_id)
        return entry_id.startswith("PRB") and cls in self.types.own and entry_id == min(
            i for i in self.lib["problem"].cards if ids.class_of(i) == cls)

    def _close_type(self, cls, reason):
        """Faulty rules cannot be mended, because earlier scores rest on them. Nothing of the type plays any more."""
        reason = tasks.as_league(reason)                         # the sides read it in their libraries and in lint errors
        self.types.close(cls, reason)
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
    def _write(self):
        s, keep = self.state, (self.cfg["minutes"]["match"] + 2) * 60              # two minutes for the checks
        end = min(time.time() + s["plan"]["generation_minutes"] * 60, self.deadline - keep)
        s["record"]["trials"], s["record"]["trials_ran_out"] = {}, {}
        for side in SIDES:                                       # a side that pauses must not field its last outbox again
            empty_dir(self.side[side] / "outbox")
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._generate, side, end) for side in s["plan"]["writers"]]:
                job.result()

    def _generate(self, side, end):
        s, d, opp = self.state, self.side[side], OTHER[side]
        empty_dir(d / "inbox")
        opponents = s["previous"][opp] + s["called"][opp]
        for i in opponents:                                      # each side sees the other's code, but no solver.py
            self.lib[opp].export(i, d / "inbox" / "opponent")
        last = {ids.class_of(r["problem"]): r["round"] for r in self.rows}
        in_play = {*s["current"]["problem"], *s["current"]["algorithm"]}
        write(d / "inbox" / "scores.csv", views.scores(
            [r for r in self.rows for c in [ids.class_of(r["problem"])] if c in in_play and r["round"] == last[c]], self.legitimate))
        self._show_types(d / "inbox", own=side == "algorithm")    # the problem side has the others in its own library
        brief = self.meta / "outbox" / f"to_{side}_side.md"
        write(d / "inbox" / "brief.md", tasks.as_league(brief.read_text(encoding="utf-8", errors="replace")[:8000]) if brief.exists()
              else "No message from the league this round.\n")
        feedback = {k: v for k, v in s["feedback"][side].items() if v} | {
            "illegitimate": [{"id": v["id"], "reason": tasks.as_league(v["reason"])} for v in s["record"]["verdicts"] if not v["legitimate"]]}
        if any(feedback.values()):
            write_yaml(d / "inbox" / "feedback.yaml", {k: v for k, v in feedback.items() if v})
        c = s["conversations"][side]
        if c["window"] and c["context"] > 0.8 * c["window"]:     # it should have handed over in a reflection by now
            self._renew(side, heir=False)
        resumed = self.agents.has_session(self._session(d))
        before, notes, changed, refused = self._space_before(side, d)
        desk, bench = TrialDesk(self, side, s["round"], opponents, s["plan"]["trials"], end), BenchDesk(self, side, s["round"], end)
        shelf = self.shelf() if side == "problem" else []
        self.call(f"{side}_generator", d, tasks.generator(side, s["round"], s["plan"], self.cfg, (notes, changed, refused), (end - time.time()) / 60,
                                                          self._waiting(), shelf, resumed=resumed, heir=s["conversations"][side]["heir"]),
                  end, tool={"trial": desk, "bench": bench}, readable=[p for p, _ in shelf])
        self._space_after(d, before)
        s["record"]["trials"][side] = desk.used
        s["record"]["trials_ran_out"][side] = desk.ran_out
        s["record"].setdefault("benches", {})[side] = bench.used

    def _note_shelf_reads(self, paths):
        """Which problems on the shelf the problem side opened in this round: '<shelf>/<folder>'."""
        seen = set(self.state["record"].get("shelf_read", []))
        for x in paths:
            p = pathlib.Path(x)
            for root, _ in self.shelf():
                try:
                    rel = p.resolve().relative_to(root)
                except (ValueError, OSError):
                    continue
                if rel.parts and (root / rel.parts[0]).is_dir():
                    seen.add(f"{root.name}/{rel.parts[0]}")
        self.state["record"]["shelf_read"] = sorted(seen)

    def shelf_check(self, side, during_call=False):
        """For the checks of a new type: (the problems on the shelf, those read this round or None while still writing),
        or None if there is no shelf or the side is not the problem side."""
        names = {f"{root.name}/{d.name}" for root, _ in self.shelf() for d in root.iterdir() if d.is_dir()} if side == "problem" else set()
        return (names, None if during_call else set(self.state["record"].get("shelf_read", []))) if names else None

    def shelf(self):
        return shelf(self.cfg)

    def _waiting(self):
        """The problem side's last problems by type, and whether the algorithm side has answered the type before."""
        answered = {c["class"] for c in self.lib["algorithm"].cards.values() if c["mode"] != "seed" and c["status"] != "rejected"}
        by_type = {}
        for i in self.state["previous"]["problem"] + self.state["called"]["problem"]:
            by_type.setdefault(ids.class_of(i), []).append(i)
        return [(c, self.types.title(c), self.types.structure(c), c in answered, entries) for c, entries in by_type.items()]

    # ---------- stage 3: checks, one repair, admission ----------
    def _admit(self):
        s, record = self.state, self.state["record"]
        out = {side: (self.side[side] / "outbox").resolve() for side in SIDES}
        selected, drafts, problems = {}, {}, {}
        for side in SIDES:
            selected[side], drafts[side], problems[side] = outbox.read_roster(side, out[side], self.lib[side], s["plan"])
        passed = {side: {} for side in SIDES}
        failed = record["first_check_failures"] = self._check(1, drafts, passed)
        until = min(time.time() + self.cfg["minutes"]["repair"] * 60, self.deadline - (self.cfg["minutes"]["match"] + 2) * 60)
        if any(failed.values()) and until - time.time() > 60:
            with cf.ThreadPoolExecutor(2) as ex:
                for job in [ex.submit(self.call, f"{side}_generator", self.side[side],
                                      tasks.repair(failed[side], (until - time.time()) / 60), until,
                                      name=f"{side}_generator_repair", writable=("outbox",),
                                      readable=[p for p, _ in self.shelf()] if side == "problem" else []) for side in SIDES if failed[side]]:
                    job.result()
            again = {side: [x for x in outbox.read_roster(side, out[side], self.lib[side], s["plan"])[1] if x["name"] in failed[side]]
                     for side in SIDES}
            record["second_check_failures"] = self._check(2, again, passed)
        second = record.get("second_check_failures", {side: {} for side in SIDES})

        s["rosters"], s["replies"], s["feedback"], record["library_changes"] = {}, {}, {}, {}
        record["new_entries"], record["new_types"] = {}, []
        for side in SIDES:
            lib, new, wrote = self.lib[side], [], side in s["plan"]["writers"]
            for x in sorted(passed[side].values(), key=lambda x: "type" not in x["card"]):    # a type before its other problems
                if not lib.find_hash(code_hash(*lint.draft_code(side, x))):    # the same may come twice in one round
                    new.append(self._enter(side, x, s["round"]))
                    record["new_types"] += [x["card"]["class"]] if "type" in x["card"] and side == "problem" else []
            changes, refused = outbox.tidy(side, out[side], lib)
            rewritten = {x["id"] for x in changes if x.get("readme")}              # the Meta-Agent judges these once more
            s["judged"] = [i for i in s["judged"] if i not in rewritten]
            s["rosters"][side] = list(dict.fromkeys(selected[side] + new))
            s["messages"][side] = outbox.read_message(out[side]) if wrote else ""
            s["replies"][side] = outbox.read_replies(out[side], s["plan"]["requests"][side]) if wrote else []
            s["feedback"][side] = {"not_accepted": [
                {"entry": n, "errors": second[side].get(n, e), "outcome": "accepted after repair" if n in passed[side] else "not accepted"}
                for n, e in failed[side].items()] + [{"errors": [e], "outcome": "ignored"} for e in problems[side] + refused]}
            record["new_entries"][side], record["library_changes"][side] = new, changes
        for side in SIDES:
            self.lib[side].rebuild_index()

    def _check(self, attempt, drafts, passed):
        """Local checks, then the contract test on the cluster. Fills `passed`, returns the errors of the rest."""
        failed, entries = {side: {} for side in SIDES}, {}
        for side in SIDES:
            defined = outbox.defined_here([*passed[side].values(), *drafts[side]]) if side == "problem" else {}
            for x in drafts[side]:
                definer = outbox.definer_of(x, defined, self.types) if defined else None
                x, checked = outbox.with_type_of(x, definer) if definer else (x, x)
                errors = lint.check_draft(side, checked, self.lib[side], self.types, self.cfg["new_types"], self.shelf_check(side))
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
        self.rows += rows
        self.store.record("results", t, rows)
        scored = any(r["status"] in views.SCORED for r in rows)
        if rows or not any(s["rosters"].values()):               # no rows although both sides fielded something: no type in common
            s["rounds_without_scores"] = 0 if scored else s["rounds_without_scores"] + 1
        if s["rounds_without_scores"] >= 3:
            raise NoScores(f"rounds {t - 2} to {t}")

    # ---------- stage 5: each side looks back on the match ----------
    def _reflect(self):
        """Each side whose entries played records what the round taught it, in the conversation it wrote them in."""
        s, t = self.state, self.state["round"]
        rows = [r for r in self.rows if r["round"] == t]
        end = min(time.time() + self.cfg["minutes"]["reflect"] * 60, self.deadline)
        s["record"]["archived"] = {}
        sides = [side for side in SIDES if any(r["status"] in views.SCORED for r in rows if r[side] in s["rosters"][side])]
        if t == 0 or end - time.time() < 60:                     # round 0 plays the seeds, which are nobody's work
            return
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._look_back_on, side, rows, end) for side in sides]:
                job.result()

    def _look_back_on(self, side, rows, end):
        s, t, d, other = self.state, self.state["round"], self.side[side], OTHER[side]
        classes = {ids.class_of(i) for i in s["rosters"][side]}
        rows = [r for r in rows if ids.class_of(r["problem"]) in classes]
        empty_dir(d / "inbox")
        empty_dir(d / "outbox")
        write(d / "inbox" / "results.csv", views.scores(rows, self.legitimate))
        for i in s["rosters"][other]:
            if ids.class_of(i) in classes:
                self.lib[other].export(i, d / "inbox" / "opponent")
        before, handover = kb.snapshot(d / "kb"), self._due(side)
        self.call(f"{side}_generator", d, tasks.reflect(t, (end - time.time()) / 60, handover), end, name=f"{side}_reflect")
        if handover:
            self._renew(side, heir=True)
        self._space_after(d, before)
        facts = {}
        for i, e in sorted(views.evidence(rows, side, other).items()):
            facts.setdefault(ids.class_of(i), []).append(f"{i} median gap {e['median_gap']} over {e['runs']} runs")
        facts = {c: "Your entries that played in this round: " + "; ".join(v) + "." for c, v in facts.items()}
        filed, problems = kb.file_archive(d / "outbox" / "archive", d / "archive", t, facts, self.types)
        s["record"]["archived"][side] = filed
        s["feedback"][side]["not_accepted"] += [{"errors": [e], "outcome": "ignored"} for e in problems]

    def _look_back(self, previous, classes):
        """Per type, a random sample of the entries that have played before and are not in this round yet."""
        s, out = self.state, {}
        for side in SIDES:
            old = {r[side] for r in self.rows} - {*s["rosters"][side], *previous[side], *s["called"][side]}
            by_class = {}
            for i in sorted(i for i in old if self.lib[side].playable(i) and ids.class_of(i) in classes[side]
                            and not (side == "algorithm" and self.lib[side].cards[i]["mode"] == "seed")):   # those play as "first"
                by_class.setdefault(ids.class_of(i), []).append(i)
            out[side] = [i for v in by_class.values() for i in random.sample(v, min(s["plan"]["look_back"], len(v)))]
        return out

    def _match(self):
        s, t, plan = self.state, self.state["round"], self.state["plan"]
        new, called = s["rosters"], s["called"]
        posed, answered = [list(dict.fromkeys(map(ids.class_of, new[side]))) for side in SIDES]
        both = list(dict.fromkeys(posed + answered))
        previous = {"problem": self.latest("problem", answered), "algorithm": self.latest("algorithm", both)}
        old = self._look_back(previous, {"problem": answered, "algorithm": posed})
        first = [i for c in both for i in self._seeds("algorithm", c)]
        pairs = {}                                               # a pair plays once, under its first evaluation
        for evaluation, problems, algorithms in (
                ("1", new["problem"], previous["algorithm"]), ("2", previous["problem"], new["algorithm"]),
                ("3", new["problem"], new["algorithm"] if plan["third_evaluation"] else []),
                ("called", new["problem"], called["algorithm"]), ("called", called["problem"], new["algorithm"]),
                ("look_back", new["problem"], old["algorithm"]),
                ("first", new["problem"] + previous["problem"] + [i for i in called["problem"] if ids.class_of(i) in answered], first),
                ("yardstick", old["problem"], new["algorithm"] + previous["algorithm"] + first)):
            for p in problems:
                for a in algorithms:
                    if ids.class_of(p) == ids.class_of(a):
                        pairs.setdefault((p, a), evaluation)
        if not pairs:
            return []
        limit = max(120, min(self.cfg["minutes"]["match_longest"] * 60, self.deadline - time.time() - 90))    # 90 s: queue, download
        seeds = [secrets.randbelow(SEED_BELOW) for _ in range(plan["instances_per_problem"])]
        bundle = {"mode": "match", "seeds": seeds, "pairs": [[ev, p, a] for (p, a), ev in pairs.items()],
                  "problems": {p: self.bundle("problem", p) for p, _ in pairs},
                  "algorithms": {a: self.bundle("algorithm", a) for _, a in pairs}}
        try:
            res = self.job("match", f"r{t:05d}m", bundle, limit)
        except JobFailed:
            return [{"round": t, "evaluation": ev, "problem": p, "algorithm": a, "instance": 0, "status": "not_run",
                     "error": "the match job broke down"} for (p, a), ev in pairs.items()]
        rows = [{"round": t, **r, "seed": seeds[r["instance"]], "node": res["node"]} for r in res["runs"]]
        return views.normalize(rows, {c: first[0] for c in both for first in [self._seeds("algorithm", c)] if first})
