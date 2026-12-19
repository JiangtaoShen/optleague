"""The task text each agent receives. Roles and beliefs are in prompts/ and stay fixed during a run."""
import json
import re

from .catalogue import SECONDS
from .library import CODE_FILE
from .lint import ALLOWED_IMPORTS, README_HEADINGS

EVALUATIONS = """Evaluations in the tables: 1 = new problems against the previous algorithms, 2 = new algorithms against the previous
problems, 3 = new problems against new algorithms, called = entries {caller} called back against new ones, look_back =
new problems against older algorithms, first = problems of this round against the first algorithm of the type, yardstick =
older problems drawn at random, against the new, the previous and the first algorithm. Entries only meet within a type."""


def as_league(text):
    """The two sides know only the league: any name of the Meta-Agent in what reaches them becomes the league."""
    return re.sub(r"\b(?:the\s+)?meta[\s_-]*agent\b", "the league", str(text), flags=re.I)


def evaluations(caller):
    return EVALUATIONS.format(caller=caller)
YARDSTICK = """inbox/yardstick.csv is the fairest view of the algorithm side's progress: older problems drawn at random, and on the same
instances the mean gap of the type's first algorithm (a simple method), of the best previous one and of the best new one;
new_better and new_worse count the instances on which the best new one beats or loses to the first."""
TYPES_CSV = """inbox/types.csv lists every problem type there is, with its structure, its reference_time, how much there is of it,
and the gaps of its first algorithm, of the algorithm side's first own answer and of its latest; """


def types_text(library=None):
    """Where the statement and rules of each type are: all in inbox/types/, or for the types the problem side defined, beside
    them in the problem library."""
    if library is None:
        return TYPES_CSV + """inbox/types/<type>.md is the full statement of a type, and for a type the problem side defined,
inbox/types/<type>.rules.py the code that decides what is valid and what it costs."""
    return TYPES_CSV + f"""inbox/types/<type>.md is the statement of each of the three types the league started with.
A type the problem side defined has its folder {library}/<FAMILY>/<CODE>/type/: type.yaml, statement.md and rules.py, the code
that decides what is valid and what it costs."""
REFERENCES = """The reference of a gap is a lower bound in PK.OBPP and one run of LKH in RT.TSP. In RT.CVRP it is PyVRP, and in a type the
problem side defined its solver.py: both run under the same rules with reference_time times the algorithms' time. ngap is the
gap in units of the gap of the type's first algorithm on the same instance: 0 = as good as the reference, 1 = as good as the
first algorithm."""


def knowledge(kb, limit, code=False, others="Nobody else reads it or tidies it.", memory=None):
    (files, size), changed = kb
    over = " You are over it: make room first." if size > limit else ""
    entries = """
Your entries may import Python modules you keep there: kb/tools/ls.py is `from tools import ls` or `import tools.ls`, under the
same rules as entry code. When an entry is accepted, the modules it imports are copied into it, so later changes to kb/ do
not change it; the other side sees them with its code.""" if code else ""
    memory = memory or MEMORY.format(kept="your library and your archive" if code else "your issues and the tables in inbox/")
    return f"""## Your own space
kb/ is yours: notes, code, data, tools, in whatever form and order you choose. {memory} {others} It holds {files} file{'' if files == 1 else 's'}, {size / 1e6:.1f} MB; the limit is {limit / 1e6:.0f} MB.{over}
Since your last round: {'; '.join(changed) or 'no change'}.
To delete a file, write it empty. What you empty or cut to less than half is kept in attic/, as it was.{entries}"""


def sections(side):
    return ", ".join(f'"## {h}"' for h in README_HEADINGS[side])


MEMORY = """Your conversation goes on from round to round until its context is nearly full; then a new
one takes over, which knows only what is here and in {kept}."""
META_MEMORY = MEMORY.format(kept="your issues and the tables in inbox/")
HEIR = "\nAn earlier conversation of yours handed over to you in kb/handover.md."


def handing_over(context, window, besides, who):
    return f"""
## Hand over
Your conversation is nearly full ({context:,} of {window:,} tokens): after this round a new one takes over, which knows
nothing of it. Besides {besides}, write kb/handover.md for it: what you are pursuing and why, what you have learned about
{who} and about your own means, and what you would do next.
"""


def kb_line(notes, changed, limit):
    files, size = notes
    over = " You are over the limit: make room first." if size > limit else ""
    return f"""kb/: {files} file{'' if files == 1 else 's'}, {size / 1e6:.1f} MB of {limit / 1e6:.0f} MB.{over} Since your last round: {'; '.join(changed) or 'no change'}."""


def meta(t, cfg, libraries, to_judge, publishable, state, review, experiments, minutes, notes, changed, resumed=False,
         handover=None, heir=False):
    """The whole task when a conversation starts; while it goes on, only what is new in this round.
    handover: (context, window) when this is the conversation's last round; heir: a conversation handed over to this one."""
    low_high = {k: f"{lo} to {hi}" for k, (_, lo, hi) in cfg["plan"].items()}
    gov, exp = cfg["governance"], cfg["experiment"]
    due = [i["id"] for i in state["issues"]["open"] if i["check_round"] <= t]
    step_back = f"""
## This is a review round
Step back from the last round and look at the whole run. You have more time and more experiments than usual.
- Is the system better than at the last review (round {state['last_review']})? In which types, and how do you know? Test it: play today's
  best algorithms, those of earlier rounds and the first one of the type on the same problems, old and new.
- Does experience carry over? Compare the algorithm side's first answers to new types early and late in the run (types.csv).
- Which types are mastered, and how do you know? Which were left before they were, and should come back?
- Go through all your issues. Which actions worked, which did not, and what did you overlook?
- Which of your habits should change? Put the answer into kb/.
""" if review else ""
    due_text = f'Issues due for a check now: {due}. Say for each whether the action worked, with numbers.' if due else 'No issue is due for a check.'
    last = handing_over(*handover, "your plan", "the two sides") if handover else ""
    if resumed:
        return f"""# Round {t}: {'review and ' if review else ''}plan

You have {minutes:.0f} minutes and {experiments} experiments. inbox/ and the libraries are updated for this round and outbox/ is
empty; files, formats and limits are as before.
{step_back}
## Diagnose and follow up
{due_text}

## Judge
Not judged yet: {to_judge or 'none this round'}. Give a verdict for each one you have read.

## Write
outbox/plan.json, outbox/to_problem_side.md and outbox/to_algorithm_side.md, as before. publish only from
{publishable or 'none this round'}; the last review was round {state['last_review']}.
{last}
{kb_line(notes, changed, cfg['kb_max_bytes'])}
"""
    return f"""# Round {t}: {'review and ' if review else ''}plan

You have {minutes:.0f} minutes and {experiments} experiments.{HEIR if heir else ''}
{step_back}
## Read
- inbox/issues.yaml: your own list of open problems, with what you expected and when to check; the latest closed ones too
- inbox/yardstick.csv and inbox/types.csv: see below
- inbox/scores.csv: round {t - 1}, one line per pair of entries; inbox/history.csv: median gap per round, evaluation and type
- inbox/experiments.csv: your earlier experiments
- inbox/activity.csv: what each side was given and did with it; inbox/replies.yaml: their answers to your requests;
  inbox/from_problem_side.md and inbox/from_algorithm_side.md: what they want you to know
- inbox/spaces.csv: the files of each side's own space (kb/) and of its archive, which it writes after each match: sizes,
  changes since its last round, and how many entries import each. Their content is closed to you
- inbox/last_plan.yaml: your last plan as it took effect within the limits, and the entries each side fielded; kb/: your own space
- {libraries['problem']}/index.md and {libraries['algorithm']}/index.md: the two libraries, by type. In large types the index
  shows the strongest and the newest entries; all.md beside it lists all of them

{evaluations('you')}
{YARDSTICK}
{types_text(libraries['problem'])}
Both sides change every round, so a rising or falling gap in history.csv is not progress by itself.

{REFERENCES}

## Diagnose and follow up
{due_text}
The experiment tool plays up to {exp['max_entries']} problems against up to {exp['max_entries']} algorithms, with up to {exp['instances']} instances per problem
and {exp['max_runs']} runs in all.

## Judge
Read the code and README of these entries, which no one has judged yet: {to_judge or 'none this round'}.
Give a verdict for each one you have read; the others may come back later. You may also change the verdict on any entry in
last_plan.yaml under "fielded" if new evidence speaks against it. An entry whose README was corrected by its side comes back for a new verdict,
also one you declared illegitimate: if the README was the only fault and is right now, it may play again.
An entry that defines a type brings statement.md and rules.py in the folder type/ beside it, and its solver.py: judge them too. The rules
must say exactly what the statement says, the problem must be a real optimisation problem, and it must differ from the other
types in what is decided or what is allowed, not only in its data or its name. If the rules themselves are wrong or can be
tricked, give a verdict on the type, with the type code as id and legitimate false: it is closed for good, with all its entries.

## Write
outbox/plan.json, after you have read, checked and judged. What is saved at the time limit counts, so write it when a few
minutes are left:
{{
 "writers": ["problem", "algorithm"], or only one of them: the other side then pauses and its last entries stay in play,
 "opponents": [full IDs of older entries of both sides, in one list, of any type] that the new entries must also face, at most {gov['max_opponents']} per side.
     The other side sees their code. The latest entries of both sides are opponents anyway: naming them here changes nothing,
 "requests": {{"problem": [...], "algorithm": [...]}}, at most {gov['max_requests']} per side: what must be reached this round and why, as a result
     that can be checked,
 "generation_minutes": time for both sides to write, {low_high['generation_minutes']},
 "trials": test runs each side may request in that time (1 to 3 minutes each), {low_high['trials']},
 "problem_roster": most entries the problem side may field, {low_high['problem_roster']},
 "algorithm_roster": most entries the algorithm side may field, {low_high['algorithm_roster']},
 "instances_per_problem": {low_high['instances_per_problem']},
 "look_back": older entries per type and side, drawn at random, also for the yardstick, {low_high['look_back']},
 "third_evaluation": true to also play new problems against new algorithms,
 "standards": {{"<type>": {{"reference_time": x, "reason": "..."}}}}, for RT.CVRP and the types the problem side defined: the reference gets x times
     the algorithms' time, {cfg['reference_time'][1]} to {cfg['reference_time'][2]} (now in types.csv, {cfg['reference_time'][0]} at first). Raise it where the algorithms reach the
     reference too easily to show further progress, lower it where none comes near and the gaps no longer tell better from
     worse. Gaps before and after a change are not comparable. A longer reference takes match time, and a problem whose
     reference does not finish is not scored,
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
{last}
{knowledge((notes, changed), cfg['kb_max_bytes'], memory=META_MEMORY)}
"""


def unfinished(missing, minutes):
    return f"""# You stopped before the work was done

Still missing: {'; '.join(missing)}.
Do that now, then bring outbox/plan.json up to date: it is as you left it, and everything in it still counts. You have
about {minutes:.0f} minutes.
"""


REPLY = """{}
Fulfil each request, or show with evidence why it is wrong or impossible. How you do it is your decision. Answer in outbox/replies.json:
[{{"request": 1, "done": true or false, "note": "what you did, or the evidence against it, in 1-2 sentences"}}]"""
OWN_TYPES = f"""## Your own problem types
The types in inbox/types.csv are not a boundary: you may define any combinatorial optimisation problem that can be stated
on paper. What has to hold: the whole instance is known at the start, the solution is a JSON value, every instance has a feasible
solution, and somebody can do better than the obvious method. You must show that: you bring your own solver.

A folder that defines a type holds, besides README.md and generator.py:
  card.yaml     as above, with a new class code XX.YYYY (two letters for the family, 2 to 8 letters or digits for the type, starting with a letter;
                the code is also in the IDs), tier fast or standard, and
                type: {{title: "...", structure: "...", objective: minimize or maximize, seconds: {SECONDS[0]} to {SECONDS[1]},
                       sources: [...]}}
                structure, in at most 160 characters: what is decided (a sequence, groups, a selection, an assignment, times, ...),
                what constrains it and what it costs. The algorithm side uses it to find problems it already understands.
                seconds is the standard time limit of a run. sources: up to 8 problems on the shelf that it draws on,
                each as <shelf>/<folder>, such as "co-bench/Aircraft landing" or "ale-bench/ahc005"; [] if it draws on none
  statement.md  everything the algorithm side needs, at most 120 lines: instance format with all fields and limits, solution
                format, constraints with the tolerance for real numbers, objective, a tiny example with its cost
  rules.py      check_instance(instance): raises ValueError if an instance breaks a limit of the statement;
                evaluate(instance, solution) -> number from 0 up: raises ValueError, with the reason, if the solution breaks a
                constraint. It must check everything, give the same value every time, take under 0.5 s, and not change the instance
  simple.py     solve(instance, budget_s, seed, report): the obvious method, written honestly. It becomes the first
                algorithm of the type and stays its yardstick
  solver.py     solve(instance, budget_s, seed, report): the best you can do. It gives the reference, with reference_time
                times the algorithms' time, and the other side never sees it. It must beat simple.py by at least 1 %, with
                twice the time, or the type is refused
solve() returns a solution and calls report(solution) for every better one it finds on the way: at the time limit the process is
killed and the best reported one counts.
Once a type is in, it does not change. More problems of it need only card.yaml (without type), README.md and generator.py; add a solver.py
when you have a better one, otherwise the last one is used. When the algorithms beat your solver, their gaps fall below 0.
"""
SOLVE = """## What you write
For every type except PK.OBPP: algorithm.py with solve(instance: dict, budget_s: float, seed: int, report). It returns a
solution in the format of the statement, and calls report(solution) whenever it has found a better one: at the time limit
the process is killed and the best reported solution counts. Report improvements only: of several reports in quick
succession just the last one is looked at. PK.OBPP has its own interface, see its statement.
"""


def shelf_text(shelf):
    if not shelf:
        return ""
    return "\n".join(f"- {p.as_posix()}/: {about}" for p, about in shelf) + """
  These are public benchmarks, there to be read and searched, not to be confined by: pose one of their problems in your
  own words, combine several, carry a constraint or a source of difficulty from one to another, or use them to see what
  has been posed already. Write the statement, the rules and the code yourself; never copy their text or data files.
  Each problem a new type names in type.sources you must have opened and read in this round, not only seen in a list of
  folders: code checks this against your reads and refuses the type otherwise.
"""


def waiting_list(waiting):
    return "\n".join(f"- {c} {title}: {structure}. {'' if answered else 'NEW TO YOU. '}Problems: {', '.join(entries)}"
                     for c, title, structure, answered, entries in waiting) or "- none"


def generator(side, t, plan, cfg, notes, minutes, waiting, shelf=(), resumed=False, heir=False):
    """The whole task when a conversation starts; while it goes on, only what is new in this round.
    heir: a conversation handed over to this one."""
    problem, new_types = side == "problem", cfg["new_types"]
    tier = ", tier (fast | standard | extended = 0.1x, 1x, 10x the standard time limit; extended not in a type of your own)" if problem else ""
    asked = "\n".join(f"{n}. {as_league(r)}" for n, r in enumerate(plan["requests"][side], 1))
    fielded = f"""These problems were fielded last. You decide which of them to answer and how; you may also improve on any other type in
inbox/types.csv.
{waiting_list(waiting)}"""
    if resumed:
        return f"""# Round {t}: write your entries
{'' if problem else chr(10) + fielded + chr(10)}
## What the league asks of you
{asked + chr(10) + "Answer in outbox/replies.json, as before." if asked else 'Nothing in particular this round.'}

You have {minutes:.0f} minutes, {plan['trials']} trials and {cfg['bench']['per_round']} benches, and you may field 1 to {plan[f'{side}_roster']} entries.
inbox/ is updated for this round and outbox/ is empty; files, formats and limits are as before.

{kb_line(*notes, cfg['kb_max_bytes'])}
"""
    if problem:
        start = f"You decide what to pose{'' if new_types else ', within the types in inbox/types.csv'}."
    else:
        start = f"""{fielded}

Before you design, look for the problem's structure in kb/, your archive and your whole library, in every type: a routing
algorithm may hold the idea a scheduling problem needs. If the last versions of an entry gained little, the design itself is
the limit: try one that differs in kind, not in parameters.
Your entries also meet older problems drawn at random, next to the first algorithm of the type, and the problem side may
bring back any old problem, easy ones too: one that only answers the last problems gains nothing there."""
    meets = "new problems meet the latest algorithms" if problem else "new algorithms meet the latest problems"
    return f"""# Round {t}: write your entries
{HEIR if heir else ''}
{start}

## What the league asks of you
{REPLY.format(asked) if asked else 'Nothing in particular this round.'}
If there is something the league should know, such as rules that contradict their statement or that you need more trials,
write it to outbox/to_league.md.

You have {minutes:.0f} minutes, and time you do not use is lost: once your entries are saved, test and improve them. The trial
tool tells you how much time is left; never assume that it is running out. At the limit you are stopped from outside and
what is saved counts, so save each entry and an updated outbox/roster.json as soon as it is ready.

## Read
- inbox/brief.md: message from the league; inbox/scores.csv: the latest scores of the types in play, one line per pair
- inbox/types.csv and inbox/types/: see below
- inbox/opponent/: what the other side fielded last, and older entries the league called back, with code
- inbox/feedback.yaml, if there is one: what could not be accepted from you last round, and entries of both sides that the
  league declared illegitimate, each with the reason
- library/index.md: your library, by type. In large types the index shows the strongest and the newest entries; search
  all.md beside it for the others
- archive/<type>.md: what you recorded after each match in that type, oldest first; kb/: your own space
{shelf_text(shelf)}
{types_text('library') if problem else types_text()}
{REFERENCES}
{evaluations('the league')}

## Test
You may ask for {plan['trials']} trials with the trial tool, of 1 to {cfg['trial']['max_entries']} entries on {cfg['trial']['instances']} fresh instances each.
Do not field a draft that did worse than what you already have. Problems of tier extended are tried with the standard time limit.
Trials are not scores: the match uses new instances, so a change that only suits the trial is worthless.
With the bench tool you may run {cfg['bench']['per_round']} scripts of your own from kb/ or outbox/ on the cluster: to test a tool before entries
rely on it, to time a piece of code, or to see what a generator makes.

## Write
Field 1 to {plan[f'{side}_roster']} entries, of any types; {meets} of the same type. A few good ones are better than many. Each entry is one of
  select  an existing entry of your library, unchanged
  refine  a new version of an existing entry
  create  something new
For refine and create, make a folder outbox/<name>/ with
  card.yaml   name (3-40 characters: a-z 0-9 -), class (the type code), summary (one line, at most 60 characters){tier}
  README.md   at most 80 lines, with the sections {sections(side)}
  {CODE_FILE[side]}
outbox/roster.json lists them:
  [{{"mode": "select", "id": "<full id>"}}, {{"mode": "refine", "parent": "<full id>", "dir": "<name>"}},
   {{"mode": "create", "dir": "<name>"}}]

{(OWN_TYPES if new_types else '') if problem else SOLVE}
Code may import only {', '.join(sorted(ALLOWED_IMPORTS - {'__future__'}))}, and your own modules in kb/ (below). Python 3.12, one core, 4 GB memory, no files,
no network. Importing the file must take under 30 s and does not count as run time, so let numba compile there by calling
the functions once on tiny input.{LKH if problem else ''}

## Keep your library
It is yours: nobody else tidies it, and you will search it in every round to come. Whenever you field something better, or
see two entries that do the same, retire the weaker one. It stays on file and may still be drawn as an old opponent.
outbox/library.json lists the changes:
  [{{"id": "<full id>", "retire": "why, and which entry does it better"}}, {{"id": "<full id>", "summary": "a better line"}}]
outbox/<full id>.md replaces the README of an entry: the full new text. The league compares it with the code and judges
the entry again. This is also the way back for an entry that was illegitimate only because of its README.

{knowledge(notes, cfg['kb_max_bytes'], True, "Nobody else reads it or tidies it; the league sees only the names and sizes of its files.")}
"""


LKH = """ In RT.TSP a problem is only scored if LKH finishes, within 240 s in a match and 120 s
in a trial, which 2000 badly clustered points can exceed."""


def reflect(t, minutes, handover=None):
    """handover: (context, window) when this is the conversation's last round."""
    return f"""# After the match of round {t}

The match of this round is over. inbox/results.csv has the results in the types you played, one line per pair of entries;
inbox/opponent/ has the other side's entries of this round, with code; yours are in library/ under the IDs in
results.csv. You have about {minutes:.0f} minutes to record what the round taught you:
- outbox/archive/<type>.md, e.g. outbox/archive/RT.TSP.md, for each type you have something to record about: what you tried,
  how it did and why, what to try next. It is added to archive/<type>.md, which keeps every round's record of that type and
  cannot be changed later. Code adds the round and the scores of your entries.
- kb/: what holds beyond one type, such as methods, principles and tools. Change it as you see fit.
{handing_over(*handover, "these records", "the other side") if handover else ""}"""


def repair(failed, minutes):
    return f"""# Repair

These entries failed the automatic checks:

{json.dumps(failed, indent=1)}

Fix the files under outbox/ in place. You have about {minutes:.0f} minutes. Do not change roster.json.
"""
