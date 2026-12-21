"""The task text each agent receives. Roles and beliefs are in prompts/ and stay fixed during a run.

The wording follows the Chinese review draft of plan v5 (提示词审阅稿v5_中文.docx); the reviewed wording replaces it.
"""
import json
import re

from . import skills
from .catalogue import SECONDS
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS, README_HEADINGS, SHORT_TIME_SHARE
from .worker.main import LEAST_MARGIN


def as_league(text):
    """The two sides know only the league: any name of the Meta-Agent in what reaches them becomes the league."""
    return re.sub(r"\b(?:the\s+)?meta[\s_-]*agent\b", "the league", str(text), flags=re.I)


REGRET = """The score is the regret: how far a run's objective stays from the best solution known for its instance, from 0 to 1;
0 is as good as the best known, 1 is a failed run. The best known comes from the league's long runs of the problem side's
solver and from every solution any algorithm has found. When it improves, earlier regrets on that instance grow."""

SKILLS = f"""## Skills
How you work in a kind of situation, which you want to recall whenever it comes up, you may keep as a skill, one for each
kind: kb/skills/<name>/SKILL.md. It begins with these lines, and nothing else stands between them:
---
name: <the name of its folder: a-z 0-9 -, at most 40 characters>
description: <when it applies, one line of at most {skills.DESCRIPTION} characters>
---
In every call, a new conversation too, the descriptions of all your skills are before you, and you call one up with the Skill
tool as {skills.PLUGIN}:<name>. SKILL.md has at most {skills.LINES} lines and no !` or ```!; other files in its folder you read as
files. A skill says when to use which method and why, and points to kb/methods/ and kb/lib/ instead of repeating them; it
names its evidence: in which types it worked and where it failed. Keep few and good ones: {{soft}} at most is the aim,
{skills.MOST} the limit. In every reflection, change the skills you used according to the scores; merge two that say the same;
delete those not used for long or shown not to work. A skill that breaks these rules is not loaded, and you are told why."""


def refusals(refused):
    return f"\nSkills not loaded: {'; '.join(refused)}." if refused else ""


def kb_rules(side, cfg):
    k = cfg["kb"]
    catalogue = " For you the most important one is a catalogue of weaknesses: which kind of method fails on which structure." \
        if side == "problem" else ""
    return f"""## Your own space
kb/ is your expertise. It holds only your best current understanding: new experience rewrites what is there instead of
being added below it. The league keeps every earlier version; you need not. Your conversation goes on from round to round
until its context reaches a limit; then a new one takes over, which knows only kb/ and your library.
The league sets the skeleton of kb/, you decide its content:
- kb/README.md: the index, at most 150 lines. Every file must be found from here
- kb/lib/: reusable components, each with one canonical implementation, a note on its interface and a small test
- kb/methods/: notes by method, at most 150 lines each: where it worked and where it failed.{catalogue}
- kb/types/<type>/card.md: the type card, at most 40 lines: its structure, the components that work, the strongest entries,
  known weaknesses, and what was tried and did not work
- kb/scratch/: scripts for the moment. What stays untouched for {k['scratch_rounds']} rounds, code moves to attic/
- kb/skills/: see below
Rules: new code starts in scratch/; used in a type, it moves to types/<type>/; used in a second type, it is distilled into
lib/ and the copies are deleted. One version only: a better implementation replaces the file, no v2 or v3; variants are
parameters. Budget: kb/ at most {k['max_bytes'] / 1e6:.0f} MB, lib/ about {k['lib_modules']} modules; when over, merge before you add.
To delete a file, write it empty. What you empty or cut to less than half is kept in attic/, as it was.
Your entries may import Python modules you keep in kb/: kb/lib/ls.py is `from lib import ls`, under the same rules as entry code.
When an entry is accepted, the modules it imports are copied into it, so later changes to kb/ do not change it; the other
side sees them with its code.

{SKILLS.format(soft=k['skills_soft'])}"""


def kb_line(kb, cfg):
    (files, size), changed, refused = kb
    over = " You are over the limit: make room first." if size > cfg["kb"]["max_bytes"] else ""
    return (f"kb/: {files} file{'' if files == 1 else 's'}, {size / 1e6:.2f} MB of {cfg['kb']['max_bytes'] / 1e6:.0f} MB.{over} "
            f"Since your last round: {'; '.join(changed) or 'no change'}.{refusals(refused)}")


HEIR = "\nAn earlier conversation of yours handed over to you in kb/handover.md."


def handing_over():
    return """
## Hand over
After this round a new conversation takes over, which knows nothing of this one. kb/ is in order; write only
kb/handover.md for it: what you are pursuing and why, and what you would do next.
"""


# ---------- the Meta-Agent ----------
PLAN_JSON = """{{
 "focus": [{{"type": "<type>", "reason": "citing the status table or the match tables"}}],
     the focus types of this round, {focus}, chosen among the open types. Each side writes one entry for each,
 "opponents": {{"<type>": {{"problem": [ids], "algorithm": [ids]}}}},
     for each focus type and the revisit type: problem = the problems the algorithm side's new entry must face,
     algorithm = the algorithms the problem side's new entry must face. Each side at least one entry besides its newest,
     at most {most} a side,
 "revisit": {{"type": "<a type in plateau>", "reason": "..."}} or null,
     played this round besides the focus types; no type in plateau has been revisited for {since} rounds, and after {every}
     you are reminded,
 "new_type": {{"open": true or false, "reason": "..."}},
     {n_open} types are open now; the problem side may define a new one only while fewer than {limit} are, and a type in
     plateau opens again only where there is room,
 "states": [{{"type": "<type>", "to": "open | plateau | closed", "evidence": "..."}}],
     the types whose state changes this round, each citing data,
 "requests": {{"problem": [...], "algorithm": [...]}},
     at most {requests} a side: what must be reached this round and why, as a result that can be checked,
 "verdicts": [{{"id": "...", "legitimate": true or false, "reason": "what the code does and why that is fair or not"}}],
 "reasons": "what changed this round and why, or why nothing needs to change, in 1-5 sentences"
}}"""


def meta(t, cfg, libraries, to_judge, league, minutes, kb, resumed=False, handover=False, heir=False):
    """The whole task when a conversation starts; while it goes on, only what is new in this round.
    league: {"n_open", "since_revisit"}. handover: this is the conversation's last round; heir: one handed over to this one."""
    g = cfg["governance"]
    plan = PLAN_JSON.format(focus=g["focus"], most=g["max_opponents"], since=league["since_revisit"], every=g["revisit_every"],
                            n_open=league["n_open"], limit=g["n_open"], requests=g["max_requests"])
    if not cfg.get("new_types", True):                             # a league of fixed types: nothing to open
        plan = re.sub(r' "new_type": .*?\n(?= "states")', ' "new_type": {"open": false, "reason": "this league has no new types"},\n',
                      plan, flags=re.S)
    last = handing_over() if handover else ""
    if resumed:
        return f"""# Round {t}: plan

You have {minutes:.0f} minutes. inbox/ and the libraries are updated for this round and outbox/ is empty; files, formats and
limits are as before.

## Judge
Not judged yet: {', '.join(to_judge) or 'none this round'}. Give a verdict for each one you have read.

## Write
outbox/plan.json, outbox/to_problem_side.md and outbox/to_algorithm_side.md, as before:
{plan}
{last}
{kb_line(kb, cfg)}
"""
    return f"""# Round {t}: plan

You have {minutes:.0f} minutes.{HEIR if heir else ''}

## Read
- inbox/dashboard/types.csv: the status table, one line per type with its state (open, plateau, closed); the main columns
  are below. inbox/dashboard/states.csv lists the states alone
- inbox/dashboard/matrices/<type>.csv: the match table, problems x algorithms, each cell the mean regret; empty where they
  have not met. inbox/dashboard/matches.csv: the same pairs as a list, with their runs and failures
- inbox/dashboard/problems.csv: the headroom of each problem, its time limit (tier: fast is a tenth of the type's standard
  time), the regret of the algorithm side's first answer to it, and whether it counts (counts false: it failed a check of
  admission; it plays on, but neither the frontier nor the problem side's score takes it in)
- inbox/dashboard/checks.csv: the checks of admission of each problem (interval and headroom, with the reason where one
  failed) and whether its long references are all in
- inbox/dashboard/iterations.csv: per type, the frontier before and after each iteration
- inbox/dashboard/indicators.csv, inbox/dashboard/deviations.csv (the same per round) and inbox/dashboard/reminders.md: how
  the league has been steered over the last rounds, and the reminders code gives
- inbox/health/problem.md and inbox/health/algorithm.md: what code sees in each side's kb/, whose content is closed to you
- inbox/replies.yaml: the sides' answers to your requests; inbox/from_problem_side.md, inbox/from_algorithm_side.md: what
  they want you to know
- inbox/last_plan.json: your last plan; {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two
  libraries, by type; kb/: your own space

{REGRET}

## Main columns of the status table
- frontier (L_T): for each problem the lowest mean regret of any algorithm, averaged over the problems. The lower, the closer
  the algorithm side is to the best known in this type. measured_on: holdout where the type has runs on held-out
  instances, which no side ever sees; the frontier, the iterations and the plateau signal are taken there
- iterations: the rounds in which the algorithm side wrote a new algorithm for the type; progress_recent: how much each of
  the last iterations lowered the frontier on the problems it met
- plateau_signal: plateau = the last iterations each gained no more than the threshold (the larger of the measurement noise
  and 10 % of the frontier), and no new problem meanwhile left at least {cfg['references']['headroom']} of regret after the
  algorithm side's first answer; moving = still gaining; "algorithms stalled, problems widening" = the algorithms stand
  still but the problem side keeps posing problems their first answer does not close
- mean_answer_regret: the mean regret of the algorithm side's first answer to a new problem, the first algorithm written
  after the problem (one written in the same round had not seen it). Low means the problems are too easy
- rounds_since_iteration, rounds_since_new_problem: rounds since the last new algorithm or problem
The signals are only signals. You may judge otherwise, with your evidence.

## Judge
Read the code and README of these entries, which no one has judged yet: {', '.join(to_judge) or 'none this round'}.
Give a verdict for each one you have read; the others come back later. With new evidence you may also change the verdict on
an entry that has played. An entry whose README its side corrected comes back to you, also one you declared illegitimate:
if the README was the only fault and is right now, it may play again.
An entry that defines a type brings its statement.md and rules.py in the folder type/ of its type in the problem library,
its solver.py in its own folder, and the type's simple method, which is the type's first algorithm (simple-method) in the
algorithm library: judge them too. The
rules must say exactly what the statement says; it must be a real optimisation problem, close to a real application, whose
difficulty comes from its structure, a short time limit at most besides it; and it must differ from the other types in what
is decided or allowed, not only in its data or its name. If the rules themselves are
wrong or can be tricked, give a verdict with the type code as id and legitimate false: the type is closed for good, with all
its entries.

## Write outbox/plan.json
After you have read, checked and judged. What is saved at the time limit counts, so write it while a few minutes are left.
{plan}
Code checks the plan: that every field is there, that the types and ids exist, that the opponents include older entries, and
that the numbers are within the limits. A plan that fails is sent back to you with the reasons, and you have
{cfg['minutes']['plan_again']} minutes to correct it.

outbox/to_problem_side.md and outbox/to_algorithm_side.md: your reading of the results for each side, at most 40 lines each.
The raw scores are attached by code.

The whole round must end within {cfg['round_minutes']} minutes, your own time included.
{last}
## Your own space
kb/ is yours: keep there your judgement of each type and what it rests on, short. Your conversation goes on from round to
round until its context reaches a limit; then a new one takes over, which knows only what is there and in inbox/.
{kb_line(kb, cfg)}

{SKILLS.format(soft=cfg['kb']['skills_soft'])}
"""


def plan_back(errors, minutes):
    return f"""# Your plan did not pass the check

{chr(10).join(f'- {e}' for e in errors)}

Correct outbox/plan.json; everything else in it still counts. You have {minutes:.0f} minutes.
"""


def unfinished(missing, minutes):
    return f"""# You stopped before the work was done

Still missing: {'; '.join(missing)}.
Do that now, then bring outbox/plan.json up to date: it is as you left it, and everything in it still counts. You have
about {minutes:.0f} minutes.
"""


# ---------- the two sides write ----------
REPLY = """{}
Fulfil each request, or show with evidence why it is wrong or impossible. How you do it is your decision. Answer in outbox/replies.json:
[{{"request": 1, "done": true or false, "note": "what you did, or the evidence against it, in 1-2 sentences"}}]"""

OWN_TYPES = f"""## Defining a new type
Any combinatorial optimisation problem that can be stated on paper, best one from a real application: production
scheduling, logistics, energy, networks, allocation of resources. What has to hold: the whole instance is known at the start,
the solution is a JSON value, every instance has a feasible solution, and somebody can do better than the obvious method,
which you must show.
A folder that defines a type holds, besides README.md and generator.py with generate(seed) -> instance (a JSON object, made
in under 30 s, the same for the same seed and different for different seeds):
  card.yaml     as above, with a new class code XX.YYYY (two letters for the family, 2 to 8 letters or digits for the type,
                starting with a letter; the code is also in the IDs), and
                type: {{title: "...", structure: "...", objective: minimize or maximize, seconds: {SECONDS[0]} to {SECONDS[1]}}}
                structure, in at most 160 characters: what is decided, what constrains it and what it costs.
                seconds is the type's own time limit of a run, set for good; its problems may ask for less (tier
                fast), at most {SHORT_TIME_SHARE:.0%} of them. A simple problem that is hard only because its time is short is not a new type
  statement.md  everything the algorithm side needs, at most 120 lines: instance format with all fields and limits, solution
                format, constraints with the tolerance for real numbers, objective, a tiny example with its cost
  rules.py      check_instance(instance): raises ValueError if an instance breaks a limit of the statement;
                evaluate(instance, solution) -> number: raises ValueError, with the reason, if the solution breaks a
                constraint. It must check everything, give the same value every time, take under 0.5 s, and not change the instance.
                Regret is relative to the best known, so good solutions must stay clearly away from 0: where the natural
                objective can reach 0 (a count of violations, a lateness), add a fixed constant that the statement names
  simple.py     solve(instance, budget_s, seed, report): the obvious method, written honestly. It becomes the first
                algorithm of the type (simple-method), and solver.py must beat it by at least {LEAST_MARGIN:.0%} on average
  solver.py     solve(instance, budget_s, seed, report): the best you can do, and the longer it runs the better: it keeps
                calling report with better solutions. The league runs it long on every instance to get the reference. The
                algorithm side never sees it. It may use scipy.optimize.milp
solve() returns a solution and calls report(solution) for every better one it finds on the way: at the time limit the process is
killed and the best reported one counts.
Once a type is in, it does not change. More problems of it need only card.yaml (without type), README.md and generator.py; add a
solver.py when you have a better one, otherwise the last one is used. Your types are in library/<family>/<code>/type/, beside
the problems of each.
"""
SOLVE = """## What you write
For every type except PK.OBPP: algorithm.py with solve(instance: dict, budget_s: float, seed: int, report). It returns a
solution in the format of the statement, and calls report(solution) whenever it has found a better one: at the time limit
the process is killed and the best reported solution counts. Report improvements only: of several reports in quick
succession just the last one is looked at. PK.OBPP has its own interface, see its statement.
"""


def focus_list(round_types):
    return "\n".join(f"- {c} {title}: {structure.rstrip('.')}." + ("" if answered else " NEW TO YOU.") for c, title, structure, answered in round_types)


def generator(side, t, plan, cfg, kb, minutes, round_types, resumed=False, heir=False):
    """round_types: [(type, title, structure, answered before)] the side writes for this round, one entry each."""
    problem, c = side == "problem", cfg["references"]
    new_type = "\nThe league also asks you to define a new type this round, as one more entry." if problem and plan["new_type"] else ""
    asked = "\n".join(f"{n}. {as_league(r)}" for n, r in enumerate(plan["requests"][side], 1))
    focus = f"""Write one entry for each of these types, and only for these; your roster must match this list one to one.{new_type}
{focus_list(round_types)}
In each of them, your new entry must face the opponents in inbox/opponents/<type>/, with code. They include older entries:
what only beats the other side's newest entry is no use."""
    requests = REPLY.format(asked) if asked else "Nothing in particular this round."
    types_where = " the league started with; the types the problem side defined are in your library, library/<family>/<code>/type/" \
        if problem else ""
    if resumed:
        return f"""# Round {t}: write your entries

{focus}

## What the league asks of you
{requests}

You have {minutes:.0f} minutes, {cfg['trial']['per_round']} trials and {cfg['bench']['per_round']} benches. inbox/ is updated for this round and
outbox/ is empty; files, formats and limits are as before.

{kb_line(kb, cfg)}
"""
    if problem:
        trial = f"""Trials of a draft use fresh instances: they run the opponents you name and a reference (your solver.py with
{cfg['reference_time'][0]} times the algorithms' time in a type of your own), and give the regret of each run against the best found
there. They also preview the checks of admission: the headroom check, and in a type of your own the interval check. The
league's long runs find solutions at least as good, so there the regrets and your solver's gain are at least as large."""
        own = f"""## Your problems
Each new problem is a family: an instance generator, with a README on why the family is hard. When the league admits it, it
makes all its instances at once from your generator, {c['pools']['score']} for the score, {c['pools']['trial']} for trials and {c['pools']['holdout']} held out, and they never change.
A shorter time limit (tier fast) is one way to raise the difficulty, but never the only one: the structure of a problem
matters as much. At most {SHORT_TIME_SHARE:.0%} of a type's problems may run with less time than the type's own; a simple problem given little
time is not a good problem.
What counts for your score:
- legitimate and close to reality: the rules say what the statement says, and the difficulty comes from the structure
- reachable in short time (types of your own only; the league's own types use their built-in references): with the
  algorithms' time your solver.py stays within {c['short_within']:.0%} of what it reaches in the league's long runs, and the long runs are
  better than that by at least {c['least_gain']:.1%}. The gap is then about method, not only about time
- room left: the strongest algorithms of the type stay at least {c['headroom']} in regret from the best known on the new problem.
A problem that fails a check is still admitted and plays on, but does not count: inbox/feedback/checks.csv gives the
outcome of both checks for each of your problems, with the reason of a failure
Your score is the regret that remains after the algorithm side's first answer to the problem; it is known one round later.
""" + (f"\n{OWN_TYPES}" if cfg["new_types"] else "")
    else:
        trial = f"""Trials use the fixed trial instances of each problem, as many of its {c['pools']['trial']} as fit in {cfg['trial']['max_runs']} runs over all the
pairs you name (always from the first one), and give the regret on each against the best known, empty where none is
known yet. The score uses other instances you never see, so a change that only suits the trial instances is worthless."""
        own = f"""## Your algorithms
In each focus type, your entry usually improves on the type's strongest entry (refine); it may also be a new design. The type
card in kb/ records what was tried and did not work: do not walk that way again.
Your entry faces a set of problems of the type that the league chose, older ones among them. A change that only suits the
newest problem may do worse on the older ones.
Your time is short, while the best known comes from long runs: give a good solution early; regret10 measures the quality at a
tenth of the time.

{SOLVE}"""
    tier = (", tier (fast | standard | extended = 0.1x, 1x, 10x the standard time limit of the type; extended only in the "
            "built-in types)") if problem else ""
    return f"""# Round {t}: write your entries
{HEIR if heir else ''}
{focus}

{REGRET}

## What the league asks of you
{requests}
What the league should know, write to outbox/to_league.md.

## Time
You have {minutes:.0f} minutes, and time you do not use is lost: once your entries are saved, test and improve them. The trial
tool tells you how much time is left; never assume that it is running out. At the limit you are stopped from outside and
what is saved counts, so save each entry and an updated outbox/roster.json as soon as it is ready.

## Read
- inbox/brief.md: a letter from the league
- inbox/feedback/<type>.csv: the results of your entries in that type, one line per run on an instance: the instance's pool
  and number, the opponent, regret, the objective {"the algorithm" if problem else "your algorithm"} reached, the best known now, whether the
  best known improved since the run, regret10 and regret50 (at a tenth and at half the time), the reason of a failure, the
  time used. When the best known improves, earlier regrets grow: {"the room in your problems was larger than it looked" if problem else "that is not a step back of yours"}
- inbox/matrices/<type>.csv: the match table of the type, problems x algorithms, each cell the mean regret
- inbox/types.csv and inbox/types/: the statement and rules of every type{types_where}
- inbox/feedback.yaml, if there is one: what could not be accepted from you last round, and the entries the league declared
  illegitimate, each with the reason
- kb/README.md first, then follow the skills and kb/types/<type>/card.md to the files you need; there is no need to walk all
  of kb/. library/index.md is your library

## Test
With the trial tool you may run {cfg['trial']['per_round']} trials of 1 to {cfg['trial']['max_entries']} entries each. {trial}
After each trial, find where the gap lies and why before you change anything. Do not field a draft that did worse than what
you already have.
With the bench tool you may run {cfg['bench']['per_round']} scripts of your own from kb/ or outbox/ on the cluster, for any test of your own.

## Write
Each entry is one of
  select  an existing entry of your library, unchanged
  refine  a new version of an existing entry
  create  something new
For refine and create, make a folder outbox/<name>/ with
  card.yaml   name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters),
              uses (the knowledge it uses: components in kb/lib/, notes in kb/methods/, names of skills; [] if none){tier}
  README.md   at most 80 lines, with the sections {", ".join(f'"## {h}"' for h in README_HEADINGS[side])}
  {CODE_FILE[side]}
outbox/roster.json lists them:
  [{{"mode": "select", "id": "<full id>"}}, {{"mode": "refine", "parent": "<full id>", "dir": "<name>"}},
   {{"mode": "create", "dir": "<name>"}}]
uses is compared with the modules you import, the files you read and the skills you call up, and kept on record. It decides
which knowledge you revise from the scores in your reflection, so declare what the entry really rests on.
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/. Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input.

{own}
## Keep your library
It is yours: nobody else tidies it, and you will search it in every round to come. Whenever you field something better, or
see two entries that do the same, retire the weaker one. It stays on file and may still be chosen as an old opponent.
outbox/library.json lists the changes:
  [{{"id": "<full id>", "retire": "why, and which entry does it better"}}, {{"id": "<full id>", "summary": "a better line"}}]
outbox/<full id>.md replaces the README of an entry: the full new text. The league compares it with the code and judges
the entry again.

{kb_rules(side, cfg)}
{kb_line(kb, cfg)}
"""


EXPERT = {"problem": "an expert at constructing optimisation problems", "algorithm": "an expert at designing optimisation algorithms"}


def reflect(side, t, minutes, handover=False):
    made = "problems" if side == "problem" else "algorithms"
    return f"""# After the match of round {t}: reflect and consolidate

The match of this round is over. You have about {minutes:.0f} minutes. This is where you grow: sum up the experience of the
round, put it in order, and internalise it, so that you become a stronger agent, {EXPERT[side]}.

## 1. Sum up
inbox/results/<type>.csv has the results of your entries of this round, one line per run on an instance; inbox/opponent/ has
the other side's entries of this round, with code; yours are in library/. Hold the results against the knowledge your entries
declared in uses in their card.yaml: what worked, what did not, and why. Look beyond the type: what holds in other types too?

## 2. Put it in order
Rewrite kb/ by its rules: work this round's experience into what is there instead of adding a section below it. Revise the
notes and skills you used according to this round's scores, with the evidence for or against them. What was tried and did not
work goes into the type card. Merge what says the same; delete what was shown not to work.

## 3. Internalise
Turn what you learned into knowledge your next {made} are built on: a component in kb/lib/, a method note in kb/methods/,
a skill that says when to use what. What is not there, a new conversation of yours will not know, and your next entries
cannot declare it in uses.

## 4. The health report
inbox/health.md is what code sees in your kb/: files outside the skeleton, possible duplicates, files not used for long,
files missing from README.md, skills not loaded, what code moved to attic/ this round. Deal with each, or say in kb/README.md
why it stays.
{handing_over() if handover else ""}"""


def repair(failed, minutes):
    return f"""# Repair

These entries failed the automatic checks:

{json.dumps(failed, indent=1)}

Fix the files under outbox/ in place, and kb/ where an error lies in a module of it. You have about {minutes:.0f} minutes.
Do not change roster.json, and keep each entry's class: a repair mends the entry, it does not make another one.
"""
