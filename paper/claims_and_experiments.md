# Claims and experiments

> First draft, 2026-12-19; the test set of E2 (section 2) was added the same day. It goes through `reports/evaluation_plan_v4.md` again under the definitions of `system_statement.md`; E7 and E8 are new. The evaluation plan remains the authority on how each experiment is done; where the two differ, the newer one holds, to be merged in the next version of the evaluation plan. Written before framework v5, whose changes to references, regret and the shelf are in `reports/framework_v5.md`.

## 1. Claims and evidence

| No. | Claim | Experiment | In v4 |
|---|---|---|---|
| C1 | The problem side becomes an expert at posing problems as $t$ grows: on the same tasks, later snapshots write harder and more discriminating problems that are still valid | E1 | yes |
| C2 | The algorithm side becomes an expert at algorithms as $t$ grows: it gets stronger, does not forget, and learns new types faster | E2 | yes |
| C3 | On public benchmarks the final expert is no weaker than existing methods | E3: TSPLIB, CVRPLib, bin packing benchmarks; against EoH, ReEvo, LACE, ASRO | yes |
| C4 | All progress comes from the memory $S_t$, and we can say from which part | **E7 ablation of memory components** | new |
| C5 | Progress comes from the design of the system: competition, governance by the Meta, open problem writing | E5 ablations during training | yes |
| C6 | Open problem writing can be trusted: types are valid, cheating is detected | E4: human review, cheating samples, accuracy of the Meta's verdicts | yes |
| C7 | The expert can be exported and transferred | **E8 transfer** | new |
| C8 | The system can run unattended for a long time at a controlled cost | E6: interruptions and recovery, cost, core hours | yes |

## 2. The problem set of E2: written after the run

No hold-out set is split off before the run. After the run the problem side writes a new set of problems; once it is validated and frozen, the algorithm snapshots and the baselines are tested on it. The problems are then new to every snapshot and every baseline, and their format is already that of the league, so no external benchmark has to be converted.

### Three problem sets

| Set | Source | Purpose | Status |
|---|---|---|---|
| **Test set** | after the main run, the problem side of the final snapshot does a series of open problem-writing tasks: 40–60 problems, of which 30–40 remain after validation | on new problems, which algorithm snapshots and baselines are stronger | main result |
| **Cross set** | with two main runs, the algorithm snapshots of run 1 are tested on the test set of run 2, and the reverse | is the strength also there on problems of another, independent author | robustness check of the main result |
| **In-run set** | problems admitted during the run: the 6 initial ones, and 10 each of easy, medium and hard (as now) | no forgetting; mastery of problems seen before | supplement, not main evidence of growing ability |

Whether the expert is also strong on problems designed by people is answered by the public benchmarks of E3. CO-Bench and ALE-Bench are kept for evaluation only (decided 12-19): the problem side never sees them during a run, so they are unseen by every snapshot.

### Writing, validating, freezing

1. **Writing**: only open tasks, no tasks aimed at a given algorithm. The structures must be spread out, with a cap on the number per type. The problem side may read its own library and notes as usual; the shelf is closed during runs and is not given here either.
2. **Validation**:
   - contract test;
   - the reference solution is feasible on every instance;
   - duplicate check against the problems of the run: exact copies and problems of similar structure;
   - a fixed judge checks that the rules agree with the statement.

   Problems that fail are removed.
3. **Freezing**: problems and instance seeds are written to `test_set.csv` and committed to git, and never changed afterwards. No algorithm is tested before the set is frozen. This amounts to preregistration.
4. **Testing**: algorithm snapshots and baselines answer under the same time, cost and number of attempts. The baselines include EoH, ReEvo, the LLM alone and classical heuristics.

### Biases and remedies

| Bias | Cause | Remedy |
|---|---|---|
| Common origin (favours late algorithms) | the final problem side evolved in the same league as the late algorithm side, so its problems fall into structures the latter knows | the cross set; mark for each problem whether its type appeared in the run, and report both groups separately |
| Targeting (against late algorithms) | the archive of the problem side records the weaknesses of late algorithms | only open tasks; this bias lowers the scores of late algorithms, so if they still win the conclusion is stronger |
| Reference | the gap is measured against the problem's own `solver.py`; with a weak reference the score does not discriminate | the main metric becomes independent of the reference, see below |

### Metrics

- **Main metric: gap to the best solution.** The reference of each instance is the best solution among all algorithms tested (snapshots and baselines) and the problem's own reference solution. Putting it in place of the reference in the gap formula gives the gap to the best solution.
- **Pairwise win rate**: compared in pairs on the same instances.
- **Supplement**: gap and ngap against the problem's own reference, as defined in the league.

## 3. New experiments

### E7 Ablation of memory components (offline, no new league run)

Take the final snapshot $S_T$. Remove one component at a time and run E2 (and E1) again:

| Variant | Component removed | Question answered |
|---|---|---|
| Full | — | baseline |
| −$L$ | library of entries | does it copy its own old code, or has it really learned |
| −$\Sigma$ | skills | are skills useful |
| −$K$ | notes and code modules | are notes useful |
| −$H$ | archive | is the history by problem type useful |
| Only $\Sigma$ | all the rest | can skills alone make the expertise (the most portable part) |
| Hour 0 | everything | start of the curve |

Because $\theta$ is fixed, these experiments are the most direct proof that learning sits in memory. Each variant costs one more E2, about $50–100, while each ablation during training takes 3 days. The export program needs an option to assemble by component.

### E8 Transfer

| Variant | Question answered |
|---|---|
| Hand $S^A_T$ to Haiku or Opus | is the knowledge usable only by the original model |
| Hand $S^A_T$ to another coding agent (optional) | is the format of the knowledge general |
| Control: the same model without memory | does memory bring a gain on different models |

If a weaker model with $S_T$ beats a stronger model without memory, the paper becomes very convincing.

## 4. Changes to v4

- **"Experience is used" in E2**: add statistics on skill calls: which skills were called, results before and after the call, and how the number and content of skills change with $t$. The data are the `loaded.json` of each call and the transcripts.
- **Priority in E5**: E7 already answers whether accumulation is useful, so "no accumulation" during training moves to tier B. The "Nash meta-solver" stays in tier A: it is the comparison reviewers are most likely to ask for.
- **Problem set of E2**: as in section 2. The four in-run tiers move from main evidence to supplement; no hold-out set from the shelf.
- **The shelf is for evaluation only (12-19)**: in the 10 rounds of real10 the problem side never once read the shelf. It is closed during runs (`shelf: []`), and CO-Bench and ALE-Bench are used only in E3, so they are a clean external test set. The "no shelf" ablation of E5 is dropped, since this is now the default.
- **Schedule**: v4 planned to start the main runs on 12-18, which has passed. It will be rescheduled once the 10-round trial gives the real cost per round.

## 5. Number of runs

| Run | Number | Length | Evaluation |
|---|---|---|---|
| Main run | at least 2, preferably 3 | 5–7 days | first: E1 and E2 on 6 snapshots, E7 and E8 on the final snapshot; the others: only hour 0 and the final snapshot |
| Ablations during training | 3: fixed rules, Nash meta-solver, single agent | 3 days each, compared with the first 3 days of the main run | the same measurements as E1 and E2 |

**Saving money:** "fixed rules" and "Nash meta-solver" can branch off the hour-24 snapshot of the main run (`run.py --from`), which saves about one day of cost each. The price is that they only answer "what happens if it is removed midway". "Single agent" has a different structure and must run from the start.

**Total days:** at least about 19–23, preferably 24–30; runs can go in parallel. The bottleneck is the Claude quota: for parallel runs a pay-as-you-go API is advised.

**Limit of 40 minutes per round:** at most about 36 rounds a day, about 250 rounds in 7 days.

## 6. Minimal set of experiments

1. A 10-round trial: confirm that skills and handover work in a real run, and get the cost per round.
2. 2–3 main runs.
3. After the first main run: write, validate and freeze the test set; then E1 and E2 on 6 snapshots.
4. E7 on the final snapshot.
5. E3: the main table covers only the three initial types, with CO-Bench as a supplement.
6. E4: extend the cheating samples to 30 and do the human review.
7. E5: 3 ablations.
8. E8: at least "hand it to Haiku".
