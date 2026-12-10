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
import re
import secrets
import time

import yaml

from . import ids, kb, lint, tasks, views
from .agents import AgentsUnavailable
from .files import empty_dir, now, read_json, write, write_yaml
from .library import ACTIVE, CODE_FILE, REJECTED, Library, code_hash
from .transport import ClusterUnavailable, JobFailed
from .trial import SEED_BELOW, TrialDesk

log = logging.getLogger("seos")
SIDES = ("problem", "algorithm")
OTHER = {"problem": "algorithm", "algorithm": "problem"}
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
        self.desk = {s: w / f"{s}_curator" for s in SIDES}
        self.lib = {s: Library(self.side[s] / "library", s) for s in SIDES}
        self.state, self.rows = self.store.load_state(), self.store.read("results")

    # ---------- life of a run ----------
    def seed(self, seeds_dir):
        """Fill both libraries. Round 0 plays the seeds against each other, so it starts at the last stage."""
        for side in SIDES:
            for d in sorted((pathlib.Path(seeds_dir) / f"{side}s").iterdir()):
                card, code, readme = self._read_entry(side, d)
                errors = lint.check_draft(side, card, code, readme, self.lib[side], self.sealed)
                if errors:
                    raise ValueError(f"seed {d.name}: {errors}")
                self.lib[side].add(card, code, readme, 0, "seed", None, {})
            self.lib[side].rebuild_index()
        plan = {k: v[0] for k, v in self.cfg["plan"].items()} | {"third_evaluation": True, "curate": False}
        self.state = self._new_round(0) | {
            "stage": "play", "plan": plan, "previous": {s: [] for s in SIDES}, "rosters": {s: sorted(self.lib[s].cards) for s in SIDES},
            "feedback": {s: {"failed_checks": []} for s in SIDES}, "last_curation": 0, "rounds_without_scores": 0,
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

    def _close_round(self):
        """Evidence, indexes and records of a finished round; returns the tags for its commit."""
        s, t, before, after = self.state, self.state["round"], self.state["snapshots_until_s"], self.state["elapsed_s"]
        self.store.record("rounds", t, [s["record"] | {"plan": s["plan"], "rosters": s["rosters"]}])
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
    def legitimate(self, row):
        return self.lib["problem"].playable(row["problem"]) and self.lib["algorithm"].playable(row["algorithm"])

    def _lib_of(self, entry_id):
        return self.lib["problem" if entry_id.startswith("PRB") else "algorithm"]

    @staticmethod
    def _read_entry(side, d):
        return (lint.read_card(d / "card.yaml"),
                (d / CODE_FILE[side]).read_text(encoding="utf-8"), (d / "README.md").read_text(encoding="utf-8"))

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
        """One cluster job with its core hours on record. A job that breaks down is tried twice, except trials."""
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
                if isinstance(e, ClusterUnavailable) or kind == "trial" or attempt == 2 or limit < LEAST_JOB_S:
                    raise
            finally:
                self.store.close_job(t, record, res, seconds=round(time.time() - start, 1), **info)

    # ---------- stage 1: the Meta-Agent plans ----------
    def _plan(self):
        s, t, inbox, outbox = self.state, self.state["round"], self.meta / "inbox", self.meta / "outbox"
        empty_dir(inbox)
        empty_dir(outbox)
        played = s["rosters"]                                    # of the previous round
        write(inbox / "scores.csv", views.scores([r for r in self.rows if r["round"] == t - 1], self.legitimate))
        write(inbox / "history.csv", views.history(self.rows, self.legitimate))
        made = {i: c["round"] for side in SIDES for i, c in self.lib[side].cards.items()}
        write(inbox / "progress.csv", views.progress(self.rows, self.legitimate, made, t - 1))
        write(inbox / "activity.csv", views.activity(self.store.read("rounds"), SIDES))
        write_yaml(inbox / "rosters.yaml", played)
        kb.rebuild_index(self.meta / "kb")
        judged, has_played = set(s["judged"]), {r[side] for r in self.rows for side in SIDES}
        to_judge = newest([[c for i, c in self.lib[side].cards.items() if i in has_played - judged and self.lib[side].playable(i)]
                           for side in SIDES], self.cfg["judge_at_once"])
        publishable = newest([[c for i, c in self.lib[side].cards.items() if i in judged and c["status"] == "reviewed"
                               and c["evidence"].get("runs", 0) >= self.cfg["publish_min_runs"]] for side in SIDES], LIST_LIMIT)
        task = tasks.meta(t, self.cfg, {side: self.lib[side].root.as_posix() for side in SIDES}, to_judge, publishable,
                          s["last_curation"])
        self.call("meta", self.meta, task, time.time() + self.cfg["minutes"]["meta"] * 60,
                  readable=[self.lib[side].root for side in SIDES])
        kb.rebuild_index(self.meta / "kb")

        answer = read_json(outbox / "plan.json", {})
        answer = answer if isinstance(answer, dict) else {}
        s["plan"] = self._bounded(answer, s["plan"])
        verdicts, open_to_verdict = [], {*to_judge, *played["problem"], *played["algorithm"]}
        for v in self._list(answer, "verdicts"):
            v = v if isinstance(v, dict) else {}
            entry_id, fair, reason = str(v.get("id")), v.get("legitimate"), str(v.get("reason") or "")[:600]
            if entry_id in open_to_verdict and isinstance(fair, bool) and reason:
                open_to_verdict.remove(entry_id)
                verdicts.append({"id": entry_id, "legitimate": fair, "reason": reason})
                if not fair and self._lib_of(entry_id).playable(entry_id):
                    self._lib_of(entry_id).update(entry_id, f"Meta-Agent: {reason}", status=REJECTED)
        s["judged"] = sorted({*s["judged"], *(v["id"] for v in verdicts)})
        published = [i for i in publishable if i in self._list(answer, "publish") and self._lib_of(i).playable(i)]
        for entry_id in published:
            self._lib_of(entry_id).update(entry_id, "Meta-Agent approved publication", status="published")
        for side in SIDES:
            self.lib[side].rebuild_index()
        s["previous"] = {side: [i for i in played[side] if self.lib[side].playable(i)] for side in SIDES}
        s["record"] |= {"reasons": str(answer.get("reasons", "no plan received, the last one stays"))[:2000],
                        "verdicts": verdicts, "published": published}

    @staticmethod
    def _list(answer, key):
        return answer[key] if isinstance(answer.get(key), list) else []

    def _bounded(self, answer, last):
        """The answer within the limits; what is missing or unusable stays as it was."""
        plan = {}
        for k, (_, low, high) in self.cfg["plan"].items():
            v = answer.get(k)
            usable = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
            plan[k] = int(min(high, max(low, v))) if usable else last[k]
        return plan | {"third_evaluation": answer.get("third_evaluation", last["third_evaluation"]) is True,
                       "curate": answer.get("curate") is True}

    # ---------- stage 2: both generators write ----------
    def _write(self):
        s, keep = self.state, (self.cfg["minutes"]["match"] + 2) * 60              # two minutes for the checks
        end = min(time.time() + s["plan"]["generation_minutes"] * 60, self.deadline - keep)
        s["record"]["trials"] = {}
        with cf.ThreadPoolExecutor(2) as ex:
            for job in [ex.submit(self._generate, side, end) for side in SIDES]:
                job.result()

    def _generate(self, side, end):
        s, d, opp, lib = self.state, self.side[side], OTHER[side], self.lib[side]
        empty_dir(d / "inbox")
        empty_dir(d / "outbox")
        for i in s["previous"][opp]:                             # symmetric: each side sees the other's code
            self.lib[opp].export(i, d / "inbox" / "opponent")
        write(d / "inbox" / "scores.csv", views.scores([r for r in self.rows if r["round"] == s["round"] - 1], self.legitimate))
        brief = self.meta / "outbox" / f"to_{side}_side.md"
        write(d / "inbox" / "brief.md", brief.read_text(encoding="utf-8", errors="replace")[:8000] if brief.exists()
              else "No message from the Meta-Agent this round.\n")
        write_yaml(d / "inbox" / "feedback.yaml", s["feedback"][side] | {
            "returned_by_curator": [{"id": i, "reason": lib.cards[i]["returned"]} for i in newest(
                [[c for c in lib.cards.values() if c["status"] == "returned"]], LIST_LIMIT)],
            "illegitimate": [{"id": v["id"], "reason": v["reason"]} for v in s["record"]["verdicts"] if not v["legitimate"]]})
        notes = kb.rebuild_index(d / "kb")
        desk = TrialDesk(self, side, s["round"], s["previous"][opp], s["plan"]["trials"], end)
        self.call(f"{side}_generator", d, tasks.generator(side, s["round"], s["plan"], self.cfg, notes, (end - time.time()) / 60),
                  end, trial=desk)
        kb.rebuild_index(d / "kb")
        s["record"]["trials"][side] = desk.used

    # ---------- stage 3: checks, one repair, admission ----------
    def _admit(self):
        s, record = self.state, self.state["record"]
        work = {side: self._read_outbox(side) for side in SIDES}
        passed = {side: {} for side in SIDES}
        failed = record["first_check_failures"] = self._check(1, {side: work[side]["drafts"] for side in SIDES}, passed)
        until = min(time.time() + self.cfg["minutes"]["repair"] * 60, self.deadline - (self.cfg["minutes"]["match"] + 2) * 60)
        if any(failed.values()) and until - time.time() > 60:
            with cf.ThreadPoolExecutor(2) as ex:
                for job in [ex.submit(self.call, f"{side}_generator", self.side[side],
                                      tasks.repair(failed[side], (until - time.time()) / 60), until,
                                      name=f"{side}_generator_repair", writable=("outbox",)) for side in SIDES if failed[side]]:
                    job.result()
            again = {side: [x for x in self._read_outbox(side)["drafts"] if x["name"] in failed[side]] for side in SIDES}
            record["second_check_failures"] = self._check(2, again, passed)
        s["feedback"] = {side: {"failed_checks": [
            {"entry": n, "errors": e, "outcome": "accepted after repair" if n in passed[side] else "not accepted"}
            for n, e in failed[side].items()] + [{"entry": "roster.json", "errors": [p], "outcome": "ignored"}
                                                 for p in work[side]["problems"]]} for side in SIDES}

        s["rosters"], record["new_entries"] = {}, {}
        for side in SIDES:
            lib, new = self.lib[side], []
            for x in passed[side].values():
                if not lib.find_hash(code_hash(x["code"])):      # the same code may come twice in one round
                    new.append(lib.add(x["card"], x["code"], x["readme"], s["round"], x["mode"], x["parent"], x["checks"]))
            self._take_readmes(side, self.side[side] / "outbox", ("returned",), "generator", status="checked", returned=None)
            s["rosters"][side] = list(dict.fromkeys(work[side]["selected"] + new)) or s["previous"][side] or \
                [i for i, c in lib.cards.items() if c["mode"] == "seed" and lib.playable(i)]
            record["new_entries"][side] = new
            lib.rebuild_index()

    def _read_outbox(self, side):
        out, lib = (self.side[side] / "outbox").resolve(), self.lib[side]
        roster = read_json(out / "roster.json", [])
        selected, drafts, problems = [], [], []
        for item in (roster if isinstance(roster, list) else [])[:self.state["plan"][f"{side}_roster"]]:
            item = item if isinstance(item, dict) else {}
            mode, name, parent = item.get("mode"), str(item.get("dir")), None
            if mode == "select":
                if lib.playable(str(item.get("id"))):
                    selected.append(item["id"])
                else:
                    problems.append(f"cannot select {str(item.get('id'))[:60]}")
                continue
            if mode == "refine":
                parent = str(item.get("parent"))
            if mode not in ("refine", "create"):
                problems.append(f"bad roster item {str(item)[:100]}")
            elif not re.fullmatch(r"\w[\w.-]{0,79}", name) or name in [x["name"] for x in drafts]:
                problems.append(f"bad or repeated folder name {name[:60]}")
            elif parent and parent not in lib.cards:
                problems.append(f"{name}: unknown parent {parent[:60]}")
            else:
                try:
                    card, code, readme = self._read_entry(side, out / name)
                    drafts.append({"name": name, "mode": mode, "parent": parent, "card": card, "code": code, "readme": readme})
                except (OSError, ValueError, yaml.YAMLError) as e:
                    problems.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
        return {"selected": selected, "drafts": drafts, "problems": problems}

    def _check(self, attempt, drafts, passed):
        """Local checks, then the contract test on the cluster. Fills `passed`, returns the errors of the rest."""
        failed, entries = {side: {} for side in SIDES}, {}
        for side in SIDES:
            for x in drafts[side]:
                errors = lint.check_draft(side, x["card"], x["code"], x["readme"], self.lib[side], self.sealed)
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

    def _take_readmes(self, side, outbox, statuses, author, **fields):
        """Corrected READMEs, written as <full id>.md."""
        lib, done = self.lib[side], []
        for p in sorted(outbox.glob("*.md")):
            if p.stem in lib.cards and lib.cards[p.stem]["status"] in statuses:
                text = p.read_text(encoding="utf-8", errors="replace")
                if not lint.check_readme(side, text) and not lint.sealed_text(text, self.sealed):
                    write(lib.dir(p.stem) / "README.md", text)
                    lib.update(p.stem, f"README corrected by the {author}", **fields)
                    done.append({"action": "readme", "id": p.stem})
        return done

    # ---------- stage 4: the match, with the curators working alongside ----------
    def _play(self):
        s, t = self.state, self.state["round"]
        waiting = {side: [i for i, c in self.lib[side].cards.items() if c["status"] == "checked"] for side in SIDES}
        due = t > s["last_curation"] and (s["plan"]["curate"] or t - s["last_curation"] >= self.cfg["curate_every"]
                                          or max(map(len, waiting.values())) >= self.cfg["curate_when_waiting"])
        with cf.ThreadPoolExecutor(3) as ex:
            match = ex.submit(self._match)
            if due:
                jobs, done = {side: ex.submit(self._curate, side, waiting[side]) for side in SIDES}, {}
                for side, j in jobs.items():
                    try:
                        done[side] = j.result()
                    except AgentsUnavailable as e:               # the match does not need them; due again next round
                        log.warning("no curation: %s", e)
                if done:
                    s["record"]["curation"] = done
                    s["last_curation"] = t if len(done) == len(SIDES) else s["last_curation"]
                    self.store.save_state(s)
                    self.store.commit(f"round {t}: curation")    # stays done if the match must be repeated
            rows = match.result()
        self.rows += rows
        self.store.record("results", t, rows)
        scored = any(r["status"] in views.SCORED for r in rows)
        if rows:                                                 # none if the two sides have no class in common
            s["rounds_without_scores"] = 0 if scored else s["rounds_without_scores"] + 1
        if s["rounds_without_scores"] >= 3:
            raise NoScores(f"rounds {t - 2} to {t}")

    def _look_back(self):
        """Per class, a random sample of entries that played before the previous round."""
        s, out = self.state, {}
        for side in SIDES:
            old = {r[side] for r in self.rows if r["round"] < s["round"] - 1} - {*s["rosters"][side], *s["previous"][side]}
            by_class = {}
            for i in sorted(i for i in old if self.lib[side].playable(i)):
                by_class.setdefault(ids.class_of(i), []).append(i)
            out[side] = [i for v in by_class.values() for i in random.sample(v, min(s["plan"]["look_back"], len(v)))]
        return out

    def _match(self):
        s, t, plan, lib = self.state, self.state["round"], self.state["plan"], self.lib
        new, previous, old = s["rosters"], s["previous"], self._look_back()
        pairs = {}                                               # a pair plays once, under its first evaluation
        for evaluation, problems, algorithms in (
                ("1", new["problem"], previous["algorithm"]), ("2", previous["problem"], new["algorithm"]),
                ("3", new["problem"], new["algorithm"] if plan["third_evaluation"] else []),
                ("look_back", new["problem"], old["algorithm"]), ("look_back", old["problem"], new["algorithm"])):
            for p in problems:
                for a in algorithms:
                    if ids.class_of(p) == ids.class_of(a):
                        pairs.setdefault((p, a), evaluation)
        if not pairs:
            return []
        limit = max(120, self.deadline - time.time() - 90)       # time for queueing and download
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

    def _curate(self, side, waiting):
        lib, d = self.lib[side], self.desk[side]
        empty_dir(d / "outbox")
        until = min(time.time() + self.cfg["minutes"]["curator"] * 60, self.deadline - 30)
        self.call(f"{side}_curator", d, tasks.curator(side, lib.root.as_posix(), waiting[:40], (until - time.time()) / 60), until,
                  writable=("outbox",), readable=[lib.root])
        actions = read_json(d / "outbox" / "actions.json", [])
        done = [a for a in (actions if isinstance(actions, list) else [])
                if isinstance(a, dict) and all(isinstance(a.get(k) or "", str) for k in ("id", "action", "by"))
                and a.get("id") in lib.cards and self._apply(lib, a)]
        return done + self._take_readmes(side, d / "outbox", ACTIVE, "curator")

    @staticmethod
    def _apply(lib, a):
        """One curator action; returns whether it was allowed."""
        i, kind, why, by, text = a["id"], a.get("action"), str(a.get("reason") or "")[:300], a.get("by"), a.get("text")
        status = lib.cards[i]["status"]
        if status == REJECTED:                                   # the Meta-Agent's verdict stands
            return False
        if kind == "approve" and status == "checked":
            lib.update(i, "curator: standards met", status="reviewed")
        elif kind == "return" and status == "checked" and why:
            lib.update(i, f"curator: {why}", status="returned", returned=why)
        elif kind == "summary" and lint.good_summary(text):
            lib.update(i, "curator", summary=text)
        elif kind == "archive" and why:
            lib.update(i, f"curator: {why}", status="archived")
        elif kind == "supersede" and why and by in lib.cards and by != i and ids.class_of(by) == ids.class_of(i) \
                and lib.cards[by]["status"] not in (REJECTED, "superseded"):
            lib.update(i, f"curator: {why}", status="superseded", superseded_by=by)
        else:
            return False
        return True
