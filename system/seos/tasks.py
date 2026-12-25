"""The task text each agent receives. The roles are in prompts/ and stay fixed during a run."""
import json

from . import skills
from .catalogue import SECONDS
from .library import CODE_FILE, CONTEXT
from .lint import ALLOWED_IMPORTS, OUTSIDE_SOLVERS, README_HEADINGS
from .metric import TIMES, WORST, in_words
from .worker.main import LEAST_MARGIN


GAP = """The gap says how far a run stays behind the problem's own solver.py, which had minutes on the same instance: 0.05 is 5 %
worse, 0 as good, below 0 better, 1 no valid solution. Code computes it."""

PAGE = """one page: a row per problem, a column per algorithm. A cell is the raw result, the mean objective of the algorithm
  over the problem's instances; the first line says whether lower or higher is better. Compare within a row.
  Blank: not run yet; N/A: the algorithm does not handle such instances; "2 failed, else 105": the mean of its other runs.
  Behind the cells:
  solver     the same for the problem's solver.py
  gap        that of the best algorithm
  The last line: on how many problems each algorithm is the best"""

SKILLS = f"""## Skills
What you know of a method, or how you work in a kind of situation, you may keep as a skill: kb/skills/<name>/SKILL.md, which
begins with exactly these lines:
---
name: <the name of its folder: a-z 0-9 -, at most 40 characters>
description: <when it applies, one line of at most {skills.DESCRIPTION} characters>
---
The descriptions of your skills are before you in every call, and you call one up with the Skill tool as {skills.PLUGIN}:<name>. A skill
says when to use what and why, and when not to, with the evidence; its code is in kb/lib/. SKILL.md has at most {skills.LINES} lines and no !` or ```!;
other files in its folder you read as files. Aim for {{soft}} skills at most; {skills.MOST} is the limit. A skill that breaks these rules is
not loaded, and you are told why."""


def refusals(refused):
    return f"\nSkills not loaded: {'; '.join(refused)}." if refused else ""


GUIDE = {"algorithm": "for each structure a problem can have, the method to try first, why, and when it does not fit",
         "problem": "for each kind of method, the structure on which it fails, why, and when it copes"}


def kb_rules(side, cfg):
    k = cfg["kb"]
    return f"""## Your own space
kb/ is your expertise: your best current understanding, kept in order. Your conversation goes on from round to round until its
context reaches a limit; then a new one takes over, which knows only kb/ and your library.
The league sets the skeleton of kb/, you decide its content:
- kb/guide.md: what you know across types, written for a type you have never seen, at most 80 lines: {GUIDE[side]}
- kb/README.md: the index, at most 150 lines. Every file must be found from here; results and history do not belong in it
- kb/lib/: reusable components, each with a note on its interface and a small test
- kb/types/<type>/card.md: the type card, at most 40 lines: its structure, the components that work, the strongest entries,
  known weaknesses, and what was tried and did not work
- kb/skills/: methods and ways of working, see below
- kb/scratch/: scripts for the moment. What stays untouched for {k['scratch_rounds']} rounds, code deletes
New code starts in scratch/, moves to types/<type>/ once it is used in a type, and to lib/ once it is used in a second one. Keep one
version of each. Budget: kb/ at most {k['max_bytes'] / 1e6:.0f} MB, lib/ about {k['lib_modules']} modules. To delete a file, write it empty.
Your entries may import Python modules you keep in kb/: kb/lib/ls.py is `from lib import ls`, under the same rules as entry code.
When an entry is accepted, the modules it imports are copied into it, so later changes to kb/ do not change it; the other
side sees them with its code.

{SKILLS.format(soft=k['skills_soft'])}"""


def kb_line(kb, cfg):
    (files, size), refused = kb
    over = " You are over the limit: make room first." if size > cfg["kb"]["max_bytes"] else ""
    return (f"kb/: {files} file{'' if files == 1 else 's'}, {size / 1e6:.2f} MB of {cfg['kb']['max_bytes'] / 1e6:.0f} MB.{over}{refusals(refused)}")


HEIR = "\nAn earlier conversation of yours handed over to you in kb/handover.md."


def handing_over():
    return """
## Hand over
After this round a new conversation takes over, which knows nothing of this one. Write
kb/handover.md for it: what you are pursuing and why, and what you would do next.
"""


# ---------- the Meta-Agent ----------
PLAN_JSON = """{{
 "algorithm": {{"type": "<type>", "metric": {{"<problem>": {{"weight": 0.7, "at": 1, "over": "mean"}}, ...}}, "trials": <{least} to {most}>, "reason": "citing the table"}},
 "problem": {{"type": "<type>", "metric": {{"<algorithm>": {{"weight": 1, "at": 1, "over": "mean"}}, ...}}, "trials": <{least} to {most}>, "reason": "citing the table"}},
 "verdicts": [{{"id": "...", "legitimate": true or false, "reason": "what the code does and why that is fair or not"}}]
}}
"type" is the page a side works on{new}. Its metric names 1 to {targets} problems of it for the algorithm side to design for, or 1 to {targets} of
its algorithms for the problem side to pose against, and for each:
  weight  how much it counts, above 0 and at most 1; code scales the weights to sum to 1
  at      the share of the time limit at which the solution of a run is taken: {times}
  over    mean of all instances, or worst: the mean of the {worst} with the largest gaps
The weighted gap is the number a side improves in its trials, the algorithm side downwards, the problem side upwards, and by
which code admits its entry; "trials" is how many it makes, from {least} to {most}. A side also sees the code of the
entries in its metric; your reasons are for the record."""


def meta(t, cfg, libraries, to_judge, minutes, resumed=False):
    """The whole task when a conversation starts; while it goes on, only what is new in this round.
    to_judge: {entry: [its files]}."""
    g = cfg["governance"]
    new = '; {"type": "new", "trials": ..., "reason": "..."} asks the problem side to define a new type instead' if cfg.get("new_types", True) else ""
    plan = PLAN_JSON.format(new=new, targets=g["targets"], times=", ".join(f"{x:g}" for x in TIMES), worst=WORST, least=g["trials"][0], most=g["trials"][1])
    judge = "\n".join(f"- {i}: {', '.join(files)}" for i, files in to_judge.items()) or "None this round."
    if resumed:
        return f"""# Round {t}: plan

You have {minutes:.0f} minutes. inbox/ and the libraries are updated for this round and outbox/ is empty; files, formats and
limits are as before.

## Judge
Not judged yet, each with the files to read, as before: a .diff has every change against the code of a parent judged before.
Read every file to its end, then give a verdict:
{judge}

## Write
outbox/plan.json, as before:
{plan}
"""
    return f"""# Round {t}: plan

You have {minutes:.0f} minutes.

## Read
- inbox/table/overview.csv: one line per type; the columns are below
- inbox/table/<type>.csv: {PAGE}
- inbox/types.csv: every type there has been, what it is about, and why it was closed if it was
- inbox/reports.yaml: of each side, what it changed in every trial of the last round and what came of it, and whether its entry was
  entered or why not
- inbox/last_plan.json: your last plan; {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two
  libraries, by type

{GAP}

The overview:
- algorithms: how many the algorithm side has written; unanswered: how many problems nobody has worked on since they came
- gap: the mean over the problems
- gains: of the last three rounds in which the algorithm side worked there, the largest gain of its new algorithm on any
  problem; opened: of the last three in which the problem side did, the gap its new problem opened; - if nothing was entered

## Judge
These entries wait for a verdict, each with the files to read; read them to the end. Where the parent of an entry was judged
before, inbox/changes/<id>.diff stands for its code: every change of the code and its modules against the parent, with {CONTEXT}
lines around each. Those you do not get to come back later.
{judge}
With new evidence you may also change the verdict on an entry that has played.
An entry that defines a type brings the statement, the rules and the simple method of its type, which is the type's first
algorithm: judge them too. The rules must say exactly what the statement says; it must be a real optimisation problem, close
to a real application, whose difficulty comes from its structure; and it must differ from the other types in what is decided
or allowed. If the rules themselves are wrong or can be tricked, give a verdict with the
type code as id and legitimate false: the type is closed for good, with all its entries.

## Write outbox/plan.json
What is saved at the time limit counts.
{plan}
Code checks the plan. One that fails is sent back to you with the reasons, and you have at least {cfg['minutes']['plan_again']} minutes to correct it.

Write everything in English.
"""


def plan_back(errors, minutes):
    return f"""# Your plan did not pass the check

{chr(10).join(f'- {e}' for e in errors)}

Do what is missing, then correct outbox/plan.json: it is as you left it, and everything else in it still counts. You have about
{minutes:.0f} minutes.
"""


# ---------- the two sides write ----------
OWN_TYPES = f"""## Defining a new type
Any combinatorial optimisation problem that can be stated on paper, best one from a real application: production
scheduling, logistics, energy, networks, allocation of resources. What has to hold: the whole instance is known at the start,
the solution is a JSON value, and every instance has a feasible solution.
A folder that defines a type holds, besides README.md and generator.py with generate(seed) -> instance (a JSON object, made
in under 30 s, the same for the same seed and different for different seeds):
  card.yaml     as above, with a new class code XX.YYYY (two letters for the family, 2 to 8 letters or digits for the type,
                starting with a letter; the code is also in the IDs), and
                type: {{title: "...", structure: "...", objective: minimize or maximize, seconds: {SECONDS[0]} to {SECONDS[1]}}}
                structure, in at most 160 characters: what is decided, what constrains it and what it costs.
                seconds is the time limit of a run, set for good, the same for every problem of the type
  statement.md  everything the algorithm side needs, at most 120 lines: instance format with all fields and limits, solution
                format, constraints with the tolerance for real numbers, objective, a tiny example with its cost
  rules.py      check_instance(instance): raises ValueError if an instance breaks a limit of the statement;
                evaluate(instance, solution) -> number: raises ValueError, with the reason, if the solution breaks a
                constraint. It must check everything, give the same value every time, take under 0.5 s, and not change the instance.
                Gaps are relative to the objective, so good solutions must stay clearly away from 0: where the natural
                objective can reach 0 (a count of violations, a lateness), add a fixed constant that the statement names
  simple.py     solve(instance, budget_s, seed, report): the obvious method, written honestly. It becomes the first
                algorithm of the type (simple-method), and solver.py must beat it by at least {LEAST_MARGIN:.0%} on average
  solver.py     solve(instance, budget_s, seed, report): the best you can do, and the longer it runs the better: it keeps
                calling report with better solutions. The algorithm side never sees it. It may use scipy.optimize.milp, and it alone
                may import {' and '.join(sorted(OUTSIDE_SOLVERS))} (LKH for tours, PyVRP for vehicle routing)
solve() returns a solution and calls report(solution) for every better one it finds on the way: at the time limit the process is
killed and the best reported one counts.
Use the trials to make the rules sound and the solver strong.
Once a type is in, it does not change. More problems of it need only card.yaml (without type), README.md and generator.py,
and solver.py when you have a better one. Your types are in library/<family>/<code>/type/, beside
the problems of each.
"""
SOLVE = """## What you write
algorithm.py with solve(instance: dict, budget_s: float, seed: int, report). It returns a solution in the format of the
statement, and calls report(solution) whenever it has found a better one: at the time limit the process is killed and the
best reported solution counts. Code that only chooses between algorithms that exist is not a new algorithm.
It may also have applies(instance) -> bool, quick and without solving anything: False says that the method cannot treat the
structure of such an instance, which the README names. Its cell is then N/A and counts neither for nor against it.
"""


def generator(side, t, plan, cfg, kb, minutes, about, resumed=False, heir=False):
    """about: (title, structure, whether an algorithm of this side exists) of the round's type, or None if there is none."""
    problem, c, n = side == "problem", cfg["instances"], plan["trials"][side]
    if problem and plan["new_type"]:
        focus = """Define a new type of problem, with its first problem. Nothing else is asked of you this round.
Your number is the gap that the type's simple method leaves to your solver.py: raise it. This round the last version that is fit to be
entered is your entry, not the one with the best number, so mend the rules whenever you find a fault in them."""
    else:
        title, structure, answered = about
        counts = "\n".join(f"- {i}: {in_words(rule)}" for i, rule in plan["metric"][side].items())
        focus = f"""Your type this round is {plan['pages'][side]} {title}: {structure.rstrip('.')}.{'' if answered else ' NEW TO YOU.'}
Write one new {'problem of it against these algorithms' if problem else 'algorithm of it for these problems'}, whose code is in inbox/targets/. This is your metric:
{counts}
The weighted gap is your number: {'raise' if problem else 'lower'} it. Once entered, your {'problem is played by every algorithm' if problem else 'algorithm plays every problem'} of the type."""
    if resumed:
        return f"""# Round {t}: write your entry

{focus}

You have {minutes:.0f} minutes, {n} trials to make and up to {cfg['bench']['per_round']} benches. inbox/ is updated for this
round; outbox/ still has your drafts if none was entered last round. The steps, files, formats and limits are as before.

{kb_line(kb, cfg)}
"""
    if problem:
        trial = f"""A trial makes {cfg['trial']['instances']} instances, the same in all trials of a round: the algorithms of your metric play them, and your solver.py runs {c['minutes']} minutes on each with
{c['seeds']} seeds. It takes about {c['minutes'] + 1} minutes. An algorithm whose applies() says no is N/A: it is left out and the others take its
share, but at least {cfg['trial']['least_weight']:.0%} of the weight must have played.
Your problem is entered if every algorithm that played is left with a gap of at least {cfg['trial']['least_gap']:g}."""
        own = f"""## Your problems
Each new problem is a family: an instance generator, with a README on why the family is hard. When it is admitted, all its
instances are made at once, {c['pools']['score']} for the table and {c['pools']['trial']} for trials, and in its first match your solver.py runs on each as in a trial. None
of this ever changes. Where algorithms beat your solver, improve it before you change the problem. If you leave solver.py out,
the last one of the type is used.
What makes a problem good, besides its gap:
- legitimate and close to real applications
- new in structure among the problems of the page
- within reach: the next algorithms can close its gap step by step
""" + (f"\n{OWN_TYPES}" if cfg["new_types"] else "")
    else:
        trial = f"""A trial runs the draft on the {c['pools']['trial']} fixed trial instances of each problem of your metric with {cfg['trial']['seeds']} seeds; in the first trial
the best algorithm of each so far runs too, on the same instances and seeds: that is your baseline. The table uses other instances.
Your algorithm is entered if its weighted gap is lower than that of the baseline beyond noise. A problem your
applies() says no to is N/A: it is left out of both and the others take its share, but at least {cfg['trial']['least_weight']:.0%} of the weight must have
played.
compile_s is the time numba still compiled inside the run, which is lost for the search: it should be 0."""
        own = SOLVE
    return f"""# Round {t}: write your entry
{HEIR if heir else ''}
{focus}

{GAP}

## Iterate
You make {n} trials this round, one after the other:
1. Look at what your metric names: where is the gap, on which instances, at what time, and why?
2. Write the version that should gain most now, and try it: a small change, a new component, or the whole {'problem' if problem else 'algorithm'}
   written anew. In `change` say what you started from, which cause you address and what you did.
3. Learn from the result. Then choose the parent of the next version among those evaluated so far; it need not be the best, the
   choice is yours. outbox/ has the version you tried last; the pick tool puts any other back. Go on with 1.
Your first version starts from an entry of your library, from what you have in kb/, or from nothing.
After the last trial the best version is your entry{', except in a round for a new type,' if problem and cfg["new_types"] else ''} and is put back in outbox/. Bring its README.md up to date; its code stays as
the trial ran it.

{trial}
In the results, gap10 and gap50 are the gaps at a tenth and at half of the time.
With the bench tool you may run {cfg['bench']['per_round']} scripts from kb/ or outbox/ on the cluster, for any test of your own.

You have {minutes:.0f} minutes, in which waiting for the cluster does not count; the trial tool tells you how much is left. If they run out before the last trial, nothing is entered and your
best version stays in outbox/ for the next round.

## Read
- inbox/table/{plan['pages'][side] or '<type>'}.csv: {PAGE}
- inbox/types.csv: every type there has been{"; statement and rules of yours are in library/<family>/<code>/type/" if problem else "; inbox/types/ has the statement and the rules of each"}
- inbox/feedback.yaml, if there is one: what could not be accepted from you last round, and the entries the league declared
  illegitimate, each with the reason
- kb/guide.md and kb/README.md, and from there what you need; library/index.md is your library

## Write
The entry is a folder outbox/<name>/ with
  card.yaml   name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters),
              parent (the full id of the entry of your library it is a new version of; leave it out for something new)
  README.md   at most 80 lines, with the sections {", ".join(f'"## {h}"' for h in README_HEADINGS[side])}
  {CODE_FILE[side]}
Write everything in English; an entry with text in another script is refused.
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/{"; solver.py also " + " and ".join(sorted(OUTSIDE_SOLVERS)) if problem else ""}. Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input.

{own}
{kb_rules(side, cfg)}
{kb_line(kb, cfg)}
"""


def go_on(done, need, minutes):
    return f"""# Go on

You stopped after {done} of the {need} trials of this round, and nothing is entered before all are made. You have {minutes:.0f} minutes. Go on
until the last trial.
"""


def reflect(side, t, minutes, handover=False):
    made, lesson = ("problems", "which kinds of method fail on which structures, and why") if side == "problem" else \
        ("algorithms", "which structures call for which methods, and why, within one type and across types")
    return f"""# After the match of round {t}: reflect and consolidate

The match of this round is over. You have about {minutes:.0f} minutes.

## 1. Sum up
inbox/trials.yaml has your trials of this round: from which trial each was made, what you changed and why, what came of it, and
whether it was the best so far. For each, was the cause you had in mind the right one? inbox/table/<type>.csv is the page after this round. inbox/results/<type>.csv has its runs of this round, one
line per run on an instance: the gaps at the end, at a tenth and at half of the time, the objective, that of the problem's
solver.py, the time used, how much of it numba compiled, and the reason of a failure. inbox/opponent/ has the other side's new
entry, if there is one, with code; yours is in library/ if it was entered.
Hold the results against the knowledge your entries rest on: what worked, what did not, and why. What holds in other types too?

## 2. Put it in order
Work this round's experience into kb/: revise the skills and type cards you used according to the results, with the evidence.
What was tried and did not work goes into the type card; what has held in a second type too moves from the card into a skill.
Merge what says the same; delete what was shown not to work. Order notes by subject, not by round.

## 3. Internalise
Turn what you learned into knowledge your next {made} are built on, above all {lesson}: a component in
kb/lib/, a skill that says when to use what and why. Hold kb/guide.md against this round: confirm or correct what you followed, add
what helps with a type you have never seen, delete what is wrong.

## 4. The health report
inbox/health.md is what code sees in your kb/: files outside the skeleton, possible duplicates, files not used for long,
files your notes name but that are not there, files missing from README.md, skills not loaded, what code deleted from scratch/ this round. Deal with each.
{handing_over() if handover else ""}"""


def repair(failed, minutes):
    return f"""# Repair

Your entry failed the automatic checks:

{json.dumps(failed, indent=1)}

Fix the files under outbox/ in place, and kb/ where an error lies in a module of it. You have about {minutes:.0f} minutes.
Keep the name of the folder and the entry's class.
"""
