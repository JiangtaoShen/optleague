# Evaluation plan v4

> 2026-12-14. Replaces v3. Changed on 2026-12-19: the problem set of E2 is written after the run (4.1, 4.3, section 10); the new E7 and E8 and the mapping to claims are in `paper/claims_and_experiments.md`; the shelf is closed during runs, and CO-Bench and ALE-Bench are kept for evaluation only (section 2, 5.1, ablations of tier B). Written to the standard of ICML: every claim has an experiment, baselines and budgets are fair, there are several independent runs with confidence intervals, contamination and licences are accounted for, and everything can be reproduced.
> Each item is marked **decided** (confirmed) or **proposed** (awaiting confirmation). [to verify] marks a reference written from memory, to be checked against the original before it goes into the paper.
> Written before framework v5 (`reports/framework_v5.md`), which starts from TSP and CVRP without online bin packing and measures by regret; the plan is still to be brought in line with it.

---

## 1. Claims and evidence

What ICML reviewers weigh most is whether the evidence matches the claims. So the claims of the paper come first, each tied to an experiment below; a claim no experiment can support is not made.

| No. | Claim | Evidence | Status |
|---|---|---|---|
| C1 | The problem agent gets better at writing problems during a run: on the same tasks, later snapshots write harder and more discriminating problems that are still valid and novel | E1 | decided |
| C2 | The algorithm agent becomes more of an expert during a run: it gets stronger, does not forget, and learns new problems faster | E2 | decided |
| C3 | On public benchmarks the final optimization expert is better than or on par with existing LLM-based algorithm design methods at the same budget | E3 | proposed |
| C4 | Progress comes from the design of the system: competition, governance by the Meta-Agent, accumulated experience and open problem writing each contribute | E5 ablations | proposed |
| C5 | The system runs unattended for days without crashing, at a controlled cost | E6 | proposed |
| C6 | Open problem writing can be trusted: generated types are valid, and cheating entries are detected | E4 | proposed |

**Claims we do not make:**
- Not "LLM self-play stagnates, cycles or narrows when it runs for long": the literature has no sufficient evidence for this. The motivation is written as an open question that our experiments answer.
- Not "the first to pit algorithms against problems": ASRO (ICML 2026) and EALG came before.
- "The first to let agents define entirely new problem types" requires a full check of recent literature before it is written.

---

## 2. Main runs

| Item | Content | Status |
|---|---|---|
| Length | 7 days | adopted |
| Number | 3 independent runs (at least 2). ICML reviewers usually ask for several runs; with only 1 there is no confidence interval | proposed |
| Backbone model | Claude Sonnet 5.5, the same for all three agents | proposed |
| Problem types | three initial ones: online bin packing, TSP, CVRP; the problem side can add types; CO-Bench and ALE-Bench are kept for evaluation and not given during a run (changed 12-19) | decided |
| Snapshots | hours 0, 3, 6, 12, 24, then every 12 hours | done |
| Snapshots evaluated | hours 0, 12, 24, 48, 96, 168 (log-spaced, 6 in all) | proposed |
| How time is counted | only finished work; downtime and waiting do not count | done |
| Horizontal axis | running time, cumulative cost, cumulative CPU core hours, one plot each | proposed |

**Preregistration (proposed):** before the start, write the claims, the rules that generate the evaluation sets, the metrics, the statistical tests and the primary endpoint (the day-7 snapshot) into a registration file, commit it to git, and do not change it afterwards. This is the most effective answer to the suspicion of picking results.

---

## 3. E1 The problem agent gets better at writing problems (C1)

**Principle (decided):** the problems of a run need not each be harder than the last; the problem side may bring back early simple problems to check whether the algorithm side has forgotten. So we do not look at the stream of problems in the run, but let the problem agent of different times do the same tasks and measure its ability.

### 3.1 Tasks (proposed)

Every snapshot does the same 20 tasks with the same time and cost, and may use its own problem library and knowledge base (the shelf has been closed during runs since 12-19 and is not given here either).

| Kind | Number | Content |
|---|---|---|
| Open | 10 | "Write a hard problem"; 5 name a structure (such as scheduling with time windows, or allocating several resources), 5 do not |
| Targeted | 10 | "Given this algorithm, find its weakness". The algorithms are a fixed set: the simple methods of the three initial types, algorithms written by the algorithm side at hour 0, and well-known classical heuristics |

### 3.2 Measurement

- **Validity:** a problem first passes the contract check; then a fixed judge decides whether the rules agree with the statement. The judge is a Meta-Agent setting that does not change with the run and uses a fixed prompt.
- **Panel of solvers (fixed before the start and not changed):**
  1. several LLMs, each writing a solver for the problem: the same prompt, 3 tries per problem, the best counts. Which models is still open, see section 15.
  2. the hour-0 snapshot of the algorithm side, i.e. the same agent without accumulated experience.
  3. the simple method `simple.py` that comes with the problem.
- **Instances:** 5 per problem, generated from fixed seeds.

### 3.3 Metrics

| Metric | Definition | Expected |
|---|---|---|
| Difficulty | mean gap of the panel to the best known solution | rises with the snapshot |
| Validity rate | share of problems that pass the contract check and the judge | does not fall |
| Discrimination | whether strong and weak solvers are told apart: the spread of results within the panel, and whether the ranking on this problem agrees with the overall ranking of the panel (Kendall τ) | rises with the snapshot |
| Novelty | similarity to the closest problem on the shelf and in the existing library, computed with text embeddings and reviewed by a fixed judge | does not fall |
| Hit rate (targeted tasks) | how much worse the given algorithm does on the written problem than on ordinary problems of the same type | rises with the snapshot |

### 3.4 Guarding against false difficulty

- Report the gap of the problem side's own solution, which should be close to 0; if it cannot solve the problem well itself, the problem does not count.
- Report by instance size, to rule out "it only got bigger".
- Human review: see E4.

### 3.5 Baselines (proposed)

| Baseline | Description |
|---|---|
| The problem side at hour 0 | the same agent without accumulated experience, the start of the curve |
| The LLM alone | the same model with the same time and cost, given only "write a hard problem", without league or library |
| Problems written by people | 20 CO-Bench problems drawn at random from the shelf; difficulty and discrimination measured with the same panel, as the reference level of human benchmark problems |

---

## 4. E2 The algorithm agent becomes more of an expert (C2)

### 4.1 Problem sets (changed 12-19)

No hold-out set is split off before the start. After the main run a new set of problems is written, validated and frozen, and only then used for testing; see section 2 of `paper/claims_and_experiments.md`.

| Set | Source | Status |
|---|---|---|
| Test set | the problem side of the final snapshot does open problem-writing tasks, 40–60 problems; after the contract test, feasibility of the reference, duplicate check against the library (including similar structure) and review by a fixed judge, 30–40 remain; no algorithm is tested before problems and instance seeds are committed in `test_set.csv` | main result |
| Cross set | with two main runs, exchange their test sets | robustness check |
| In-run set | problems admitted during the run: 6 initial ones (2 for each of the three types), and 10 each of easy, medium and hard (admitted in the first, middle and last third of the rounds; the hard ones are those with the highest median gap in the run) | supplement: no forgetting, mastery of problems seen before |

Instances are generated from fixed seeds; the sets are stratified by structure, with a cap per type.

### 4.2 Procedure

The algorithm agent of each snapshot designs an algorithm for every problem within the same time and cost: it may consult its own library and knowledge base, may run trials, and has at most N attempts (N = 5 proposed). The result of every attempt is recorded. The submitted algorithm runs in the sandbox under the same time limit.

### 4.3 Metrics

| Aspect | Metric | Expected |
|---|---|---|
| Stronger | gap to the best known solution on medium and hard problems | falls with the snapshot |
| No forgetting | gap on easy problems; and "backward transfer": how much better a later snapshot does on early problems than the snapshot of that time. Borrowed from the backward transfer metric of continual learning [to verify: Lopez-Paz and Ranzato, NeurIPS 2017] | does not get worse |
| Learns faster | on types the snapshot has not seen: the gap of the first attempt; the attempts and cost needed to reach a given gap; the area under the curve of attempts | starts better, uses less |
| Experience is used | which notes and library entries were read while designing (counted from the transcripts), and results with and without reading them | descriptive |

**Seen and unseen:** a problem from late in the run is new to early snapshots, but later snapshots may have met it. So each problem is marked "this snapshot has / has not seen this type" and the groups are reported separately. Only the unseen group shows that experience transfers to new problems.

**The main metric does not depend on the reference (changed 12-19):** on the test set, the reference of each instance is the best solution of all algorithms tested (snapshots and baselines) together with the problem's own reference solution, which gives the gap to the best solution. Pairwise win rates are also reported, as is the win rate against the first algorithm of the type (the simple method). Gap and ngap against the problem's own reference are a supplement. This answers the objection that "the problem side sets its own reference".

### 4.4 Baselines (proposed)

| Baseline | Description |
|---|---|
| The algorithm side at hour 0 | the same agent without accumulated experience |
| The LLM alone | the same model with the same number of attempts and cost, without library or knowledge base |
| EoH, ReEvo | evolve from scratch for each problem at the same cost |

---

## 5. E3 Public benchmarks: comparison with existing methods (C3)

ICML readers need to see a direct comparison with existing methods on benchmarks they know.

### 5.1 Benchmarks (set on 12-11 to match ASRO; CO-Bench is proposed)

| Problem | Benchmark | Reference |
|---|---|---|
| Online bin packing | Falkenauer U and T, Hard28 (random and small-to-large arrival), Weibull | lower bound or known optimum |
| TSP | TSPLIB in four size groups; 100 uniform random points | known optimum (BKS), one rounding rule |
| CVRP | A, B, E, F, M, P, X of CVRPLib | BKS |
| Across types | the 36 problems of CO-Bench (proposed) | its own scoring |

**Contamination of CO-Bench:** the algorithm side has never read CO-Bench directly, but the problem side has, and may have passed rewritten versions of its problems to the algorithm side. So CO-Bench results are marked problem by problem with whether a similar type appeared in the run, reported separately, and used only as supplementary evidence.

### 5.2 What we submit

Both are reported:
- **The best algorithm of the library:** for each type one algorithm is chosen by its score in the library, without looking at benchmark results.
- **Design on the spot:** the final optimization expert designs an algorithm for the problem, in the way of E2.

### 5.3 Baselines

| Method | Scope | How | Status |
|---|---|---|---|
| LACE (NMI 2026) | TSP, CVRP | official code (MIT, pinned at commit `d772b74`). The main table uses equal total CPU time, with 10 algorithms sharing the time limit; the appendix gives the original setting and also gives us 10 places | decided |
| EoH, ReEvo | three types | official code, same design cost | proposed |
| ASRO | three types | no code available; reproduced from the paper and labelled "our reproduction"; the numbers of the paper are cited as well | proposed |
| Existing results on CO-Bench | 36 problems | cite the methods and numbers of its leaderboard | proposed |
| Classical solvers | three types | LKH, HGS/PyVRP, OR-Tools or CP-SAT, with the same time limit and a single core | proposed |

**Fairness:**
- the same backbone model;
- equal cost in the design phase, reported at two points: the original setting of the other paper, and raised to the same cost as ours;
- the same sandbox, time limit, single core and scoring program;
- the report states that we write complete solvers, while EoH, ReEvo and ASRO evolve one function within a fixed framework.

**Comparison with classical solvers:** we do not expect to win on the standard problems they excel at. The point is that algorithms designed by the agent have an advantage under short time limits and on combinations of constraints the solvers do not support. This matches the motivation of the paper.

---

## 6. E4 Can open problem writing be trusted (C6)

| Check | How | Status |
|---|---|---|
| Human review | draw 30 new types at random from those admitted in the run; two people judge independently whether statement and rules agree, whether every instance has a feasible solution, and whether it is trivial (the simple method is optimal); report agreement (Cohen's κ) | proposed |
| Accuracy of the Meta-Agent's verdicts | with the human review as the standard, compute accuracy, misses and false alarms of the Meta-Agent | proposed |
| Cheating samples | extend to at least 30 planted cheating entries: hard-coded answers, reading test data, rules that omit a constraint, an old problem under a new name, special treatment that only works for one generator; plus the same number of honest entries. The 8 existing ones were all judged correctly (`system/tests/check_judgement.py`) | proposed |
| Diversity of types | number of kinds of structure in the run over time; share that overlaps with the shelf | proposed |

---

## 7. E5 Ablations: where progress comes from (C4)

Each runs for 3 days and is compared with the first 3 days of the main run, with the same measurements as E1 and E2 (on the snapshots of hours 0, 12, 24, 48, 72).

| Tier | Variant | Change | Question answered | Status |
|---|---|---|---|---|
| A | Fixed rules | no Meta-Agent; time, places and opponents follow fixed rules | is governance useful | first (set 12-11) |
| A | No accumulation | library and knowledge base are emptied for every type | is accumulation useful | first (set 12-11) |
| A | Single agent | same budget, one agent both writes and solves problems | why competition is needed | first (set 12-11) |
| A | ASRO-style meta-strategy | opponents decided by the equilibrium of the payoff matrix, no Meta-Agent | is the Meta-Agent better than a numerical meta-strategy: what reviewers are most likely to ask | proposed first |
| B | Opponent's code hidden | only scores, no code (the information available in ASRO) | is reading the opponent useful | proposed |
| B | Closed league | only the three initial types (`new_types: false`) | does open problem writing make experience more general | proposed |
| ~~B~~ | ~~No shelf~~ | the default since 12-19, ablation dropped | — | dropped |
| B | Problems do not evolve | the problem side stays at hour 0 | does the progress of the algorithm side come from a changing opponent | proposed |
| C | Algorithms do not evolve | the algorithm side stays at hour 0 | do problems get stronger because the opponent does | if time allows |

The 4 of tier A are required; tier B is chosen by budget. At least 1 run per ablation; if time allows, 2 runs for tier A.

---

## 8. E6 Long runs and cost (C5)

- Effective length of each main run, number and causes of interruptions, number of automatic recoveries.
- Cost and tokens of each agent; core hours on the cluster.
- Time of each stage per round; failure rate of the agents; share of rounds that do not count.
- Cost of lowering the gap by 1 percentage point (the curve of E2 divided by cumulative cost).

---

## 9. Statistics

| Item | How |
|---|---|
| Number of runs | 3 main runs; plots show every run, not only the mean |
| Confidence intervals | stratified bootstrap (by run, problem, instance), 95 % intervals [to verify: Agarwal et al., NeurIPS 2021] |
| Main test | trend: log gap ~ snapshot time in a mixed-effects model (random effects for problem and instance), reporting slope and interval; the non-parametric Page trend test as a robustness check |
| Pairwise comparison | paired Wilcoxon signed-rank test, Holm correction for multiple comparisons, effect sizes reported |
| Primary endpoint | the day-7 snapshot, preregistered |
| Aggregation | mean gap first, plus the interquartile mean (not affected by extremes) and win rates |

---

## 10. Contamination, licences and ethics

- **Contamination of training data:** TSPLIB, CVRPLib and CO-Bench are very likely in the training data of the LLM. All baselines use the same model, so the comparison is fair; the hour-0 snapshot also controls for this.
- **Contamination during the run:** the test set is written after the run, so no snapshot has seen it; the bias of common origin is controlled by the cross set and by separate reports for types that did and did not appear in the run. For the in-run set, the library of each evaluated snapshot is checked for copies of evaluation problems; the problem side has read CO-Bench, so CO-Bench is only supplementary evidence.
- **Licences:** CO-Bench has no licence; the data of ALE-Bench are under CC BY-ND 4.0, which forbids publishing derivatives. Neither the code nor the MCP ships data of these two benchmarks; `type.sources` names ALE-Bench types and is checked one by one before release.
- **Impact statement (required by ICML):** generated code runs in a sandbox; compute and energy use; open problem writing may produce unreasonable problems, for which there is a review mechanism; uses and limits of the product.
- **Anonymity:** only anonymous code is submitted; the public repository is set to private during review, or a separate anonymous copy is prepared.

---

## 11. Reproducibility

- Code, configuration, prompts and seeds are all public (after acceptance); an anonymous version comes with the submission.
- Full history of every run: one git commit per round, all results, transcripts (without account information).
- Evaluation scripts, fixed problem sets and instance seeds, prompts of the panel of solvers.
- Cost, tokens, core hours, model version and Claude Code version.

---

## 12. Planned figures and tables

| No. | Content |
|---|---|
| Figure 1 | structure of the system and the flow of a round |
| Figure 2 | E1: curves of difficulty, discrimination and validity rate of the problems of each snapshot |
| Figure 3 | E2 in three panels: stronger (medium and hard problems), no forgetting (easy problems), learns faster (curves of attempts) |
| Figure 4 | cross table: algorithm snapshot × stage of the problems |
| Figure 5 | ablation curves |
| Figure 6 | case study: a new type from its proposal to its solution, and one diagnosis and intervention of the Meta-Agent |
| Table 1 | E3: comparison with existing methods on public benchmarks |
| Table 2 | E4: human review and detection rate of cheating samples |
| Table 3 | cost and run statistics |

---

## 13. Schedule

| Dates | Tasks |
|---|---|
| 12-15 to 12-17 | sandbox tests once the cluster is back; a short real trial; evaluation programs of E1 and E2 and the registration file |
| 12-18 to 12-25 | 3 main runs in parallel (7 days); tier A ablations in two parallel batches (3 days each) |
| 12-26 to 01-06 | E1 and E2 on the snapshots; E3 public benchmarks and baselines; E4 human review; tier B ablations |
| 01-07 to 01-13 | statistics and figures; abstract submitted before 01-14 |
| 01-14 to 01-22 | writing and additional experiments |

**Risks:**
- The cluster has been down since 12-12 and is not back yet. If it is not back before 12-18, the main runs become 2 runs of 5 days.
- Parallel runs multiply the cost per hour. The subscription has a weekly limit; for the main runs a pay-as-you-go API is preferable.

---

## 14. Budget (rough, to be updated after the trial)

| Part | Estimate (USD) |
|---|---|
| Main runs: 3 × 7 days at $6–12 an hour | 3,000–6,000 |
| Tier A ablations: 4 × 3 days | 1,700–3,500 |
| Tier B ablations: 3 days each | 430–860 each |
| E1: 6 snapshots × 20 problem-writing tasks + the panel of solvers, at $70–230 per snapshot; all snapshots for only one main run, hour 0 and day 7 for the other two | 700–2,300 |
| E2: 6 snapshots × 36 problems × $1–3 per problem, again all snapshots for only one main run | 400–1,100 |
| Baselines (EoH, ReEvo, reproduction of ASRO, LACE) | 500–1,500 |
| **Total (without tier B)** | **about 6,300–14,400** |

---

## 15. Open decisions

1. Upper limit of the total cost; subscription or pay-as-you-go API.
2. Number of main runs (3 proposed, at least 2).
3. Models of the panel of solvers in E1: only Claude models, or also GPT and Gemini (which need accounts).
4. Which ablations: all 4 of tier A or not, and which of tier B.
5. Who does the human review of E4 (two people are needed).
6. Whether CO-Bench is a supplementary benchmark in E3.
