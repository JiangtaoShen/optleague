"""The round: plan -> write -> admit -> play -> reflect.

The league is a table (table.py): one page per problem type, problems x algorithms. In a round each side works on one page, the
same or another, and adds at most one entry to it.

plan     The Meta-Agent reads the table and decides, as the strategy of the game, for each side the page and the metric: which
         entries of the other side count, how much and how measured. It judges new entries. Code checks the plan and sends it back
         once with what is wrong or missing.
write    Both sides write, at once, one entry each, improving it by their metric in the trials the plan gives them (trial.py). The problem side
         may be asked to define a new type instead.
admit    An entry is entered if its trials are done and show that it gains something, and if it passes the contract test, with
         one repair. A new problem gets its fixed instances.
play     On the pages of the round every blank is filled: the new algorithm meets every problem, the new problem every algorithm.
         The solver of a new problem runs beside them, longer and with several seeds: gaps are measured from it.
reflect  Each side reflects on the results and consolidates its kb/, in one call.

Each stage reads the state and the files, changes them, and ends with a commit. If a stage is interrupted, or the cluster or
the model service is away, the run returns to the last commit and repeats that stage only.
"""
import concurrent.futures as cf
import dataclasses
import json
import logging
import pathlib
import time
import uuid

from . import export, governance, ids, instances, kb, lint, outbox, skills, table, tasks, views
from .agents import AgentsUnavailable
from .catalogue import Catalogue
from .clock import Clock
from .files import empty_dir, now, read_json, write, write_yaml
from .governance import items
from .library import CODE_FILE, OTHER, SIDES, SOLVER, Library
from .transport import ClusterUnavailable, JobFailed
from .trial import BenchDesk, TrialDesk, unfit

log = logging.getLogger("seos")
FORMAT = 11                     # of the state; a run of another format cannot be continued
STAGES = ("plan", "write", "admit", "play", "reflect")
AGENTS = ("meta", *SIDES)       # each in its own folder, with its own conversation
SESSIONS = "sessions"           # in the run's folder: the conversations as of the last commit
TABLE = "table.xlsx"            # in the run's folder: the table as of the last round, for people

RETRY_AGENT_S = 30
LEAST_JOB_S = 100
LEAST_TO_GO_ON_S = 240          # below this no side is sent back to finish its trials
CLUSTER_FAULT = {"NODE_FAIL", "PREEMPTED", "BOOT_FAIL"}   # a job ending so is the node's fault, never its entries': the stage
                                                         # waits and runs again. Any other end counts towards NoScores


def entry_bundle(lib, types, entry_id):
    """What the worker needs of an entry."""
    b = {"code": lib.code(entry_id), "type": types.spec(ids.class_of(entry_id))}
    return b | {"solver": lib.solver(entry_id)} if lib.side == "problem" else b


def draft_bundle(side, x, types):
    """What the worker needs of a draft that passed the local checks."""
    card, files = x["card"], x["files"]
    code, solver = lint.draft_code(side, x)
    if side == "algorithm":
        return {"code": code, "type": types.spec(card["class"])}
    if "type" in card:
        return {"code": code, "solver": solver, "simple": files["simple.py"],
                "type": {"rules": files["rules.py"], **{k: card["type"][k] for k in ("seconds", "objective")}}}
    return {"code": code, "solver": solver, "type": types.spec(card["class"])}


class NoScores(Exception):
    """Several rounds in a row without a single score: something is broken, so stop spending."""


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
        self.book = instances.Book(self.store.system / "instances")
        self.state, self.rows = self.store.load_state(), self.store.read("results")
        self._ended = []                                          # conversations to remove once the stage is committed
        if self.state and self.agents.label_of(self.store.path / SESSIONS) == self._label():
            self.agents.put_back(self._sessions(), self.store.path / SESSIONS)   # as they were at the last commit

    # ---------- life of a run ----------
    def seed(self, seeds_dir):
        """The first types, each with a problem and its simple method. Round 0 plays them, so it starts at the match."""
        for d in sorted((pathlib.Path(seeds_dir) / "types").iterdir()):
            draft = outbox.read_draft("problem", d)
            errors = lint.check_draft("problem", draft, self.lib["problem"], self.types)
            if errors:
                raise ValueError(f"seed {d.name}: {errors}")
            self._enter("problem", draft | {"checks": {}}, 0, "seed")
        for side in SIDES:
            self.lib[side].rebuild_index()
        plan = {"pages": dict.fromkeys(SIDES), "new_type": False, "metric": {s: {} for s in SIDES}, "trials": dict.fromkeys(SIDES, 0), "reasons": dict.fromkeys(SIDES, "")}
        self.state = self._new_round(0) | {
            "format": FORMAT, "stage": "play", "plan": plan,
            "chosen": {s: {c: [0] for c in self.types.open()} for s in SIDES},    # {side: {type: the rounds in which it worked there}}
            "reports": {s: {"entered": None, "errors": [], "trials": []} for s in SIDES},      # what came of the last round
            "rounds_without_scores": 0,
            "kb_used": {s: {} for s in SIDES},                   # per side, {path in kb/: last round it was read, imported, called up or changed}
            "elapsed_s": 0.0,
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
        kept = self.cfg["minutes"]["reflect"] if stage != "reflect" else 0
        self.clock = Clock((self.cfg["round_minutes"] - kept) * 60 - s["used_s"])         # what the round has left
        {"plan": self._plan, "write": self._write, "admit": self._admit, "play": self._play, "reflect": self._reflect}[stage]()
        took, waited = time.time() - start - self.clock.waited, self.clock.waited
        s["record"]["seconds"][stage] = round(took, 1)
        s["record"].setdefault("waited_s", {})[stage] = round(waited, 1)               # for the cluster; it counts nowhere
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
        log.info("round %d: %s done in %.1f min%s", t, stage, took / 60, f", and {waited / 60:.1f} of waiting for the cluster" if waited > 60 else "")
        paid = self.store.costs(t) if stage == STAGES[-1] else {}
        if paid:
            log.info("round %d: %.1f min, $%.2f (%s); the run so far $%.2f in %.1f hours", t, round_s / 60,
                     sum(a["usd"] for a in paid.values()), ", ".join(f"{name} {a['usd']:.2f}" for name, a in paid.items()),
                     self.store.spent()["usd"], s["elapsed_s"] / 3600)

    def _close_round(self):
        """The table and the record of a finished round; returns the tag for its commit."""
        s, t, page = self.state, self.state["round"], self.table()
        self.store.record("rounds", t, [s["record"] | {"plan": s["plan"], "overview": page.overview()}])
        try:
            table.workbook(page, self.store.path / TABLE)
        except OSError as e:                                     # for people only: a locked or full disk must not stop the run
            log.warning("%s not written: %s", TABLE, e)
        s |= self._new_round(t + 1)
        return [f"round-{t:05d}"]

    def table(self):
        return table.Table(self.lib, self.book, self.types, self.rows, self.state["chosen"])

    # ---------- shared ----------
    def _enter(self, side, x, rnd, mode=None):
        """A checked draft becomes an entry. If it defines a type, the simple method that comes with it is the type's first
        algorithm: what the type starts from. A problem gets its fixed instances."""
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
                self.state["chosen"]["problem"][cls] = [rnd]
        entry_id = self.lib[side].add(card, files[CODE_FILE[side]], x["readme"], rnd, mode or ("refine" if x["parent"] else "create"),
                                      x["parent"], x["checks"], files.get(SOLVER), x.get("modules"))
        if side == "problem":
            self.book.add(entry_id, rnd, self.cfg["instances"], x.get("seeds"))
        return entry_id

    def bundle(self, side, entry_id):
        return entry_bundle(self.lib[side], self.types, entry_id)

    def draft_bundle(self, side, x):
        return draft_bundle(side, x, self.types)

    def _lib_of(self, entry_id):
        return self.lib["problem" if entry_id.startswith("PRB") else "algorithm"]

    def _writers(self):
        """The sides that have something to work against in this round, or a new type to define."""
        plan = self.state["plan"]
        return [side for side in SIDES if plan["metric"][side] or side == "problem" and plan["new_type"]]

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
        """(context, limit) if the agent's conversation goes on and has reached its limit: a side hands over in this round, the Meta-Agent starts afresh."""
        c, role = self.state["conversations"][who], "meta" if who == "meta" else f"{who}_generator"
        limit = self.cfg["agents"][role]["handover_tokens"]
        if c["context"] >= limit and self.agents.has_session(self._session(self._home(who))):
            return c["context"], limit
        return None

    def _renew(self, who, heir=False):
        """The agent's next call starts a new conversation; the old one is removed once the stage is committed.
        heir: the old one handed over in kb/handover.md."""
        self._ended.append(self._session(self._home(who)))
        self.state["conversations"][who] = self._conversation(heir)
        if heir:
            self.state["record"].setdefault("handovers", []).append(who)

    def call(self, role, cwd, task, clock, name=None, **options):
        """One agent call with its prompts, transcript and cost on record. Later calls of the same agent in a round
        continue its conversation. No answer: it is tried again, and once more if the service answers a simple
        question. If it still fails, the fault lies in this call, not in the service: it counts as cut short, and the
        round goes on."""
        t, name = self.state["round"], name or role
        for attempt in (1, 2, 3):
            d, session, c = self.store.open_call(t, name), self._session(cwd), self.state["conversations"][self._who(cwd)]
            res = self.agents.call(role, cwd, task, d, clock if clock.left() > 30 else Clock(30), session=session,
                                   context=c["context"] if self.agents.has_session(session) else 0,
                                   skills=pathlib.Path(cwd) / "kb" / "skills" if role != "meta" else None, **options)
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
            if attempt == 3 or clock.left() < 120 + RETRY_AGENT_S:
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

    def job(self, kind, key, bundle, limit, clock=None, **options):
        """The work of a bundle on the cluster with its core hours on record. A match or check that breaks down is tried twice.
        clock: of whoever waits for it; the round's, if nobody else."""
        t, clock = self.state["round"], clock or self.clock
        for attempt in (1, 2):
            bundle = bundle | {"deadline_s": limit}
            start, res, info = time.time(), None, {"status": "crashed", "cost_complete": False}
            record = self.store.open_job(t, kind, key, bundle)
            try:
                with clock.still() as ran:
                    res = self.transport.run(key, bundle, limit, **options)
                    ran.append(res.get("ran_s", 0.0))
                info = {"status": "ok", "job": res.get("job"), "node": res["node"], "cores": res["cores"],
                        "core_hours": res["cores"] * res["job_s"] / 3600, "busy_core_hours": res["busy_core_s"] / 3600}
                return res
            except (ClusterUnavailable, JobFailed) as e:
                info = {"status": type(e).__name__, "job": e.job, "error": str(e)[-500:], "cost_complete": e.job is None}
                log.warning("%s: %s", key, info["error"])
                limit = min(limit, clock.left() - 60)             # what is left for the second attempt
                if isinstance(e, ClusterUnavailable) or kind in ("trial", "bench"):
                    raise
                if attempt == 2 or limit < LEAST_JOB_S:
                    if e.state in CLUSTER_FAULT:     # the node's fault, not the entries': the stage is done again later
                        raise ClusterUnavailable(f"{key}: {e}") from e
                    raise
            finally:
                self.store.close_job(t, record, res, seconds=round(time.time() - start, 1), **info)

    def _space_after(self, side, before):
        """What a side changed in its kb/ since the snapshot before, it used."""
        root = self.side[side] / "kb"
        kb.tidy(root)
        kb.used([p for p, v in kb.snapshot(root).items() if before.get(p) != v], root, self.state["round"], self.state["kb_used"][side])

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

    def _show(self, inbox, classes=None):
        """The table, or the pages of these types only, and the list of the types."""
        for name, content in table.files(self.table(), classes).items():
            write(inbox / "table" / name, content)
        write(inbox / "types.csv", views.types(self.types, self.lib))

    # ---------- stage 1: the Meta-Agent plans ----------
    def league(self):
        """What check_plan needs to know of the league: what each side may work against. A problem counts once its solver has run."""
        page = self.table()
        return {c: {"algorithm": [p for p in page.hardest(c) if not self.book.pending(p)], "problem": page.strongest(c)} for c in self.types.open()}

    def _files_of(self, entry_id):
        """Every file the Meta-Agent has to read to judge an entry: with the entry that defines a type, also the type's. Where
        it has judged the parent, one file with every change against the parent's code stands for the code."""
        lib = self._lib_of(entry_id)
        dirs, parent = [lib.dir(entry_id)], lib.cards[entry_id]["parent"]
        if parent in self.state["judged"]:
            write(self.meta / "inbox" / "changes" / f"{entry_id}.diff", lib.changes(entry_id))
            return [p.as_posix() for p in sorted(dirs[0].iterdir()) if p.is_file() and p.suffix != ".py"] + [f"inbox/changes/{entry_id}.diff"]
        if self._defines(entry_id):
            cls = ids.class_of(entry_id)
            dirs += [self.types.dir(cls), *(self.lib["algorithm"].dir(i) for i, c in self.lib["algorithm"].cards.items()
                                            if c["class"] == cls and c["mode"] == "seed")]
        return [p.as_posix() for d in dirs for p in sorted(d.rglob("*")) if p.is_file()]

    def _plan(self):
        s, t, inbox, out = self.state, self.state["round"], self.meta / "inbox", self.meta / "outbox"
        empty_dir(inbox)
        empty_dir(out)
        self._show(inbox)
        write_yaml(inbox / "reports.yaml", s["reports"])
        write(inbox / "last_plan.json", json.dumps(s["plan"], indent=1))
        waiting = {r[side] for r in self.rows for side in SIDES} - set(s["judged"])                                # each side adds one entry a round
        to_judge = [i for side in SIDES for i in sorted(waiting) if self.lib[side].playable(i)]
        minutes = self.cfg["minutes"]["meta"]
        clock = Clock(minutes * 60)
        if self._due("meta"):                                    # it keeps no notes: a new conversation reads the table afresh
            self._renew("meta")
        league = self.league()
        task = tasks.meta(t, self.cfg, {side: self.lib[side].root.as_posix() for side in SIDES},
                          {f"{i} (defines the type {ids.class_of(i)})" if self._defines(i) else i: self._files_of(i) for i in to_judge},
                          minutes, resumed=self.agents.has_session(self._session(self.meta)))
        options = {"readable": [self.lib[side].root for side in SIDES], "writable": ("outbox",)}
        self.call("meta", self.meta, task, clock, **options)
        answer = read_json(out / "plan.json", {})
        errors, plan = governance.check_plan(answer, league, self.cfg, s["plan"], to_judge)
        first_errors = errors
        if errors:                                               # sent back once; verdicts missing then wait for the next round
            clock = Clock(max(clock.left(), self.cfg["minutes"]["plan_again"] * 60))
            again = tasks.plan_back(errors, clock.left() / 60)
            if not self.agents.has_session(self._session(self.meta)):        # the first call never got going
                again += "\nThis was the task:\n\n" + task
            self.call("meta", self.meta, again, clock, name="meta_again", **options)
            answer = read_json(out / "plan.json", {})
            errors, plan = governance.check_plan(answer, league, self.cfg, s["plan"], to_judge)

        answer = answer if isinstance(answer, dict) else {}
        verdicts, open_to_verdict = [], {*to_judge, *self.lib["problem"].cards, *self.lib["algorithm"].cards}   # any entry, judged again
        for v in items(answer, "verdicts"):
            v = v if isinstance(v, dict) else {}
            entry_id, fair, reason = str(v.get("id")), v.get("legitimate"), governance.text(v.get("reason"), 600)
            if entry_id in self.types.own and entry_id in self.types.open() and fair is False and reason:
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                self._close_type(entry_id, reason)
                continue
            if entry_id in open_to_verdict and isinstance(fair, bool) and reason:
                open_to_verdict.remove(entry_id)
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                if fair != self._lib_of(entry_id).playable(entry_id) and ids.class_of(entry_id) in self.types.open():
                    self._lib_of(entry_id).update(entry_id, f"league: {reason}", status="active" if fair else "rejected")
        s["judged"] = sorted({*s["judged"], *(v["id"] for v in verdicts if v["id"] not in self.types.own)})
        if verdicts:                                             # they may have closed the type or thrown out a target
            _, plan = governance.check_plan(answer, self.league(), self.cfg, s["plan"])
        for side, cls in plan["pages"].items():
            if cls:
                s["chosen"][side].setdefault(cls, []).append(t)
        for side in SIDES:
            self.lib[side].rebuild_index()
        s["plan"] = plan
        s["record"] |= {"verdicts": verdicts, "plan_errors": first_errors, "plan_errors_after_return": errors if first_errors else []}

    def _defines(self, entry_id):
        cls = ids.class_of(entry_id)
        return entry_id.startswith("PRB") and cls in self.types.own and entry_id == min(
            i for i in self.lib["problem"].cards if ids.class_of(i) == cls)

    def _close_type(self, cls, reason):
        """Faulty rules cannot be mended, because earlier scores rest on them. Nothing of the type plays any more."""
        self.types.close(cls, reason)
        for side in SIDES:
            for i in [i for i in self.lib[side].cards if ids.class_of(i) == cls and self.lib[side].playable(i)]:
                self.lib[side].update(i, f"type closed: {reason}", status="rejected")

    # ---------- stage 2: both generators write ----------
    def _write(self):
        s, keep = self.state, (self.cfg["minutes"]["match"] + self.cfg["minutes"]["repair"]) * 60
        start, seconds = time.time(), min(self.cfg["minutes"]["write"] * 60, self.clock.left() - keep)
        s["record"]["trials"], s["record"]["benches"] = {side: [] for side in SIDES}, {}
        with cf.ThreadPoolExecutor(2) as ex:
            used = [job.result() for job in [ex.submit(self._generate, side, seconds) for side in self._writers()]]
        self.clock.skip(time.time() - start - max(used, default=0.0))                   # the round goes by the side that needed longer

    def _generate(self, side, seconds):
        """A side writes its entry; returns the seconds it needed without its waiting for the cluster."""
        s, d, other, t = self.state, self.side[side], OTHER[side], self.state["round"]
        start, clock = time.time(), Clock(seconds)
        empty_dir(d / "inbox")
        (d / "outbox").mkdir(exist_ok=True)                      # a draft that was not entered is still there, to go on with
        plan, cls, page = s["plan"], s["plan"]["pages"][side], self.table()
        self._show(d / "inbox", [cls] if cls else [])
        for i in plan["metric"][side]:                          # each side sees its targets' code, but no solver.py
            self.lib[other].export(i, d / "inbox" / "targets")
        if side == "algorithm":                                  # the problem side has them in its own library
            self.types.export(d / "inbox" / "types")
        feedback = {"not_accepted": s["reports"][side]["errors"],
                    "illegitimate": [{"id": v["id"], "reason": v["reason"]} for v in s["record"].get("verdicts", []) if not v["legitimate"]]}
        if any(feedback.values()):
            write_yaml(d / "inbox" / "feedback.yaml", {k: v for k, v in feedback.items() if v})
        c = s["conversations"][side]
        if c["window"] and c["context"] > 0.8 * c["window"]:     # it should have handed over in a reflection by now
            self._renew(side)
        resumed = self.agents.has_session(self._session(d))
        notes, before, refused = kb.tidy(d / "kb"), kb.snapshot(d / "kb"), skills.read(d / "kb" / "skills")[1]
        desk, bench = TrialDesk(self, side, t, clock), BenchDesk(self, side, t, clock)
        about = (self.types.title(cls), self.types.structure(cls), side == "problem" or bool(page.written(cls))) if cls else None
        options = {"tool": {"trial": desk, "pick": desk.pick, "bench": bench}}
        res = self.call(f"{side}_generator", d, tasks.generator(side, t, plan, self.cfg, (notes, refused), clock.left() / 60, about,
                                                                resumed=resumed, heir=s["conversations"][side]["heir"]), clock, **options)
        done = -1
        while res.status == "ok" and done < len(desk.log) < desk.need and clock.left() > LEAST_TO_GO_ON_S:
            done = len(desk.log)                                 # it stopped before its trials were done: once more, as long as it helps
            res = self.call(f"{side}_generator", d, tasks.go_on(done, desk.need, clock.left() / 60), clock, name=f"{side}_generator_on", **options)
        desk.put(desk.best(), card=False)                        # the entry, as its trial ran it
        self._space_after(side, before)
        s["record"]["trials"][side], s["record"]["benches"][side] = desk.log, bench.used
        return time.time() - start - clock.waited

    # ---------- stage 3: checks, one repair, admission ----------
    def _best(self, side):
        """The trial whose version is the entry."""
        return next((e for e in reversed(self.state["record"]["trials"][side]) if e["best"]), None)

    def _entry(self, side):
        """(the entry of the round as it stands in outbox/ or None, problems)"""
        best = self._best(side)
        return outbox.read_entry(side, (self.side[side] / "outbox").resolve(), best["entry"], self.lib[side]) if best else (None, [])

    def _refusal(self, side, x):
        """Why the entry of the round is not accepted, whatever the contract test would say; None if nothing speaks against it."""
        plan, done, cfg, best = self.state["plan"], len(self.state["record"]["trials"][side]), self.cfg["trial"], self._best(side)
        if done < plan["trials"][side]:
            return f"{done} of the {plan['trials'][side]} trials were done; the draft stays in outbox/ to go on with"
        why = outbox.off_plan(side, x, plan) if x else None
        return why or unfit(side, best, cfg, plan["new_type"]) or (
            "its weighted gap was not lower than that of the best algorithms so far beyond noise" if side == "algorithm" and not best["better"] else None)

    @staticmethod
    def _kind_of(x):
        card = x["card"] if isinstance(x["card"], dict) else {}
        return str(card.get("class")), "type" in card

    def _admit(self):
        s, record = self.state, self.state["record"]
        drafts, problems = {side: [] for side in SIDES}, {side: [] for side in SIDES}
        for side in self._writers():
            x, problems[side] = self._entry(side)
            why = self._refusal(side, x)
            drafts[side] = [x] if x and not why else []
            problems[side] += [f"{x['name']}: {why}" if x else why] if why else []
        passed = {side: {} for side in SIDES}
        failed = record["first_check_failures"] = self._check(1, drafts, passed)
        clock = Clock(min(self.cfg["minutes"]["repair"] * 60, self.clock.left() - (self.cfg["minutes"]["match"] + 2) * 60))
        if any(failed.values()) and clock.left() > 60:
            with cf.ThreadPoolExecutor(2) as ex:
                for job in [ex.submit(self.call, f"{side}_generator", self.side[side],
                                      tasks.repair(failed[side], clock.left() / 60), clock,
                                      name=f"{side}_generator_repair") for side in SIDES if failed[side]]:
                    job.result()
            again = {side: [x for x in [self._entry(side)[0]] if x and x["name"] in failed[side]] for side in SIDES}
            for side in SIDES:                                   # a repair mends the entry; it does not make another one
                was = {x["name"]: self._kind_of(x) for x in drafts[side]}
                problems[side] += [f"{x['name']}: the repair changed its type, which it may not" for x in again[side] if self._kind_of(x) != was.get(x["name"])]
                again[side] = [x for x in again[side] if self._kind_of(x) == was.get(x["name"])]
            record["second_check_failures"] = self._check(2, again, passed)
        second = record.get("second_check_failures", {side: {} for side in SIDES})

        s["reports"], record["new_entries"], record["new_types"] = {}, {}, []
        for side in SIDES:
            lib, new = self.lib[side], []
            for x in passed[side].values():
                new.append(self._enter(side, x, s["round"]))
                record["new_types"] += [x["card"]["class"]] if "type" in x["card"] and side == "problem" else []
            s["reports"][side] = {"entered": next(iter(new), None), "errors": problems[side] + [
                f"{n}: {x}" for n, e in failed[side].items() if n not in passed[side] for x in second[side].get(n, e)], "trials": [{k: e[k] for k in ("trial", "parent", "change", "result", "best")} for e in record["trials"][side]]}
            if new:
                empty_dir(self.side[side] / "outbox")
            record["new_entries"][side] = new
            kb.used([p for i in new for part in lib.cards[i].get("modules", {}).values() for p in part], self.side[side] / "kb",
                    s["round"], s["kb_used"][side])
        for side in SIDES:
            self.lib[side].rebuild_index()

    def _check(self, attempt, drafts, passed):
        """Local checks, then the contract test on the cluster. Fills `passed`, returns the errors of the rest."""
        failed, entries = {side: {} for side in SIDES}, {}
        n = sum(self.cfg["instances"]["pools"].values())
        for side in SIDES:
            for x in drafts[side]:
                errors = lint.check_draft(side, x, self.lib[side], self.types, self.cfg["new_types"])
                if errors:
                    failed[side][x["name"]] = errors
                else:                                            # a problem is tested on the instances it will always have
                    entries[f"{side}/{x['name']}"] = side, x | {"seeds": instances.new_seeds(n if side == "problem" else 2)}
        if not entries:
            return failed
        limit = min(240, max(60, self.clock.left() - self.cfg["minutes"]["match"] * 60))
        bundle = {"mode": "check", "entries": [{"key": k, "side": side, "seeds": x["seeds"]} | self._check_bundle(side, x) for k, (side, x) in entries.items()]}
        try:
            checks = self.job("check", f"r{self.state['round']:05d}c{attempt}", bundle, limit, cores=len(entries))["checks"]
        except JobFailed:
            checks = {}
        for k, (side, x) in entries.items():
            r = checks.get(k, {"status": "failed", "error": "the test job broke down while this entry was in it"})
            if r["status"] == "ok":
                passed[side][x["name"]] = x | {"checks": r["info"]}
            else:
                failed[side][x["name"]] = [r["error"]]
        return failed

    def _check_bundle(self, side, x):
        """An algorithm is tested on instances of the heaviest problem it played in its trial."""
        b = draft_bundle(side, x, self.types)
        if side == "problem":
            return b
        trial = self._best(side)
        return b | {"sample": self.lib["problem"].code(trial["played"][0])}

    # ---------- stage 4: the blanks of the table ----------
    def _play(self):
        s, t, page = self.state, self.state["round"], self.table()
        classes = self.types.open() if t == 0 else [c for c in dict.fromkeys([*s["plan"]["pages"].values(), *s["record"]["new_types"]]) if c]
        blanks, solvers = page.blanks(*classes), [x for c in classes for p in page.entries("problem", c) for x in self.book.pending(p)]
        rows, solved = self._match(blanks, solvers) if blanks or solvers else ([], [])
        self.book.note(solved)
        scored = [r for r in rows if r["status"] in table.SCORED]           # the rest stays blank, for the next time
        self.rows += scored
        self.store.record("results", t, scored)
        s["record"]["match"] = {"runs": len(scored), "left_blank": sum(len(keys) for _, _, keys in blanks) - len(scored),
                                "why_blank": sorted({f"{r['status']}: {r.get('error')}"[:200] for r in rows if r not in scored})[:5],
                                "solver_runs": sum(r["status"] == "ok" for r in solved), "solver_runs_failed": sum(r["status"] not in ("ok", "not_run") for r in solved)}
        if blanks:
            s["rounds_without_scores"] = 0 if scored else s["rounds_without_scores"] + 1
        if s["rounds_without_scores"] >= 3:
            raise NoScores(f"rounds {t - 2} to {t}")

    def _match(self, blanks, solvers):
        """Runs solvers [book.pending()] and blanks [(problem, algorithm, keys)], in this order, as far as the time goes.
        Returns the rows of the blanks and those of the solvers."""
        limit = max(120, min(self.cfg["minutes"]["match"] * 60, self.clock.left() - 90))    # 90 s: the start of a job
        problems, theirs = dict.fromkeys([*(x["problem"] for x in solvers), *(p for p, _, _ in blanks)]), {x["problem"] for x in solvers}
        bundles = {p: self.bundle("problem", p) for p in problems}
        runs = [{"problem": p, "algorithm": a, "key": k} for p, a, keys in blanks for k in keys]
        bundle = {"mode": "play", "runs": [x | {"algorithm": f"{SOLVER} of {x['problem']}"} for x in solvers] + runs,
                  "instances": {p: self.book.instances(p) for p in problems},
                  "problems": {p: {k: v for k, v in b.items() if k != "solver"} for p, b in bundles.items()},
                  "algorithms": {a: {"code": self.lib["algorithm"].code(a)} for a in dict.fromkeys(a for _, a, _ in blanks)} |
                                {f"{SOLVER} of {p}": {"code": bundles[p]["solver"], "solver": True} for p in theirs}}
        t = self.state["round"]
        try:
            res = self.job("match", f"r{t:05d}m", bundle, limit, cores=len(bundle["runs"]))
        except JobFailed:
            return [r | {"status": "not_run", "error": "the match job broke down"} for r in runs], [x | {"status": "not_run"} for x in solvers]
        n = len(solvers)
        return [{"round": t, **r} for r in res["runs"][n:]], res["runs"][:n]

    # ---------- stage 5: each side reflects and consolidates ----------
    def _reflect(self):
        """Each side reflects on its trials and the match and consolidates its kb/, in the conversation it wrote them in."""
        s, t = self.state, self.state["round"]
        rows = [r for r in self.rows if r["round"] == t]
        clock = Clock(min(self.cfg["minutes"]["reflect"] * 60, self.clock.left()))
        s["record"]["scratch_deleted"] = {}
        for side in SIDES:                                       # scratch/ is cleaned every round, whoever played
            s["record"]["scratch_deleted"][side] = kb.clean_scratch(self.side[side] / "kb", s["kb_used"][side], t,
                                                                   self.cfg["kb"]["scratch_rounds"])
        if t == 0 or clock.left() < 60 or not (rows or any(s["record"]["trials"].values())):      # round 0 plays the seeds, nobody's work
            return
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._look_back_on, side, rows, clock) for side in SIDES]:
                job.result()

    def _look_back_on(self, side, rows, clock):
        s, t, d, other = self.state, self.state["round"], self.side[side], OTHER[side]
        classes = [c for c in [s["plan"]["pages"][side], *(s["record"]["new_types"] if side == "problem" else [])] if c in self.types.open()]
        empty_dir(d / "inbox")
        self._show(d / "inbox", classes)
        for c in classes:
            write(d / "inbox" / "results" / f"{c}.csv", views.per_instance([r for r in rows if ids.class_of(r["problem"]) == c], self.book, self.types.sign(c)))
        for i in s["record"]["new_entries"][other]:
            if ids.class_of(i) in classes:
                self.lib[other].export(i, d / "inbox" / "opponent")
        write_yaml(d / "inbox" / "trials.yaml", [{k: v for k, v in e.items() if k != "hash"} for e in s["record"]["trials"][side]])
        write(d / "inbox" / "health.md", kb.health(d / "kb", s["kb_used"][side], t, self.cfg, s["record"]["scratch_deleted"].get(side, []),
                                                   skills.read(d / "kb" / "skills")[1]))
        before, handover = kb.snapshot(d / "kb"), self._due(side)
        self.call(f"{side}_generator", d, tasks.reflect(side, t, clock.left() / 60, bool(handover)), clock, name=f"{side}_reflect")
        if handover:
            self._renew(side, heir=True)
        self._space_after(side, before)

