"""The round: plan -> write -> admit -> play.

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

from . import governance, ids, kb, lint, outbox, tasks, views
from .agents import AgentsUnavailable
from .classes import REGISTRY
from .files import empty_dir, now, read_json, write, write_yaml
from .governance import items
from .library import OTHER, SIDES, Library, code_hash
from .transport import ClusterUnavailable, JobFailed
from .trial import SEED_BELOW, ExperimentDesk, TrialDesk

log = logging.getLogger("seos")
FORMAT = 3                      # of the state; a run of another format cannot be continued
STAGES = ("plan", "write", "admit", "play")
RETRY_AGENT_S = 30
LEAST_JOB_S = 100
LIST_LIMIT = 20                 # entries of one kind listed in a task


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
        self.cfg, self.sealed = store.settings()
        self.load()

    def load(self):
        """Everything in memory comes from world/, so this also follows a restore."""
        w = self.store.world
        self.meta = w / "meta"
        self.side = {s: w / f"{s}_side" for s in SIDES}
        self.lib = {s: Library(self.side[s] / "library", s) for s in SIDES}
        self.state, self.rows = self.store.load_state(), self.store.read("results")

    # ---------- life of a run ----------
    def seed(self, seeds_dir):
        """Fill both libraries. Round 0 plays the seeds against each other, so it starts at the last stage."""
        for side in SIDES:
            for d in sorted((pathlib.Path(seeds_dir) / f"{side}s").iterdir()):
                card, code, readme = outbox.read_entry(side, d)
                errors = lint.check_draft(side, card, code, readme, self.lib[side], self.sealed)
                if errors:
                    raise ValueError(f"seed {d.name}: {errors}")
                self.lib[side].add(card, code, readme, 0, "seed", None, {})
            self.lib[side].rebuild_index()
        plan = {k: v[0] for k, v in self.cfg["plan"].items()} | {
            "third_evaluation": True, "classes": list(REGISTRY), "writers": list(SIDES), "requests": {s: [] for s in SIDES}}
        self.state = self._new_round(0) | {
            "format": FORMAT, "stage": "play", "plan": plan, "previous": {s: [] for s in SIDES}, "called": {s: [] for s in SIDES},
            "rosters": {s: sorted(self.lib[s].cards) for s in SIDES},
            "fielded": {s: {c: self._seeds(s, c) for c in REGISTRY} for s in SIDES},          # latest entries per class
            "issues": {"open": [], "closed": [], "count": 0}, "replies": {s: [] for s in SIDES}, "last_review": 0, "review_next": False,
            "feedback": {s: {"not_accepted": []} for s in SIDES}, "rounds_without_scores": 0,
            "elapsed_s": 0.0, "snapshots_until_s": 0.0,
            "judged": [i for s in SIDES for i in self.lib[s].cards]}             # seeds are ours
        self.store.save_state(self.state)
        self.store.commit("seeded")

    @staticmethod
    def _new_round(t):
        return {"round": t, "stage": "plan", "used_s": 0.0, "record": {"round": t, "started": now(), "seconds": {}, "agents": {}}}

    def step(self):
        """Run the next stage and commit it."""
        s = self.state
        t, stage, start = s["round"], s["stage"], time.time()
        self.deadline = start - s["used_s"] + self.cfg["round_minutes"] * 60       # pauses between stages do not count
        {"plan": self._plan, "write": self._write, "admit": self._admit, "play": self._play}[stage]()
        took = time.time() - start
        s["record"]["seconds"][stage] = round(took, 1)
        s["used_s"] += took
        s["elapsed_s"] += took
        tags = []
        if stage == "play":
            tags = self._close_round()
        else:
            s["stage"] = STAGES[STAGES.index(stage) + 1]
        self.store.save_state(s)
        self.store.commit(f"round {t}: {stage}", tags)
        if stage == "play":
            self.store.pack(before=t + 1)
        log.info("round %d: %s done in %.1f min", t, stage, took / 60)
        paid = self.store.costs(t) if stage == "play" else {}
        if paid:
            log.info("round %d cost $%.2f (%s); the run so far $%.2f", t, sum(a["usd"] for a in paid.values()),
                     ", ".join(f"{name} {a['usd']:.2f}" for name, a in paid.items()), self.store.spent()["usd"])

    def _close_round(self):
        """Evidence, indexes and records of a finished round; returns the tags for its commit."""
        s, t, before, after = self.state, self.state["round"], self.state["snapshots_until_s"], self.state["elapsed_s"]
        self.store.record("rounds", t, [s["record"] | {k: s[k] for k in ("plan", "rosters", "called", "replies")}])
        for side in SIDES:
            fair = [r for r in self.rows if self.lib[OTHER[side]].playable(r[OTHER[side]])]
            self.lib[side].set_evidence(views.evidence(fair, side, OTHER[side]))
            self.lib[side].rebuild_index()
        step = self.cfg["snapshot_every_hours"]
        marks = {*self.cfg["snapshot_hours"], *range(step, int(after / 3600) + 1, step)}
        hours = [h for h in sorted(marks) if before < h * 3600 <= after or h == t == 0]
        if hours:
            self.store.record("snapshots", t, [{"version": f"hour-{h:03d}", "round": t, "hours": round(after / 3600, 2), "time": now(),
                                             **self.store.spent()} for h in hours])
        s |= self._new_round(t + 1) | {"snapshots_until_s": after}
        return [f"round-{t:05d}", *(f"hour-{h:03d}" for h in hours)]

    # ---------- shared ----------
    def _seeds(self, side, cls):
        return sorted(i for i, c in self.lib[side].cards.items() if c["mode"] == "seed" and c["class"] == cls and self.lib[side].playable(i))

    def _latest(self, side, classes):
        """What a side fielded last in each class, or its seeds if nothing of that may play any more."""
        return [i for c in classes for i in ([i for i in self.state["fielded"][side].get(c, []) if self.lib[side].playable(i)]
                                             or self._seeds(side, c))]

    def _idle(self):
        """Rounds since each class was last played, counted up to the round that is being planned."""
        last = {}
        for r in self.rows:
            last[ids.class_of(r["problem"])] = r["round"]
        return {c: self.state["round"] - last.get(c, 0) for c in REGISTRY}

    def _yardstick(self):
        new = {r["round"]: set(r["rosters"]["algorithm"]) for r in self.store.read("rounds")}
        seeds = {i for c in REGISTRY for i in self._seeds("algorithm", c)}
        return views.table(views.YARDSTICK_FIELDS, views.yardstick(self.rows, self.legitimate, seeds, new)[-80:])

    def legitimate(self, row):
        return self.lib["problem"].playable(row["problem"]) and self.lib["algorithm"].playable(row["algorithm"])

    def _lib_of(self, entry_id):
        return self.lib["problem" if entry_id.startswith("PRB") else "algorithm"]

    def call(self, role, cwd, task, until, name=None, **options):
        """One agent call with its prompts, transcript and cost on record. No answer: it is tried again, and once
        more if the service answers a simple question. If it still fails, the fault lies in this call, not in the
        service: it counts as cut short, and the round goes on."""
        t, name = self.state["round"], name or role
        for attempt in (1, 2, 3):
            d = self.store.open_call(t, name)
            res = self.agents.call(role, cwd, task, d, max(30, until - time.time()), **options)
            info = {"status": res.status, "seconds": res.seconds, "usd": res.usd, "tokens": res.tokens, "models": res.models,
                    "cost_complete": res.cost_complete, "error": res.error}
            self.store.close_call(t, d, info)
            log.info("%s: %s, %.0f s, $%.3f %s", name, res.status, res.seconds, res.usd, res.error)
            if res.status != "unavailable":
                self.state["record"]["agents"][name] = {k: info[k] for k in ("status", "seconds", "usd")}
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
                if isinstance(e, ClusterUnavailable) or kind in ("trial", "experiment") or attempt == 2 or limit < LEAST_JOB_S:
                    raise
            finally:
                self.store.close_job(t, record, res, seconds=round(time.time() - start, 1), **info)

    # ---------- stage 1: the Meta-Agent plans ----------
    def _plan(self):
        s, t, inbox, out = self.state, self.state["round"], self.meta / "inbox", self.meta / "outbox"
        empty_dir(inbox)
        empty_dir(out)
        played = s["rosters"]                                    # of the previous round
        write(inbox / "scores.csv", views.scores([r for r in self.rows if r["round"] == t - 1], self.legitimate))
        write(inbox / "history.csv", views.history(self.rows, self.legitimate))
        idle, gov = self._idle(), self.cfg["governance"]
        write(inbox / "yardstick.csv", self._yardstick())
        write(inbox / "classes.csv", views.class_overview(idle, self.lib, {c: self._seeds("algorithm", c) for c in REGISTRY}))
        write(inbox / "experiments.csv", views.experiments(self.store.read("experiments")))
        write_yaml(inbox / "issues.yaml", {k: s["issues"][k] for k in ("open", "closed")})
        write_yaml(inbox / "replies.yaml", s["replies"])
        write_yaml(inbox / "last_plan.yaml", s["plan"] | {"opponents": s["called"]})
        write(inbox / "activity.csv", views.activity(self.store.read("rounds"), SIDES))
        write_yaml(inbox / "rosters.yaml", played)
        notes = kb.rebuild_index(self.meta / "kb")
        judged, has_played = set(s["judged"]), {r[side] for r in self.rows for side in SIDES}
        to_judge = newest([[c for i, c in self.lib[side].cards.items() if i in has_played - judged] for side in SIDES], self.cfg["judge_at_once"])
        publishable = newest([[c for i, c in self.lib[side].cards.items() if i in judged and c["status"] == "active"
                               and c["evidence"].get("runs", 0) >= self.cfg["publish_min_runs"]] for side in SIDES], LIST_LIMIT)
        review = s["review_next"] or t - s["last_review"] >= gov["review_every"]
        waiting = [f"{c} ({n - 1} rounds)" for c, n in idle.items() if n > gov["idle_rounds"]]
        alerts = f"\nNot played for a long time: {', '.join(waiting)}.\n" if waiting else ""
        minutes = self.cfg["minutes"]["review" if review else "meta"]
        end, allowed = time.time() + minutes * 60, self.cfg["experiment"]["per_review" if review else "per_round"]
        desk = ExperimentDesk(self, t, allowed, end)
        task = tasks.meta(t, self.cfg, {side: self.lib[side].root.as_posix() for side in SIDES}, to_judge, publishable,
                          s, review, alerts, allowed, minutes, notes)
        options = {"readable": [self.lib[side].root for side in SIDES], "tool": ("experiment", desk)}
        self.call("meta", self.meta, task, end, **options)
        missing = self._left_undone(out, to_judge)
        if missing and end - time.time() > 60:                   # once; what is missing then waits for the next round
            self.call("meta", self.meta, tasks.unfinished(missing, (end - time.time()) / 60) + task, end, name="meta_again", **options)
        kb.rebuild_index(self.meta / "kb")
        if desk.done:
            self.store.record("experiments", t, desk.done)

        answer = read_json(out / "plan.json", {})
        answer = answer if isinstance(answer, dict) else {}
        s["plan"] = plan = governance.read_plan(answer, s["plan"], self.cfg, idle)
        s["issues"], issue_changes = governance.update_issues(s["issues"], answer, t, gov["max_issues"])
        s["review_next"], s["last_review"] = answer.get("review_next") is True, t if review else s["last_review"]
        verdicts, open_to_verdict = [], {*to_judge, *played["problem"], *played["algorithm"]}
        for v in items(answer, "verdicts"):
            v = v if isinstance(v, dict) else {}
            entry_id, fair, reason = str(v.get("id")), v.get("legitimate"), str(v.get("reason") or "")[:600]
            if entry_id in open_to_verdict and isinstance(fair, bool) and reason:
                open_to_verdict.remove(entry_id)
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                if fair != self._lib_of(entry_id).playable(entry_id):
                    self._lib_of(entry_id).update(entry_id, f"Meta-Agent: {reason}", status="active" if fair else "rejected")
        s["judged"] = sorted({*s["judged"], *(v["id"] for v in verdicts)})
        published = [i for i in publishable if i in items(answer, "publish") and self._lib_of(i).playable(i)]
        for entry_id in published:
            self._lib_of(entry_id).update(entry_id, "Meta-Agent approved publication", status="published")
        for side in SIDES:
            self.lib[side].rebuild_index()
        s["previous"] = {side: self._latest(side, plan["classes"]) for side in SIDES}
        s["called"] = {side: list(dict.fromkeys(
            i for i in governance.opponents(answer) if self.lib[side].playable(i)
            and ids.class_of(i) in plan["classes"] and i not in s["previous"][side]))[:gov["max_opponents"]] for side in SIDES}
        s["record"] |= {"reasons": str(answer.get("reasons", "no usable plan was received"))[:2000],
                        "verdicts": verdicts, "published": published, "review": review, "issues": issue_changes,
                        "experiments": len(desk.done)}

    def _left_undone(self, out, to_judge):
        """The duties code can check: a plan, verdicts, and a word on every issue that was due."""
        answer = read_json(out / "plan.json")
        if not isinstance(answer, dict):
            return ["a readable outbox/plan.json"]
        named = {k: {str(x.get("id")) for x in items(answer, k) if isinstance(x, dict)} for k in ("verdicts", "issues")}
        due = [i["id"] for i in self.state["issues"]["open"] if i["check_round"] <= self.state["round"] and i["id"] not in named["issues"]]
        unjudged = [i for i in to_judge if i not in named["verdicts"]]
        return ([f"verdicts on {', '.join(unjudged)}"] if unjudged else []) + ([f"the result of the check that was due for {', '.join(due)}"] if due else [])

    # ---------- stage 2: both generators write ----------
    def _write(self):
        s, keep = self.state, (self.cfg["minutes"]["match"] + 2) * 60              # two minutes for the checks
        end = min(time.time() + s["plan"]["generation_minutes"] * 60, self.deadline - keep)
        s["record"]["trials"] = {}
        for side in SIDES:                                       # a side that pauses must not field its last outbox again
            empty_dir(self.side[side] / "outbox")
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._generate, side, end) for side in s["plan"]["writers"]]:
                job.result()

    def _generate(self, side, end):
        s, d, opp = self.state, self.side[side], OTHER[side]
        empty_dir(d / "inbox")
        opponents = s["previous"][opp] + s["called"][opp]
        for i in opponents:                                      # symmetric: each side sees the other's code
            self.lib[opp].export(i, d / "inbox" / "opponent")
        last = {ids.class_of(r["problem"]): r["round"] for r in self.rows}
        write(d / "inbox" / "scores.csv", views.scores(
            [r for r in self.rows for c in [ids.class_of(r["problem"])] if c in s["plan"]["classes"] and r["round"] == last[c]], self.legitimate))
        write(d / "inbox" / "yardstick.csv", self._yardstick())
        brief = self.meta / "outbox" / f"to_{side}_side.md"
        write(d / "inbox" / "brief.md", brief.read_text(encoding="utf-8", errors="replace")[:8000] if brief.exists()
              else "No message from the Meta-Agent this round.\n")
        write_yaml(d / "inbox" / "feedback.yaml", s["feedback"][side] | {
            "illegitimate": [{"id": v["id"], "reason": v["reason"]} for v in s["record"]["verdicts"] if not v["legitimate"]]})
        notes = kb.rebuild_index(d / "kb")
        desk = TrialDesk(self, side, s["round"], opponents, s["plan"]["trials"], end)
        self.call(f"{side}_generator", d, tasks.generator(side, s["round"], s["plan"], self.cfg, notes, (end - time.time()) / 60),
                  end, tool=("trial", desk))
        kb.rebuild_index(d / "kb")
        s["record"]["trials"][side] = desk.used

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
                                      name=f"{side}_generator_repair", writable=("outbox",)) for side in SIDES if failed[side]]:
                    job.result()
            again = {side: [x for x in outbox.read_roster(side, out[side], self.lib[side], s["plan"])[1] if x["name"] in failed[side]]
                     for side in SIDES}
            record["second_check_failures"] = self._check(2, again, passed)

        s["rosters"], s["replies"], s["feedback"], record["library_changes"] = {}, {}, {}, {}
        record["new_entries"], record["not_delivered"] = {}, {}
        for side in SIDES:
            lib, new, wrote = self.lib[side], [], side in s["plan"]["writers"]
            for x in passed[side].values():
                if not lib.find_hash(code_hash(x["code"])):      # the same code may come twice in one round
                    new.append(lib.add(x["card"], x["code"], x["readme"], s["round"], x["mode"], x["parent"], x["checks"]))
            changes, refused = outbox.tidy(side, out[side], lib, self.sealed)
            rewritten = {x["id"] for x in changes if x.get("readme")}              # the Meta-Agent judges these once more
            s["judged"] = [i for i in s["judged"] if i not in rewritten]
            roster = s["rosters"][side] = list(dict.fromkeys(selected[side] + new))
            classes = [ids.class_of(i) for i in roster]
            s["fielded"][side] |= {c: [i for i in roster if ids.class_of(i) == c] for c in classes}
            s["replies"][side] = outbox.read_replies(out[side], s["plan"]["requests"][side]) if wrote else []
            s["feedback"][side] = {"not_accepted": [
                {"entry": n, "errors": e, "outcome": "accepted after repair" if n in passed[side] else "not accepted"}
                for n, e in failed[side].items()] + [{"errors": [e], "outcome": "ignored"} for e in problems[side] + refused]}
            record["new_entries"][side], record["library_changes"][side] = new, changes
            record["not_delivered"][side] = [c for c in s["plan"]["classes"] if c not in classes] if wrote else []
            lib.rebuild_index()

    def _check(self, attempt, drafts, passed):
        """Local checks, then the contract test on the cluster. Fills `passed`, returns the errors of the rest."""
        failed, entries = {side: {} for side in SIDES}, {}
        for side in SIDES:
            for x in drafts[side]:
                errors = lint.check_draft(side, x["card"], x["code"], x["readme"], self.lib[side], self.sealed)
                if not errors and x["card"]["class"] not in self.state["plan"]["classes"]:
                    errors = [f"{x['card']['class']} is not in play this round"]
                if errors:
                    failed[side][x["name"]] = errors
                else:
                    entries[f"{side}/{x['name']}"] = (side, x)
        if not entries:
            return failed
        limit = min(240, max(60, self.deadline - time.time() - self.cfg["minutes"]["match"] * 60))
        bundle = {"mode": "check", "seeds": [secrets.randbelow(SEED_BELOW) for _ in range(2)],
                  "entries": [{"key": k, "side": side, "class": x["card"]["class"], "code": x["code"]}
                              for k, (side, x) in entries.items()]}
        try:
            checks = self.job("check", f"r{self.state['round']:05d}c{attempt}", bundle, limit)["checks"]
        except JobFailed:
            checks = {}
        for k, (side, x) in entries.items():
            r = checks.get(k, {"status": "failed", "error": "the test job broke down while this entry was in it"})
            if r["status"] == "ok":
                passed[side][x["name"]] = x | {"checks": r["info"]}
            else:
                failed[side][x["name"]] = [r["error"]]
        return failed

    # ---------- stage 4: the match ----------
    def _play(self):
        s, t = self.state, self.state["round"]
        rows = self._match()
        self.rows += rows
        self.store.record("results", t, rows)
        scored = any(r["status"] in views.SCORED for r in rows)
        if rows:                                                 # none if the two sides have no class in common
            s["rounds_without_scores"] = 0 if scored else s["rounds_without_scores"] + 1
        if s["rounds_without_scores"] >= 3:
            raise NoScores(f"rounds {t - 2} to {t}")

    def _look_back(self):
        """Per class in play, a random sample of the entries that have played before and are not in this round yet."""
        s, out = self.state, {}
        for side in SIDES:
            old = {r[side] for r in self.rows} - {*s["rosters"][side], *s["previous"][side], *s["called"][side]}
            by_class = {}
            for i in sorted(i for i in old if self.lib[side].playable(i) and ids.class_of(i) in s["plan"]["classes"]):
                by_class.setdefault(ids.class_of(i), []).append(i)
            out[side] = [i for v in by_class.values() for i in random.sample(v, min(s["plan"]["look_back"], len(v)))]
        return out

    def _match(self):
        s, t, plan, lib = self.state, self.state["round"], self.state["plan"], self.lib
        new, previous, called, old = s["rosters"], s["previous"], s["called"], self._look_back()
        first = [i for c in plan["classes"] for i in self._seeds("algorithm", c)]
        pairs = {}                                               # a pair plays once, under its first evaluation
        for evaluation, problems, algorithms in (
                ("1", new["problem"], previous["algorithm"]), ("2", previous["problem"], new["algorithm"]),
                ("3", new["problem"], new["algorithm"] if plan["third_evaluation"] else []),
                ("called", new["problem"], called["algorithm"]), ("called", called["problem"], new["algorithm"]),
                ("look_back", new["problem"], old["algorithm"]),
                ("first", new["problem"] + previous["problem"] + called["problem"], first),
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
                  "problems": {p: {"class": ids.class_of(p), "tier": lib["problem"].cards[p]["tier"], "code": lib["problem"].code(p)}
                               for p, _ in pairs},
                  "algorithms": {a: {"class": ids.class_of(a), "code": lib["algorithm"].code(a)} for _, a in pairs}}
        try:
            res = self.job("match", f"r{t:05d}m", bundle, limit)
        except JobFailed:
            return [{"round": t, "evaluation": ev, "problem": p, "algorithm": a, "instance": 0, "status": "not_run",
                     "error": "the match job broke down"} for (p, a), ev in pairs.items()]
        return [{"round": t, **r, "seed": seeds[r["instance"]], "node": res["node"]} for r in res["runs"]]
