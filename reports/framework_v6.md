# Framework v6

> 2026-12-23. Replaces v5, which is in the git history. How the code does it in detail: `system/README.md`.

![The framework](framework_v6.png)

## The idea

Two agents compete on combinatorial optimisation problems: one poses problems, the other designs algorithms. A third, the
Meta-Agent, is the strategy of the game. The aim is not the entries but two experts, each with a knowledge base and a library that can be
taken out of the run and used on their own.

As in ASRO, each new strategy answers chosen strategies of the other side, step by step, and the results fill a matrix. Three things differ:

- there are many matrices, one page per type of problem, and what a side learns on one page it carries to the next;
- the mixture of opponents is set by the Meta-Agent from the raw results, not by an equilibrium solver;
- nobody knows the true optima. Each problem comes with the strong solver of the side that posed it, which runs for minutes; gaps are measured from it.

## The loop

1. **Table.** One page per type: rows are problems, columns are algorithms, a cell is a mean objective over ten fixed instances. Raw
   results never change. N/A where an algorithm does not handle the structure of a problem. A last column has the problem side's solver.
2. **Meta-Agent.** It reads the raw results and decides for each side the page, the metric and the number of evaluations (5 to 10).
   The metric names up to five entries of the other side and says how much each counts, at which share of the time, and over all
   instances or the worst. The two sides may work on different pages, and it may ask for a new type, which opens a new page. It also judges
   whether new entries are legitimate. It keeps no memory of its own: the table is its memory.
3. **Iteration.** Both sides work at the same time and in the same way: write, evaluate on the cluster, choose any version evaluated so far
   as the parent of the next. The choice is the agent's, and the parent need not be the best. The algorithm side lowers the weighted gap, the
   problem side raises it. A version may be a small edit or a full rewrite.
4. **Back to the table.** The best version of each side (of a new type the last sound one, since its rules may have been mended), if it gains something and passes the checks, becomes one new column or one new row, and the
   match fills its cells.
5. **Experience.** After the match each side distils what worked, what did not and why into its own knowledge base. This is its own affair
   and no part of the large loop.

## What each part owns

| Part | Decides | Does not |
|---|---|---|
| Meta-Agent | page, metric, number of evaluations, legitimacy | write entries, or tell a side how to win |
| Problem Generator | the problem, its instances and its solver | see the algorithm side's knowledge base |
| Algorithm Generator | the algorithm | see `solver.py` or the seeds of instances |
| Code | runs, gaps, what is entered | choose what is tried, or from which version |

## Knowledge of a side

| Place | Content |
|---|---|
| `kb/guide.md` | what holds across types, written for a type never seen: which method to try first on which structure, or which method fails on which |
| `kb/README.md` | the index |
| `kb/lib/` | reusable components, one version of each |
| `kb/types/<type>/card.md` | what is known of a type, with what was tried and did not work |
| `kb/skills/` | methods and ways of working: when to use what and why, with the evidence |
| `kb/scratch/` | scripts for the moment |
| `library/` | its entries, with code |

An export is these two folders at any round. Nothing else is needed to use the expert outside the league.

## Open points, to be seen in a real run

- whether 5 to 10 evaluations fit into 80 minutes, and how often they end in an entry;
- whether the Meta-Agent keeps both sides progressing on the pages it chooses;
- whether problems grow harder through their structure rather than through short time limits;
- whether later versions of the two experts are better than earlier ones on problems neither has seen.
