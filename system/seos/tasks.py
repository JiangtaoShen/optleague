"""The task text each agent receives. Roles and beliefs are in prompts/ and stay fixed during a run."""
import json

from .classes import REGISTRY
from .kb import TOPICS
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS, README_HEADINGS

EVALUATIONS = """Evaluations in the tables: 1 = new problems against the previous algorithms, 2 = new algorithms against the previous
problems, 3 = new problems against new algorithms, called = entries the Meta-Agent called back against new ones, look_back =
new problems against older algorithms, first = problems of this round against the first algorithm of the class, yardstick =
older problems drawn at random, against the new, the previous and the first algorithm. Entries only meet within a class."""
YARDSTICK = """inbox/yardstick.csv is the fairest view of the algorithm side's progress: older problems drawn at random, and on the same
instances the mean gap of the class's first algorithm (a simple textbook method), of the best previous one and of the best
new one; new_better and new_worse count the instances on which the best new one beats or loses to the first."""


def knowledge(notes, limit):
    return f"""## Your knowledge base
You have {notes} notes; the limit is {limit}. Last, update kb/ with what you learned: {', '.join(f'kb/{k}/<note>.md' for k in TOPICS)}.
The first line of a note is its one-line summary. A note is worth keeping if it will still help in fifty rounds: a cause, a
technique that works and where, a mistake not to repeat. The tables already record what happened in a round, so never write
a note about a single round: correct or extend the note on that subject instead. To delete a note, write an empty
file in its place. The index.md files are generated.{" You are over the limit: merge notes first." if notes > limit else ""}"""


def sections(side):
    return ", ".join(f'"## {h}"' for h in README_HEADINGS[side])


def scales():
    return "\n".join(f"- {m.CODE} {m.NAME}: {m.SCALE}" for m in REGISTRY.values())


def meta(t, cfg, libraries, to_judge, publishable, state, review, alerts, experiments, minutes, notes):
    low_high = {k: f"{lo} to {hi}" for k, (_, lo, hi) in cfg["plan"].items()}
    gov, exp = cfg["governance"], cfg["experiment"]
    due = [i["id"] for i in state["issues"]["open"] if i["check_round"] <= t]
    step_back = f"""
## This is a review round
Step back from the last round and look at the whole run. You have more time and more experiments than usual.
- Is the system better than at the last review (round {state['last_review']})? In which classes, and how do you know? Test it: play today's
  best algorithms, those of earlier rounds and the first one of the class on the same problems, old and new.
- Go through all your issues. Which actions worked, which did not, and what did you overlook?
- Which of your habits should change? Put the answer into your knowledge base, and merge its notes.
""" if review else ""
    return f"""# Round {t}: {'review and ' if review else ''}plan

You have {minutes:.0f} minutes and {experiments} experiments.
{step_back}
## Read
- inbox/issues.yaml: your own list of open problems, with what you expected and when to check; the latest closed ones too
- inbox/yardstick.csv: see below; inbox/classes.csv: how long each class has waited and what there is
- inbox/scores.csv: round {t - 1}, one line per pair of entries; inbox/history.csv: median gap per round, evaluation and class
- inbox/experiments.csv: your earlier experiments
- inbox/activity.csv: what each side was given and did with it; inbox/replies.yaml: their answers to your requests
- inbox/last_plan.yaml: your last plan as it took effect within the limits; inbox/rosters.yaml: the entries that played; kb/index.md: your notes
- {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two libraries. In large classes the class index
  shows the strongest and the newest entries; all.md beside it lists all of them

{EVALUATIONS}
{YARDSTICK}
Both sides change every round, so a rising or falling gap in history.csv is not progress by itself.

What the gaps mean differs between the classes:
{scales()}
{alerts}
## Diagnose, test, follow up
Issues due for a check now: {due or 'none'}. Say for each whether the action worked, with numbers.
Then ask what holds the system back most at present. If you suspect something, test it with the experiment tool: any
problems against any algorithms of both libraries, up to {exp['max_entries']} of each and {exp['instances']} instances per problem. It takes 1 to 4 minutes.

## Judge
Read the code and README of these entries, which no one has judged yet: {to_judge or 'none this round'}.
Give a verdict for each one you have read; the others may come back later. You may also change the verdict on any entry in
rosters.yaml if new evidence speaks against it.

## Write
outbox/plan.json, after you have read, checked and judged. A plan made without looking at the tables is worthless. What is saved
at the time limit counts, so write it when a few minutes are left:
{{
 "classes": which of {list(REGISTRY)} are played this round, 1 to {len(REGISTRY)}. Both sides must field something in each of them.
     Fewer classes mean more work on each; a class that is never played cannot improve,
 "writers": ["problem", "algorithm"], or only one of them: the other side then pauses and its last entries stay in play,
 "opponents": [full IDs of older entries of both sides, in one list] that the new entries must also face, at most {gov['max_opponents']} per side.
     The other side sees their code. The latest entries of both sides are opponents anyway: naming them here changes nothing,
 "requests": {{"problem": [...], "algorithm": [...]}}, at most {gov['max_requests']} per side: what must be reached this round and why, as a result
     that can be checked, never how to do it. The side must fulfil it or explain with evidence why not,
 "generation_minutes": time for both sides to write, {low_high['generation_minutes']},
 "trials": test runs each side may request in that time (1 to 3 minutes each), {low_high['trials']},
 "problem_roster": most entries the problem side may field, {low_high['problem_roster']},
 "algorithm_roster": most entries the algorithm side may field, {low_high['algorithm_roster']},
 "instances_per_problem": {low_high['instances_per_problem']},
 "look_back": older entries per class and side, drawn at random, also for the yardstick, {low_high['look_back']},
 "third_evaluation": true to also play new problems against new algorithms,
 "curate": true to have the curators tidy both libraries (last done in round {state['last_curation']}),
 "review_next": true if you want the next round to be a review (the last was round {state['last_review']}, at the latest every {gov['review_every']}),
 "issues": changes to your list. New, without an id: {{"symptom": "...", "evidence": "...", "cause": "what you believe and how sure
     you are", "action": "...", "expected": "what you should see if it works", "check_round": {t + 5}}}. Existing: {{"id": "I-001", and the
     fields that change}}; to close it: "status": "solved" or "dropped", with "result": "what happened". At most {gov['max_issues']} open,
 "verdicts": [{{"id": "...", "legitimate": true or false, "reason": "what the code does and why that is fair or not"}}],
 "publish": [ids], only from {publishable or 'none this round'},
 "reasons": "what you changed and why, or why nothing needs to change, in 1-5 sentences"
}}
The whole round must end within {cfg['round_minutes']} minutes, your own time included. The match gets what is left, on {cfg['hpc']['cores']} cores.

outbox/to_problem_side.md and outbox/to_algorithm_side.md: your reading of the results for each side, at most 40 lines
each. Raw scores are attached by code.

{knowledge(notes, cfg['kb_max_notes'])}
"""


def unfinished(missing, minutes):
    return f"""# You stopped before the work was done

Still missing: {'; '.join(missing)}.
Do that now, then bring outbox/plan.json up to date: it is as you left it, and everything in it still counts. You have
about {minutes:.0f} minutes. This was the task:

"""


def generator(side, t, plan, cfg, notes, minutes):
    problem = side == "problem"
    tier = ", tier (fast | standard | extended = 0.1x, 1x, 10x the standard budget)" if problem else ""
    aim = ("Read the code of every opposing algorithm, name the assumption it depends on, and build a problem that breaks it. Another\n"
           "variation of a problem your library already has teaches nobody anything: look for a different kind of difficulty."
           if problem else
           "For every class, read the code of the opposing problems, work out what limits your current entry, and write a stronger\n"
           "one. A good solver keeps improving until its time or evaluation budget is used up. Your entries also meet older problems\n"
           "drawn at random, next to the first algorithm of the class: one that only answers the last problems gains nothing there.")
    meets = "problems meet the previous algorithms" if problem else "algorithms meet the previous problems"
    classes = "\n".join(f"### {m.CODE} {m.NAME}\n{m.INTERFACE}" for m in REGISTRY.values() if m.CODE in plan["classes"])
    asked = "\n".join(f"{n}. {r}" for n, r in enumerate(plan["requests"][side], 1))
    return f"""# Round {t}: write your entries

{aim}
A roster made only of old entries teaches nobody anything; field one only if you can say why nothing better is possible.

Classes in play this round: {', '.join(plan['classes'])}. Field at least one entry in each of them; entries of other classes are refused.

## What the Meta-Agent asks of you
{asked or 'Nothing in particular this round.'}
{"Fulfil each request, or show with evidence why it is wrong or impossible. How you do it is your decision. Answer in outbox/replies.json:" if asked else ""}
{'[{"request": 1, "done": true or false, "note": "what you did, or the evidence against it, in 1-2 sentences"}]' if asked else ""}

You have {minutes:.0f} minutes. That is ample: reading takes about a minute, writing a full entry one or two, a trial one to three.
The trial tool tells you how much time is left; never assume that it is running out. At the limit you are stopped from
outside and what is saved counts, so save each entry and an updated outbox/roster.json as soon as it is ready.

## Read
- inbox/brief.md: message from the Meta-Agent; inbox/scores.csv: scores of the last round in which each
  of these classes was played, one line per pair of entries; inbox/yardstick.csv: see below
- inbox/opponent/: what the other side fielded last, and older entries the Meta-Agent called back, with code
- inbox/feedback.yaml: your submissions that failed the checks last round, your entries the curator returned, and entries
  of both sides that the Meta-Agent declared illegitimate, each with the reason
- library/index.md: your library. In large classes the class index shows the strongest and the newest entries; search
  all.md beside it for the others; kb/index.md: your notes

{EVALUATIONS}
{YARDSTICK}

## Test
You may ask for {plan['trials']} trials with the trial tool. A trial plays 1 to {cfg['trial']['max_entries']} entries (drafts, or library entries for comparison)
against the entries in inbox/opponent/ of the same class, on fresh instances. A first version is rarely right: test it,
find out why it does not do what you expected, improve it and test again. Do not field a draft that did worse than what you
already have. Problems of tier extended are tried with the standard budget. Trials are not scores: the match uses new
instances, so a change that only suits the trial is worthless.

## Write
Field at most {plan[f'{side}_roster']} entries; {meets} of the same class. Each entry is one of
  select  an existing entry of your library, unchanged
  refine  a new version of an existing entry
  create  something new
For refine and create, make a folder outbox/<name>/ with
  card.yaml   name (3-40 characters: a-z 0-9 -), class, summary (one line, at most 60 characters){tier}
  README.md   at most 80 lines, with the sections {sections(side)}
  {CODE_FILE[side]}
outbox/roster.json lists them:
  [{{"mode": "select", "id": "<full id>"}}, {{"mode": "refine", "parent": "<full id>", "dir": "<name>"}},
   {{"mode": "create", "dir": "<name>"}}]
An entry the curator returned can play but not be published. Correct its README in outbox/<full id>.md, or its code with
"refine".

## Problem classes
{classes}
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}. Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input. A problem is only scored if the reference solver finishes: LKH gets up to 240 s in a
match and 120 s in a trial, which 2000 badly clustered points can exceed.

{knowledge(notes, cfg['kb_max_notes'])}
"""


def repair(failed, minutes):
    return f"""# Repair

These entries failed the automatic checks:

{json.dumps(failed, indent=1)}

Fix the files under outbox/ in place. You have about {minutes:.0f} minutes. Error code E17 means the entry is not accepted: leave it
alone. Do not change roster.json.
"""


def curator(side, library, waiting, minutes):
    return f"""# Tidy the {side} library

The library is {library} (start at index.md; in large classes all.md beside a class index lists every entry;
read-only for you). You have about {minutes:.0f} minutes.

1. Review these entries: {waiting or 'none waiting'}. Does the README describe what the code really does, is the
   summary accurate, would another agent find and reuse it? Approve only what you have compared with its code. If README
   and code disagree, correct the README when the code is clearly what was meant; return the entry when the code does not
   do what it is supposed to do or you cannot tell.
2. Tidy: find near-duplicates and entries that no longer add anything.

## Write
outbox/actions.json, a list of
  {{"action": "approve",   "id": "..."}}                                standards met
  {{"action": "return",    "id": "...", "reason": "..."}}               sent back to its author: say exactly what is wrong
  {{"action": "summary",   "id": "...", "text": "..."}}                 better one-line summary, at most 60 characters
  {{"action": "supersede", "id": "...", "by": "...", "reason": "..."}}  near-duplicate of a better entry, same class
  {{"action": "archive",   "id": "...", "reason": "..."}}               no longer useful in play, kept for reference
outbox/<id>.md for every README you correct: the full new text, at most 80 lines, with the sections
{sections(side)}.

You cannot change code, and nothing is ever deleted. Whether an entry is legitimate is the Meta-Agent's decision.
"""
