# Framework v5 (condensed)

> 2026-12-22. Confirmed, and the code follows it; the 10-round test is still to be judged. Basis: the 100-round framework test `runs/main`, the E2 demo, and the 10-round test `runs/real10v5`. This version replaces the v5 of 2026-12-21; the old text and its implementation record are in git commit `51604e8`.

## 1. Why condense

The first v5 fixed "only new problem types, never a return to old ones", but the 10-round test exposed new faults. They share one root: **the same thing had several definitions that did not agree, so patch followed patch.**

| Question | What v5 did | Result of the 10-round test |
|---|---|---|
| Is a problem hard | interval check, headroom check, headroom on the dashboard, first answer | of the 8 problems that passed at 5 % headroom, 4 had a first answer within 1 %; of the 5 problems with the highest first-answer regret, 2 failed at 5 % |
| Is an algorithm strong | 5 instances drawn at random each round, plus 2 held out | the same algorithm on the same problem: 0.011 in round 6, 0.030 in round 8, mostly because of the instances drawn |
| Who plays whom | named by the Meta, newest, strongest, sampled, then trimmed when too many | the most rules of all, yet the result was almost every pair: 125 of 127 cells filled |
| When should a type stop | three states, a plateau signal, slots, reminders to return | TSP stopped after 2 iterations; CVRP stopped before its long reference had finished |
| What is a problem type | built-in and self-defined, with OBPP as a third case | OBPP measured headroom against a lower bound, so the check had no effect |
| The Meta reviews code | it read only the main file of an entry | the body of the algorithm was in `modules/`, and the Meta believed it could not see it |

## 2. Goals (unchanged)

1. Train experts that improve round by round from feedback, not ones that answer correctly at once.
2. The knowledge base and skills are the core of expert knowledge; they are reorganized every round, not only appended to.
3. Problems are close to real applications and grow harder step by step.
4. The reference is computed over a long time and is strong enough; algorithms approach it in a short time.
5. The Meta decides strategy and curriculum, stable over the long run and backed by evidence.

## 3. The core: one table with many pages

The league maintains a single table, **one page per problem type**, plus an overview page. Every other number is read from it and never defined separately.

**Page of a type**: rows are problems, columns are algorithms, both in order of admission.

| Problem | Admitted in round | Algorithm 1 | Algorithm 2 | Algorithm 3 | Row minimum | Score of the problem side | Latest improvement |
|---|---|---|---|---|---|---|---|
| Problem A | 1 | 0.202 | 0.012 | 0.003 | 0.003 | 0.012 | 0.009 |
| Problem B | 2 | 0.310 | 0.045 | 0.021 | 0.021 | 0.021 | 0.024 |
| **Score of the algorithm side** | | 0.256 | 0.029 | 0.012 | | | |

(Numbers for illustration. Algorithms 1, 2 and 3 were written in rounds 0, 2 and 3.)

- **Cell**: the score of the algorithm on the 10 fixed instances of the problem, converted from regret by the metric of the problem (section 4). 0 is best, 1 is worst. A failed run counts as 1.
- **Score of the algorithm side**: the mean of a column, lower is better.
- **Score of the problem side**: the lowest score among the first algorithms written after the problem was admitted, higher is better, under the metric of the round in which it was answered; a later tightening earns the problem side nothing. A problem that is too easy ends up near 0 by itself, so no separate threshold is needed. A problem not yet answered stays blank. An algorithm written in the same round has not seen the problem and does not count as an answer. The initial problems were not written by the problem side and do not count.
- **Row minimum**: how well the problem is solved so far.
- **Latest improvement**: by how much the newest algorithm lowered the row minimum of the problem.

**Overview page**: one row per type with only seven numbers: number of problems, iterations, current gap (mean of the row minima), current regret (the same quantity without the metric, to see long-term progress), improvement of the last iteration, score of the problem side on the latest problem, rounds since the type was last chosen.

- **Iterations**: the number of rounds in which a new algorithm was written, without the simple algorithm that comes with the type. Reusing an old algorithm does not count.
- **Improvement of the last iteration**: the mean of the "latest improvement" column of the page.

**Filling the blanks**: the match of a round fills the blanks on the pages of the chosen types.
- Every cell is computed once and not run again.
- When a match job breaks down the blank stays and is filled the next time the type is chosen; there is no sampling, trimming or separate rescue.
- When a best known solution is renewed, regret is recomputed from the stored objective values, without new runs.

**One set of data, two formats**: only the raw objective value of each run is stored. Code generates from it `table.xlsx` (for people, one sheet per type) and `table/<type>.csv` (for the three agents). The content is the same, headers are in English, and neither is edited by hand.

In the paper, each page is the empirical game matrix of the type, and the ASRO comparison can use the same table directly.

## 4. Metrics: adapted to each problem, decided by the Meta

A fixed regret has one flaw: once every algorithm is within 1 %, scores hardly change and the competition stops. So each problem has its own metric, set by the Meta, with only three quantities:

| Quantity | Values | Effect |
|---|---|---|
| `time` | 1, 0.5, 0.1 | at which point of the time limit the score is taken; earlier demands more speed |
| `scale` | 0.001 to 1 | the regret that scores 1; smaller demands more precision |
| `over` | `mean`, `worst` | the mean of the 10 instances, or only the worst 3; the latter demands stability |

Score of a run = min(1, regret at that time ÷ `scale`).

- **When it is set**: the first time the type of an admitted problem is chosen, the Meta must set it, i.e. before the first answer is written. Until then the score is the regret.
- **How progress continues**: when the strongest algorithm scores close to 0, the scale no longer tells algorithms apart and should be tightened so that differences become visible again. The prompts give only the principle (there must always be a next step that is hard but within reach) and the facts the Meta cannot infer; how to set it and when to change it is its own decision.
- **How it stays fair**:
  - all algorithms on a problem share one metric, and a change recomputes the whole row;
  - a change takes effect only at the start of a round, and both sides see it before they write;
  - every change is recorded with its reason and the data behind it.
- **No new runs**: a metric only changes how stored raw results are read.
- **Time still has a cap**: at most 30 % of the problems of a type may have `time` below 1. The problem side no longer shortens time limits itself; it can write to the league to suggest it.

Regret itself is always kept, and long-term progress in the paper is measured by it: metrics change, so scores from different periods cannot be compared directly.

## 5. A round in four steps

1. **Plan**: the Meta reads the overview and the pages, chooses 2 types, sets metrics, makes requests and judges validity.
2. **Write**: both sides work in parallel, each writing one entry for each chosen type. Both see the whole page of the type and all entries and code of the other side in it.
3. **Match**: new entries that pass the code checks are admitted and the blanks on these pages are filled; long references of new problems start in the background.
4. **Reflect**: each side reflects and reorganizes its kb and skills.

**The plan of the Meta has only four items**:

| Field | Content |
|---|---|
| `types` | 2 types with reasons; one of them may be a "new type" |
| `metrics` | metrics of new problems and changes to old ones, each with a reason |
| `requests` | requests to both sides, at most 3 each, stated so that they can be checked |
| `verdicts` | judgement of the validity of new entries |

**The only hard rule**: a new type may be opened only after every existing type has at least 3 iterations. Types closed because their rules were wrong do not count.

- A new type takes one of the two places. In that round the problem side writes two entries and the algorithm side only the one for the other type.
- There are no plateau, slot or return states. The Meta reads the table and decides whether to continue, pause or return. The principles are in its prompt: depth first; a type whose first answers already solve the problem needs harder ones; a type not chosen for long must be revisited.

## 6. Types, problems and references

- **A type has one format**: `statement.md`, `rules.py`, `solver.py`, `simple.py`.
  - TSP and CVRP are converted to it and start the league; their `solver.py` comes with the framework, may call LKH and PyVRP, and supports different random seeds.
  - OBPP is removed: online decisions have no strong reference available and would need a separate treatment.
- **An entry is a whole folder**, including the modules it imports. The Meta must read the whole folder when judging, and the task text lists every file in it. Where it has already judged the parent of an entry, one diff with every change of the code and its modules against the parent stands for the code.
- **Instances are generated once at admission and then fixed**: 10 for scoring, 5 for trials.
  - Neither side sees the seeds or the scoring instances; feedback gives only instance numbers.
  - Held-out instances do not enter the league; they are generated separately for the final evaluation.
- **The long reference runs in one go**: 15 instances × 4 seeds = 60 tasks of 20 minutes, in one 64-core job, about 20 core hours. It is no longer extended in stages.
- **Best known solution**: the best among the long reference and the solutions of all valid algorithms. Until the reference is finished, the best solution so far is used and marked "provisional" in the table.
- **Regret** = gap to the best known solution, clipped to [0, 1].
- **Time limit**: one per type (20 seconds for TSP and CVRP). Demands on speed are expressed by `time` in the metric.
- **Trials of a problem show the true gap**: besides the strongest algorithms, the problem's own solver runs 4 minutes with 3 seeds on 4 fresh instances. On the 20 problems of `real10v6` with a finished reference, the regret such a trial shows for the strongest algorithm is off by 0.003 on average, and it tells "below 0.01" from "above" on 19 of 20; with one solver run of 24 seconds it was off by 0.011 and right on 13 of 20.
- **Compile time is visible**: `compile_s` in trials and results is the time numba compiled inside a run; it must be 0, so that a faster version is not mistaken for a better method.
- **Can it be done in a short time**: the table has a column `solver_short`, the regret of the problem side's own solver at the time limit of the algorithms, read directly from the course of the long reference, without a separate run. If it is large, the difference comes from time and not from the method.

## 7. Knowledge base: keep the state, not a log (unchanged)

**Principle**: the kb holds only the best current understanding; new experience rewrites what is there instead of being appended. The history of events belongs to `history.git`. Knowledge then grows with the number of concepts, not with the number of rounds.

**Structure** (the skeleton is set by the league, the content by the agent):

| Place | Content |
|---|---|
| `README.md` | main index (≤ 150 lines) |
| `lib/` | reusable components, one canonical implementation each, with a description of the interface and a small test |
| `types/<type>/card.md` | card of a type (≤ 40 lines): structure, components that work, strongest entry, known weaknesses, **what was tried and did not work**. Replaces the archive |
| `scratch/` | temporary scripts; code deletes those untouched for long |
| `skills/` | what is known of methods and ways of working: when to use which and why, with the evidence, pointing to `lib/`. The core for the problem side is a catalogue of weaknesses: which kind of method fails on which structure. Soft budget 20, hard limit 30 |

**Rules**:
1. **Path of promotion**: `scratch/` → `types/` → when a second type uses it, distilled into `lib/` and the original copy deleted.
2. **Only one canonical version**: replace in the original file, no v2 or v3; use parameters for variants. Git keeps old versions; admitted entries carry a copy of the modules of their time and are not affected.
3. **Budgets create pressure to reorganize**: about 2 MB for the kb and about 40 modules in `lib/`; beyond that, merge before adding.
4. **Use decides what stays**: the rounds in which each file was read, imported or called are recorded; files unused for about 15 rounds are listed in the report, and the agent decides whether to merge or delete them. Skills state their evidence.
5. **Component tests**: when reorganizing, the tests of `lib/` are run with bench and failures are listed in the report.
6. **Retrieval**: read the README first, then follow skills and type cards to specific files, without going through everything.
7. **Results rewrite knowledge**: in the reflection each side holds the results of the round against the knowledge its entries rest on, and revises its skills and type cards with evidence for what worked and what did not. This closes the loop "knowledge → use → result → rewritten knowledge".
8. **Record what was tried and did not work**: in the type card, so that the next iteration does not repeat it.

**Reflection and reorganization** (after the match of every round, in one call, about 10 minutes):
- reflect first, then reorganize the kb and skills by the rules above;
- code provides a health report: lines added and removed, stray files, suspected duplicates, long unused files, gaps in the index, failed tests, what code deleted from `scratch/` this round. It states only facts;
- the Meta reads a summary and reminds a side that only adds and never reorganizes;
- at a handover only `handover.md` is written (what is in progress and what comes next).

## 8. Snapshots and comparison of stages (unchanged)

- **Snapshots are complete**: every round commits the whole `world/` to `history.git`, including kb, skills, library and the framework code of the time, and the tag `round-NNNNN` is set after the reflection. Exports take the files exactly as tagged, so the agent of round t gets the knowledge of round t.
- **Evaluations are isolated**: each evaluation task uses its own copy of the snapshot; tasks do not affect each other or the snapshot.
- **Fair comparison**:
  - all snapshots use the same frozen test set and the same frozen best known solutions (computed at evaluation from the long reference and the solutions of all snapshots and baselines);
  - the same model, time, number of attempts and feedback instances;
  - the same text of the evaluation task.
- **Definition of memory**: a snapshot holds only memory in the form of files (library, kb, skills), not the conversation context; every evaluation starts a new conversation.
- **The framework code does not change during a run**; if it ever does, `system/setup` in git shows it and the paper states it.
- **Data that come for free**: the difference of the kb between two rounds is the knowledge rewritten in that round. The size of the kb should level off, and the share of `lib/` that is reused should rise.
- **Evidence of expertise** (measured once E2 uses several attempts with feedback):
  - optimization expert: on unseen types, later snapshots need fewer iterations to reach the same regret, and their final regret is lower;
  - problem expert: as the algorithm side grows stronger, the problems still leave headroom and the score of the problem side does not fall.

## 9. Baselines and ablations in the paper

| Comparison | Question answered |
|---|---|
| A mixed strategy computed from the table as in ASRO, deciding which opponents each side targets | is an LLM Meta better |
| Types chosen in turn, without the Meta | is the curriculum of the Meta useful |
| Each side sees only the latest entry of the other | is facing a population useful |
| Reflection records but does not reorganize | is continued reorganization useful |

All runs record tokens, cost and wall-clock time, and are compared at equal budget.

## 10. What is removed

| Removed | Replaced by |
|---|---|
| interval check, headroom check, `counts`, preview of the checks in trials | score of the problem side |
| held-out group in matches, instances drawn every round | 10 fixed scoring instances |
| opponents named by the Meta; newest, strongest and sampled opponents; trimming | filling the blanks |
| plateau states, slots, return interval, plateau signal and noise threshold of types | the rule of 3 iterations and the overview page |
| the 27-column status table, deviation measures and reminders of the dashboard | the seven numbers of the overview; deviation measures are computed offline for the paper |
| extension stage and staged counts of the long reference | one run |
| special treatment of built-in types, OBPP, lower bounds | one format for all types |
| `uses` in `card.yaml` and its check | what code records anyway: imported modules, files read, skills called |
| retirement, corrections of old summaries and READMEs (`library.json`) | nothing: every entry fills the table, which shows the strongest |
| `attic/` | `history.git` |
| `inbox/feedback/`, the runs of the last rounds shown again before writing | the results each side gets in its reflection |
| trials given back when refused or lost | one cap on requests |
| `kb/methods/` | skills |
| `roster.json` with its three modes, `replies.json`, `to_league.md` | one `report.json`; the parent stands in `card.yaml` |
| two ways to send a plan back | one, with everything that is wrong or missing |

Kept: trials and bench, judgement of validity, `history.git`, resumable background jobs.

The last eight lines were removed after the 10 rounds of `real10v6`: nothing in them had an effect on the contest, or the same information reached the agents twice. The folders of drafts an agent only wants to try stay out of the contest because `report.json` names the entries that count.

The settings that act as rules drop from 22 to about 10, and the code in `seos/` from 6703 lines to about 5470.

## 11. Implementation

1. One format for types: convert TSP and CVRP, remove OBPP and the branches for built-in types.
2. The table: add `seos/table.py` in place of `dashboard.py`; matches fill the blanks.
3. References: one run each; remove the two checks.
4. The plan: `governance.py` checks only the four items and the one hard rule.
5. Prompts and task texts: rewritten for the new flow.
6. The evaluation code (E1, E2) also moves to regret and the one format.
7. The running system is entirely in English: prompts, tasks, tables, code and comments. Code refuses or drops entries, plans and messages in other scripts, and tests check this.
8. Rewrite the tests; once all pass, start a new run directory with round 0 and 10 full rounds from zero (about $30).

The old runs (`runs/main`, `runs/real10v5`) keep their data but cannot be continued with the new code; to redraw old figures, use the code of the matching commit.

**Acceptance criteria of the 10-round test**:
- the pages of chosen types have no blanks left by a rule; blanks left by a breakdown are filled the next time the type is chosen;
- a new type appears only after every type has 3 iterations;
- the median first-answer regret of new problems is ≥ 0.02, and no more than a third are below 0.01;
- every problem of a chosen type has a metric, and problems whose strongest algorithm scores close to 0 were tightened;
- for most problems the long reference finishes before the match of the first answer;
- the Meta read all code of an entry for each of its verdicts;
- the kb follows the skeleton, and skills were revised, merged or deleted;
- no round takes more than 60 minutes.

**Risks**:
- The simplification makes the goal of the problem side clearer but does not guarantee harder problems; the test must show it.
- Without the interval check, a problem whose long reference cannot be approached in a short time may also score high. The Meta guards against this: the column `solver_short` shows it, and the Meta can loosen the metric or ask the problem side to change the problem.
- A metric that is too tight turns scores into noise, or makes easy problems look hard. `scale` cannot go below 0.001, and the Meta must also look at the raw regret.
- Repeated comparison on the same 10 instances may overfit slightly; the final evaluation checks with new instances.
- After many iterations of a type its matches get longer. Estimate for 20 iterations: a page of the slowest type, CVRP (1000 customers, about 32 seconds a run), takes about 400 runs, about 4 minutes on 64 cores.

## 12. Confirmed changes

These overturn earlier decisions and were confirmed on 2026-12-22:

1. Opponents are no longer named by the Meta; everyone plays everyone.
2. Plateau states, the 4 open slots and the 10-round return interval give way to the single rule of 3 iterations.
3. The headroom check (0.05) and the interval check (10 %) are gone.
4. The instance pool changes from 30/10/10 to 10/5; held-out instances are used only in the final evaluation.
5. The long reference changes from "10 minutes × 2 seeds, then extended" to "20 minutes × 4 seeds".
6. OBPP is no longer an initial type.
7. The metric of each problem is set adaptively by the Meta (section 4); the problem side no longer sets a time tier per problem.

The other decisions stand: regret; both sides write every round; no more than 30 % of problems scored early; the kb skeleton; a soft budget of 20 and a hard limit of 30 skills; public benchmark instances for evaluation only; entries declare the knowledge they used; about 60 minutes per round.
