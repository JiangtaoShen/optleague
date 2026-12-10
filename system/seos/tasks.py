"""The task text each agent receives. Roles and beliefs are in prompts/ and stay fixed during a run."""
import json

from .classes import REGISTRY
from .kb import TOPICS
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS, README_HEADINGS

EVALUATIONS = """Evaluations in the tables: 1 = new problems against the previous algorithms, 2 = new algorithms against the previous
problems, 3 = new problems against new algorithms, look_back = new entries against older ones. Entries only meet within
the same problem class."""
KNOWLEDGE = f"""## Your knowledge base
Last, update kb/ with what you learned: {', '.join(f'kb/{k}/<note>.md' for k in TOPICS)}. The first line of a
note is its one-line summary. Merge and correct notes instead of piling them up. The index.md files are generated."""


def sections(side):
    return ", ".join(f'"## {h}"' for h in README_HEADINGS[side])


def meta(t, cfg, libraries, to_judge, publishable, last_curation):
    low_high = {k: f"{lo} to {hi}" for k, (_, lo, hi) in cfg["plan"].items()}
    return f"""# Round {t}: plan it

## Read
- inbox/scores.csv: all scores of round {t - 1}; inbox/rosters.yaml: the entries that played
- inbox/history.csv: median gap per round, evaluation and class
- inbox/progress.csv: median gap by the round the problem and the algorithm were made in
- inbox/activity.csv: what each side was given and what it did with it
- kb/index.md: your notes
- {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two libraries. In large classes the class index
  shows the strongest and the newest entries; all.md beside it lists all of them

## Judge
Read the code and README of these entries, which no one has judged yet: {to_judge or 'none this round'}.
Give a verdict for each one you have read; the others may come back later. You may also change the verdict on any entry in
rosters.yaml if new evidence speaks against it.

{EVALUATIONS}
Both sides change every round, so a rising or falling gap in history.csv is not progress by itself. progress.csv shows
progress: newer algorithms should do better on the same old problems, newer problems should be harder for the same old
algorithms.

## Write
outbox/plan.json with exactly these keys:
{{
 "generation_minutes": time for both sides to write, {low_high['generation_minutes']},
 "trials": test runs each side may request in that time (1 to 3 minutes each), {low_high['trials']},
 "problem_roster": most entries the problem side may field, {low_high['problem_roster']},
 "algorithm_roster": most entries the algorithm side may field, {low_high['algorithm_roster']},
 "instances_per_problem": {low_high['instances_per_problem']},
 "look_back": older entries per class and side that play this round's entries, {low_high['look_back']},
 "third_evaluation": true to also play new problems against new algorithms,
 "curate": true to have the curators tidy both libraries (last done in round {last_curation}),
 "verdicts": [{{"id": "...", "legitimate": true or false, "reason": "what the code does and why that is fair or not"}}],
 "publish": [ids], only from {publishable or 'none this round'},
 "reasons": "why this allocation, in 1-5 sentences"
}}
The whole round must end within {cfg['round_minutes']} minutes, your own time included. The match gets what is left, on {cfg['hpc']['cores']} cores.

outbox/to_problem_side.md and outbox/to_algorithm_side.md: your reading of the results for each side and any request for
this round, at most 40 lines each. Raw scores are attached by code.

{KNOWLEDGE}
"""


def generator(side, t, plan, cfg, notes, minutes):
    problem = side == "problem"
    tier = ", tier (fast | standard | extended = 0.1x, 1x, 10x the standard budget)" if problem else ""
    aim = ("Read the code of every opposing algorithm, name the assumption it depends on, and build a problem that breaks it."
           if problem else
           "For every class, read the code of the opposing problems, work out what limits your current entry, and write a stronger\n"
           "one. A good solver keeps improving until its time or evaluation budget is used up.")
    meets = "problems meet the previous algorithms" if problem else "algorithms meet the previous problems"
    classes = "\n".join(f"### {m.CODE} {m.NAME}\n{m.INTERFACE}" for m in REGISTRY.values())
    return f"""# Round {t}: write your entries

{aim}
A roster made only of old entries teaches nobody anything; field one only if you can say why nothing better is possible.

You have {minutes:.0f} minutes. That is ample: reading takes about a minute, writing a full entry one or two, a trial one to three.
The trial tool tells you how much time is left; never assume that it is running out. At the limit you are stopped from
outside and what is saved counts, so save each entry and an updated outbox/roster.json as soon as it is ready.

## Read
- inbox/brief.md: message from the Meta-Agent; inbox/scores.csv: raw scores of round {t - 1}
- inbox/opponent/: what the other side fielded, with code
- inbox/feedback.yaml: your submissions that failed the checks last round, your entries the curator returned, and entries
  of both sides that the Meta-Agent declared illegitimate, each with the reason
- library/index.md: your library. In large classes the class index shows the strongest and the newest entries; search
  all.md beside it for the others; kb/index.md: your notes ({notes}, limit {cfg['kb_max_notes']})

{EVALUATIONS}

## Test
You may ask for {plan['trials']} trials with the trial tool. A trial plays 1 to {cfg['trial']['max_entries']} entries (drafts, or library entries for comparison)
against the other side's previous entries of the same class, on fresh instances. A first version is rarely right: test it,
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
Only these exist.

{classes}
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}. Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input. A problem is only scored if the reference solver finishes: LKH gets up to 240 s in a
match and 120 s in a trial, which 2000 badly clustered points can exceed.

{KNOWLEDGE}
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
