# Control experiment: does the accumulated knowledge help on problems the run never had?

Written on 2026-12-24, while `trial_v6` was in round 16 and before any design of the experiment was made. Nothing below is changed
once the designs have started; what turns out differently is added under "Deviations".

## Question
After 20 rounds the algorithm side has a library, skills and notes. Does an agent that has them design better algorithms for kinds of
problem it has never met than the same agent without them?

## Agents
| | full | none |
|---|---|---|
| Memory | library, skills and notes of the algorithm side after round 20 | empty |
| Model, effort, prompt | claude-sonnet-5-5, high, the algorithm side's prompt | the same |
| Attempts, time and cost limit of each, trial instances | 5, 8 minutes, $2, the same 4 | the same |

Neither has the conversations of the run: only what is in files counts. Designs of both run side by side in random order.

## Problems
The problems of CO-Bench: written by third parties, with public instances and best known values, and never shown to any agent of a run.
- 28 of the 36 are candidates. Left out for reasons that have nothing to do with results: one is polynomial, one has instances that are too
  large, five have fewer than 10 instances, and travelling salesman is a type of the run (see "Positive control").
- A type the run itself opened is left out as well, should it be the same problem.
- Screening: one attempt of the agent without memory for each candidate, on trial instances only. Where it falls
  short of the best known value by less than 0.5 % on average (instances where it beats that value count 0) there is no room for a difference, and the
  problem is left out. That attempt is not used again.
- **What the screening left (2026-12-24): 13 problems of 10 families.** Common due date scheduling; container loading, with and without weight limits; crew
  scheduling; Euclidean Steiner trees; flow shop and job shop; multidimensional knapsack, with and without demands; resource constrained shortest path; set
  partitioning; unconstrained guillotine cutting; period vehicle routing.
- Instances are drawn by a fixed seed: 4 for trials, up to 16 others for the test. Of collections of 40 or more the smaller half is dropped.
- Answers that some files carry (best known values, bounds, optimal tours) are removed from what agents and algorithms see.
- The converted scoring rules were compared with the originals on all 28 candidates: no difference.

**Positive control:** travelling salesman, a type the run mastered, on 32 public instances of 500 cities it has not seen. If memory does not help
even here, it is not being used. It is reported apart and does not enter the main result.

## Measurement
- A draft whose form is refused (such as too long a summary) may be mended up to 3 times without losing an attempt, so that knowing the format is no advantage.
- A design's entry is the attempt with the best mean score on the trial instances. Test instances are played only after all designs are finished.
- Score: the benchmark's own, 1 for the best known value, 0 for a run without a valid solution. Gap = 1 - score,
  where a best known value that any design beats on a test instance is replaced by the better one.
- **Primary: the win rate of full over none.** On each test instance the entries of both are compared, ties count one half; averaged over
  instances and pairs of repeats, then over the problems of a family, then over families (related problems count once).
- Uncertainty: 95 % interval from resampling families; two-sided sign-flip test over families.
- The claim "accumulated knowledge transfers to new problems" is supported if the interval lies above 0.5.
- Secondary: the win rate at the first attempt (a better start) and after 2, 3 and 4 attempts (faster improvement), the difference in mean gap, cost and time,
  and which library entries and skills were opened.

## Size
4 repeats of 5 attempts for each agent and problem: 112 designs. A pilot with 2 attempts, on two problems the screening had left out and on the positive control, tested the program and is not used.
The number of repeats is fixed beforehand; a repeat that the budget ($120)
does not allow is not begun, so both agents always have the same number.

## What it cannot show
- That more rounds help more: this needs snapshots of different rounds.
- Which part of the memory helps: this needs the variants without library, skills or notes.
- That the model does not know the benchmark: CO-Bench is public. This holds for both agents alike.

## Results (2026-12-25)
All 112 designs were finished, for $74. ![Win rates](control_experiment.png)

- **Primary: win rate 0.54, 95 % interval 0.46 to 0.63, p = 0.39. The claim is not supported.** Better on 7 problems, worse on 5, equal on 1.
- **Positive control: win rate 0.72**; mean gap 0.09 % against 0.22 %. All 4 designs with memory beat all 4 without (exact permutation test over designs,
  p = 0.03). The memory is used and helps on a type the run has mastered.
- First attempt: 0.58, interval 0.50 to 0.65, but p = 0.11 by the sign-flip test. After 2 to 4 attempts: 0.54. A hint of a better start at most.
- Mean gap: 1.0 percentage points worse with memory (interval -3.3 to 0.5), mostly from runs without a valid solution in crew scheduling (6 of 64, against 0).
- Cost per design: $0.69 with memory, $0.49 without; 52 s against 42 s per attempt.
- Use of memory: opened in 53 of 56 designs, mostly the handover and one skill, the harness for numba searches. Library or `lib/` code was opened mostly for
  the travelling salesman and job shop.

### Not planned beforehand, so only leads for later experiments
- With memory 41 of the 52 entries for new problems use numba, without it 21: what carries over is a way to build fast local search.
- Largest gains: period routing, container loading with weights, flow shop. Largest loss: multidimensional knapsack (win rate 0.19). With 13 problems
  compared, single ones may be chance.
- Leaving out the two problems on which all designs score about alike (constrained shortest path, common due date) gives 0.55, interval 0.45 to 0.66.

- Why some problems got worse: the 6 crew scheduling runs without a valid solution all come from one of the 4 designs. The multidimensional knapsack is
  consistent: all 4 designs lose, and all 4 are annealing in the form the skill gives, while 2 of the 4 without memory drop and refill items instead.
  The memory says nothing on knapsacks, set partitioning or crews. It records what failed within its own types, but not which method to take for
  which kind of problem.
- Later attempts of both agents hardly change the algorithm: the median change at the 5th is 0 lines. Five attempts are about two or three real ones.

### Deviations and checks
- Before the test the conversion of the scoring rules could be compared only on invalid solutions for about 16 of the 28 candidates. After it, one design
  for each of the 13 problems was run on 2 trial instances: 26 of 26 scores equal the benchmark's own.
- On the Steiner instance with 10,000 points the scoring itself is too slow, so entries of both agents score 0 there.
- Constrained shortest path should not have passed the screening: all entries of both agents reach the same values, and it counts as 0.5.
- No agent read files of the other agent or test data.
