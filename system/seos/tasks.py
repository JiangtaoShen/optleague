"""The task text each agent receives. Roles and beliefs are in prompts/ and stay fixed during a run."""
import json
import re

from . import skills
from .catalogue import SECONDS
from .governance import behind, may_open
from .ids import class_of
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS, OUTSIDE_SOLVERS, README_HEADINGS
from .table import TIMES, WORST, in_words
from .worker.main import LEAST_MARGIN


def as_league(text):
    """The two sides know only the league: any name of the Meta-Agent in what reaches them becomes the league."""
    return re.sub(r"\b(?:the\s+)?meta[\s_-]*agent\b", "the league", str(text), flags=re.I)


SCORE = f"""The regret of a run is how far its objective stays from the best solution known for its instance, from 0 (as good as the
best known) to 1 (a failed run). The best known comes from the league's long runs of the problem's solver.py and from every
solution any algorithm has found; when it improves, earlier regrets on that instance grow.
Each problem has a metric, which the league sets and may change at the start of a round, and which turns regrets into scores:
  time   {', '.join(f"{t:g}" for t in TIMES)}: at which share of the time limit the solution counts
  scale  the regret that scores 1
  over   mean: all score instances count; worst: only the {WORST} with the highest scores
The score is the regret at that time divided by scale, at most 1: 0 is best, 1 is worst. As long as a problem has no metric
its score is the regret itself. A new metric holds for the whole row, for old entries and new ones alike."""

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
 "types": [{{"type": "<type>", "reason": "citing the table"}}],
     the {types} types of this round. Each side writes one entry for each. {new}
 "metrics": [{{"problem": "<id>", "time": {times}, "scale": {least:g} to 1, "over": "mean" or "worst", "reason": "citing the table"}}],
     one for every problem of these types that has none yet, and the changes you want on any problem. {unset}
 "requests": {{"problem": [...], "algorithm": [...]}},
     at most {requests} a side: what must be reached this round and why, as a result that can be checked,
 "verdicts": [{{"id": "...", "legitimate": true or false, "reason": "what the code does and why that is fair or not"}}]
}}"""

METRICS = """## The metrics
How you set and adapt them is your decision. What you need to know:
- best_regret and the regrets in the last line of a page do not depend on any metric. While references says running, the best
  known is still provisional
- solver_short is the regret of the problem's own solver.py at the algorithms' time limit. High: much of the gap is time, not
  method
- A metric holds for the whole row. At most {early:.0%} of a type's problems may be scored before the end of the time, and
  scale is at least {least:g}
"""


def meta(t, cfg, libraries, to_judge, league, minutes, kb, resumed=False, handover=False, heir=False):
    """The whole task when a conversation starts; while it goes on, only what is new in this round.
    to_judge: {entry: [its files]}. league: as check_plan gets it. handover: this is the conversation's last round; heir: one
    handed over to this one."""
    g = cfg["governance"]
    unset = [p for ps in league["problems"].values() for p, m in ps.items() if m is None]
    if may_open(league, cfg):
        new = 'One of them may be "new": then the problem side defines a new type, and the algorithm side answers it in a later round,'
    else:
        new = f"No new type this round: {behind(league, cfg)},"
    plan = PLAN_JSON.format(types=min(g["types"], len(league["types"]) + may_open(league, cfg)), new=new, times=" or ".join(f"{x:g}" for x in TIMES),
                            least=g["least_scale"], requests=g["max_requests"],
                            unset=f"Without one: {', '.join(unset)}," if unset else "Every problem has one,")
    judge = "\n".join(f"- {i}: {', '.join(files)}" for i, files in to_judge.items()) or "None this round."
    last = handing_over() if handover else ""
    if resumed:
        return f"""# Round {t}: plan

You have {minutes:.0f} minutes. inbox/ and the libraries are updated for this round and outbox/ is empty; files, formats and
limits are as before.

## Judge
Not judged yet, each with all its files. Read every one of them, then give a verdict:
{judge}

## Write
outbox/plan.json, outbox/to_problem_side.md and outbox/to_algorithm_side.md, as before:
{plan}
{last}
{kb_line(kb, cfg)}
"""
    return f"""# Round {t}: plan

You have {minutes:.0f} minutes.{HEIR if heir else ''}

## Read
- inbox/table/overview.csv: one line per type; the columns are below
- inbox/table/<type>.csv: the page of a type, problems x algorithms, each cell the score of that algorithm on that problem.
  Every algorithm meets every problem of its type; a blank cell has not been run yet
- inbox/table/metrics.csv: every metric you have set, with your reasons
- inbox/types.csv: every type there has been, what it is about, and why it was closed if it was
- inbox/health/problem.md and inbox/health/algorithm.md: what code sees in each side's kb/, among it how
  many lines it added and removed; the content is closed to you
- inbox/replies.yaml: the sides' answers to your requests; inbox/from_problem_side.md, inbox/from_algorithm_side.md: what
  they want you to know
- inbox/last_plan.json: your last plan; {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two
  libraries, by type; kb/: your own space

{SCORE}

## The table
Overview:
- iterations: the rounds in which the algorithm side wrote a new algorithm for the type
- gap: for each problem the best score of any algorithm, averaged over the problems: what is left to gain; regret: the same
  in raw regret, which can be compared over the whole league
- last_improvement: by how much the newest algorithm lowered the best scores
- last_problem_score: what the first answer to the newest problem left. The first answer is the first algorithm written after
  the problem; low means the problem was too easy
- rounds_since_chosen: rounds since the type was last one of the round's types
On a page, besides the cells: best, first_answer and last_gain are the same numbers for one problem; best_regret, solver_short
and references are explained below; the last lines are each algorithm's score and raw regret, averaged over its column.

{METRICS.format(early=g['early_share'], least=g['least_scale'])}
## Judge
No one has judged these entries yet. They are listed with all their files: read every one of them, the modules too, then
give a verdict. Those you do not get to come back later.
{judge}
With new evidence you may also change the verdict on an entry that has played. An entry whose README its side corrected comes
back to you, also one you declared illegitimate: if the README was the only fault and is right now, it may play again.
An entry that defines a type brings the statement, the rules and the simple method of its type, which is the type's first
algorithm: judge them too. The rules must say exactly what the statement says; it must be a real optimisation problem, close
to a real application, whose difficulty comes from its structure; and it must differ from the other types in what is decided
or allowed, not only in its data or its name. If the rules themselves are wrong or can be tricked, give a verdict with the
type code as id and legitimate false: the type is closed for good, with all its entries.

## Write outbox/plan.json
After you have read, checked and judged. What is saved at the time limit counts, so write it while a few minutes are left.
{plan}
Code checks the plan. One that fails is sent back to you with the reasons, and you have {cfg['minutes']['plan_again']} minutes to correct it.

outbox/to_problem_side.md and outbox/to_algorithm_side.md: your reading of the results for each side, at most 40 lines each,
with the metrics you changed and why. The table is attached by code.

The whole round must end within {cfg['round_minutes']} minutes, your own time included. Write everything in English.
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
                seconds is the time limit of a run, set for good, the same for every problem of the type. A simple problem
                that is hard only because its time is short is not a new type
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
                algorithm side never sees it. It may use scipy.optimize.milp and, unlike any other file, the packages
                {' and '.join(sorted(OUTSIDE_SOLVERS))} (LKH for tours, PyVRP for vehicle routing)
solve() returns a solution and calls report(solution) for every better one it finds on the way: at the time limit the process is
killed and the best reported one counts.
Once a type is in, it does not change. More problems of it need only card.yaml (without type), README.md and generator.py; add a
solver.py when you have a better one, otherwise the last one is used. Your types are in library/<family>/<code>/type/, beside
the problems of each.
"""
SOLVE = """## What you write
algorithm.py with solve(instance: dict, budget_s: float, seed: int, report). It returns a solution in the format of the
statement, and calls report(solution) whenever it has found a better one: at the time limit the process is killed and the
best reported solution counts. Report improvements only: of several reports in quick succession just the last one is looked at.
"""


def focus_list(round_types):
    return "\n".join(f"- {c} {title}: {structure.rstrip('.')}." + ("" if answered else " NEW TO YOU.") for c, title, structure, answered in round_types)


def generator(side, t, plan, cfg, kb, minutes, round_types, resumed=False, heir=False):
    """round_types: [(type, title, structure, answered before)] the side writes for this round, one entry each."""
    problem, c = side == "problem", cfg["references"]
    new_type = "\nThe league also asks you to define a new type this round, as one more entry." if problem and plan["new_type"] else ""
    changed = "\n".join(f"- {m['problem']}: {in_words(m)}. {as_league(m['reason'])}" for m in plan["metrics"] if class_of(m["problem"]) in {x[0] for x in round_types})
    metrics = f"\nMetrics that hold from this round on:\n{changed}\n" if changed else ""
    asked = "\n".join(f"{n}. {as_league(r)}" for n, r in enumerate(plan["requests"][side], 1))
    focus = f"""Write one entry for each of these types, and only for these; your roster must match this list one to one.{new_type}
{focus_list(round_types)}
In each of them your new entry plays every {'algorithm' if problem else 'problem'} of the type, the old ones too; their code is in inbox/opponents/<type>/.
{metrics}"""
    requests = REPLY.format(asked) if asked else "Nothing in particular this round."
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
        trial = f"""Trials of a draft use {cfg['trial']['instances']} fresh instances: the {cfg['trial']['opponents']} strongest algorithms of the type play them, or those
you name, and so does your solver.py with twice the time. You get the regret of each run against the best found there. The
league's long runs find solutions at least as good, so there the regrets are at least as large."""
        own = f"""## Your problems
Each new problem is a family: an instance generator, with a README on why the family is hard. When the league admits it, it
makes all its instances at once from your generator, {c['pools']['score']} for the score and {c['pools']['trial']} for trials, and they never change. Then it runs your
solver.py for {c['minutes']} minutes with {c['seeds']} seeds on each: the best it finds is the reference.
What makes a problem good:
- legitimate and close to reality: the rules say what the statement says, and the difficulty comes from the structure
- a strong reference: the longer your solver.py runs the better its solution. A weak one hides how much room there is
- reachable in short time: the best known should be within reach of a good method in the algorithms' time, so that the gap is
  about method, not only about time. solver_short in the table is the regret of your own solver at that time
- room left: the strongest algorithms of the type stay clearly behind the best known
Less time is one way to raise the difficulty, but never the only one: the structure of a problem matters as much. The league
decides with the metric when a solution counts, early for at most {cfg['governance']['early_share']:.0%} of a type's problems. If your problem's application
needs quick answers, or its worst instances matter most, say so in outbox/to_league.md and why.
Your score for a problem is first_answer in the table: the lowest score among the first algorithms written after it. It is
known once the type has been played again, under the metric of that round, and does not change when the metric is tightened later.
""" + (f"\n{OWN_TYPES}" if cfg["new_types"] else "")
    else:
        trial = f"""Trials use the {c['pools']['trial']} fixed trial instances of each problem of the type, or of those you name, the newest problems first if
they are too many. You get the score under each problem's metric and the regrets, empty where nothing is known of an instance
yet. The table uses other instances you never see, so a change that only suits the trial instances is worthless."""
        own = f"""## Your algorithms
In each type, your entry usually improves on the type's strongest entry (refine); it may also be a new design. The type
card in kb/ records what was tried and did not work: do not walk that way again.
Your score is the last line but one of a page: the mean of your algorithm's column, over all problems of the type, old ones
too. A change that only suits the newest problem may do worse on the others.
Look at each problem's metric: it says where the next improvement counts. Your time is short, while the best known comes from
long runs: give a good solution early; regret10 and regret50 measure the quality at a tenth and at half of the time.

{SOLVE}"""
    return f"""# Round {t}: write your entries
{HEIR if heir else ''}
{focus}

{SCORE}

## What the league asks of you
{requests}
What the league should know, write to outbox/to_league.md.

## Time
You have {minutes:.0f} minutes, and time you do not use is lost: once your entries are saved, test and improve them. The trial
tool tells you how much time is left; never assume that it is running out. At the limit you are stopped from outside and
what is saved counts, so save each entry and an updated outbox/roster.json as soon as it is ready.

## Read
- inbox/brief.md: a letter from the league
- inbox/table/<type>.csv: the page of a type, problems x algorithms, each cell the score of that algorithm on that problem, with
  the metric of each problem. Its other columns: best, the best score of any algorithm; first_answer, what the first algorithm
  written after the problem left; last_gain, by how much the newest algorithm lowered the best score; best_regret, the best in
  raw regret; solver_short, the regret of the problem's own solver.py at the algorithms' time limit; references: while running,
  the best known is still provisional. The last lines are each algorithm's score and regret, averaged over its column.
  inbox/table/overview.csv has one line per type, inbox/table/metrics.csv every metric so far with its reason
- inbox/feedback/<type>.csv: the runs of the last rounds in that type, one line per run on an instance: score, regret, the
  regrets at a tenth and at half of the time, the objective reached, the best known now and whether it improved since the run,
  the time used, the reason of a failure
- inbox/types.csv: every type there has been{"; statement and rules of yours are in library/<family>/<code>/type/" if problem else "; inbox/types/ has the statement and the rules of each"}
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
              uses (the knowledge it uses: components in kb/lib/, notes in kb/methods/, names of skills; [] if none)
  README.md   at most 80 lines, with the sections {", ".join(f'"## {h}"' for h in README_HEADINGS[side])}
  {CODE_FILE[side]}
outbox/roster.json lists them:
  [{{"mode": "select", "id": "<full id>"}}, {{"mode": "refine", "parent": "<full id>", "dir": "<name>"}},
   {{"mode": "create", "dir": "<name>"}}]
uses is compared with the modules you import, the files you read and the skills you call up, and kept on record. It decides
which knowledge you revise from the scores in your reflection, so declare what the entry really rests on.
Write everything in English, notes and comments too; an entry with text in another script is refused.
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/{"; solver.py also " + " and ".join(sorted(OUTSIDE_SOLVERS)) if problem else ""}. Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input.

{own}
## Keep your library
It is yours: nobody else tidies it, and you will search it in every round to come. Whenever you field something better, or
see two entries that do the same, retire the weaker one. It stays on file and in the table.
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
inbox/table/<type>.csv is the page of each type after this round, inbox/results/<type>.csv has its runs of this round, one line
per run on an instance; inbox/opponent/ has the other side's new entries, with code; yours are in library/. Hold the results against the knowledge your entries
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
inbox/health.md is what code sees in your kb/: lines added and removed, files outside the skeleton, possible duplicates, files not used for long,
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
