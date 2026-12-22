# Self-play and proposer–solver co-evolution for LLMs and LLM agents (2023 – Dec 2026)

Scope: self-play and co-evolution machinery in the LLM literature, with classic background. Optimization- and heuristic-design competitors are only flagged here; another researcher covers them.

Labels used below:
- **[V]**: the venue or details were checked this session against arXiv, OpenReview, or conference pages.
- **[bk]**: the URL and claim come from background knowledge and were NOT re-fetched this session. Check these before citing in the paper.
- **[2025H2–2026]**: new work from July 2025 or later.

---

## Q1. Key works, venues and mechanisms (LLM self-play / asymmetric self-play)

### Takeaway
The field moved through three stages:
- **2024, symmetric self-play on fixed data:** SPIN and SPAG.
- **2025H1, "zero-data" asymmetric proposer–solver loops:** Absolute Zero, SPC, Sol-Ver, CURE.
- **2025H2–2026, many challenger–solver variants:** R-Zero, SQLM, LSP, Socratic-Zero, SPICE, Agent0, MAE, Self-play SWE-RL. These were followed by a wave of 2026 papers that diagnose and fix collapse: R-Diverse, Vocabulary Dropout, AnchorLoop, R-Quest, SWE-growth.

Almost all of these use **one shared model playing both roles**, and the two roles interact directly through the reward. Only a few insert a third party:
- a Judge (MAE), a Verifier (triadic self-evolution), or a Teacher (Socratic-Zero, SWE-growth);
- none of these third parties *constructs both sides' inputs* the way the user's meta-agent mediator does.

### Cited Findings

**Symmetric / fixed-data self-play (2024)**
- **SPIN (Self-Play Fine-Tuning)**
  - Paper: Chen et al., ICML 2024, arXiv 2401.01335 [bk] — [arXiv](https://arxiv.org/abs/2401.01335)
  - Mechanism: the model learns to tell its previous iterate's responses from human SFT responses, using a DPO-like loss.
  - "Proposer" and anti-collapse: there is no proposer, and the human data anchors the target. The fixed point is reached when the model matches the SFT distribution, so gains are bounded by the data.
  - Relevance: low. This is self-play as distribution matching, not task generation.
- **SPAG (Self-Play of Adversarial language Game, "Adversarial Taboo")**
  - Paper: Cheng et al., NeurIPS 2024, arXiv 2404.10642 [bk] — [arXiv](https://arxiv.org/abs/2404.10642)
  - Mechanism: an attacker and a defender play a zero-sum word game, and offline RL is run on game outcomes. Reasoning-benchmark gains were reported over about 3 epochs.
  - Relevance: an adversarial-game framing that needs a rule-based referee (game rules decide the winner).
- **eva (Evolving Alignment via Asymmetric Self-Play)**
  - Paper: Ye et al., arXiv 2411.00062 [bk; venue unverified] — [arXiv](https://arxiv.org/abs/2411.00062)
  - Mechanism: a "creator" evolves prompts and a "solver" is aligned with RLHF.
  - Proposer reward: a regret-like proxy, the reward-model score gap between the best and worst sampled responses.

**Zero-data asymmetric proposer–solver (2025H1)**
- **Absolute Zero / AZR**
  - Paper: Zhao et al., arXiv 2505.03335, NeurIPS 2025 poster [V] — [arXiv](https://arxiv.org/abs/2505.03335); [NeurIPS 2025 poster](https://neurips.cc/virtual/2025/poster/116121)
  - Mechanism: one model proposes and solves code-reasoning tasks (program, input, output triplets), covering deduction, abduction and induction. A Python executor validates the tasks and verifies the answers.
  - Results: the authors report SOTA among "zero"-setting models, +1.8 points on average over prior zero-setting models trained on in-domain data. The framing changed across versions: v1 says "learning progress", v3 says "learnability" — [arXiv](https://arxiv.org/abs/2505.03335)
  - Proposer reward [bk]: r = 1 − mean solve rate when 0 < rate < 1, and 0 otherwise (no reward for tasks that are always or never solved) — [arXiv HTML](https://arxiv.org/html/2505.03335v3)
- **SPC (Self-Play Critic)**
  - Paper: Chen et al., arXiv 2504.19162 [bk; venue unverified] — [arXiv](https://arxiv.org/abs/2504.19162)
  - Mechanism: a "sneaky generator" inserts subtle errors into reasoning steps, and a "critic" detects them, in an adversarial game. The game result gives the RL reward to both sides.
  - Relevance: a generator–verifier adversary on reasoning steps.
- **Sol-Ver (Solver–Verifier self-play for code)**
  - Paper: Lin et al., arXiv 2502.14948 [bk; venue unverified] — [arXiv](https://arxiv.org/abs/2502.14948)
  - Mechanism: the model writes both code and tests and iteratively refines both.
- **CURE / ReasonFlux-Coder**
  - Paper: Wang, Yang, Tian, Shen, Wang, arXiv 2506.03136, NeurIPS 2025 poster [V] — [NeurIPS](https://neurips.cc/virtual/2025/poster/115329); [arXiv](https://arxiv.org/abs/2506.03136v2)
  - Mechanism: one model is both coder and unit-tester, with no ground-truth code. The tester is rewarded for accepting correct programs and rejecting incorrect ones; the coder gets execution-based rewards.
  - Results: +6.2% on test-time scaling and +25.1% on agentic unit-test generation. The tester can also serve as a reward model.
- **Self-Challenging Language Model Agents**
  - Paper: Zhou et al., arXiv 2506.01716 [bk; venue unverified] — [arXiv](https://arxiv.org/abs/2506.01716)
  - Mechanism: the agent writes "Code-as-Task" problems (instruction, verification function, example solution, failure cases) and trains on them. The verification code ensures the tasks can be checked.
- **SPIRAL**
  - Paper: Liu et al., arXiv 2506.24119 [bk; venue unverified] — [arXiv](https://arxiv.org/abs/2506.24119)
  - Mechanism: multi-turn zero-sum games (TicTacToe, Kuhn poker, negotiation) against continuously updated self-copies, with role-conditioned advantage estimation. Reasoning transfer was reported.

**Challenger–solver wave [2025H2–2026]**
- **R-Zero**
  - Paper: Huang, Yu et al. (Tencent AI Seattle), arXiv 2508.05004; ICLR 2026 [V] — [arXiv](https://arxiv.org/abs/2508.05004); [ICLR 2026 proceedings](https://proceedings.iclr.cc/paper_files/paper/2026/hash/d49b9aacebda61051166335af6fd3061-Abstract-Conference.html)
    - A NeurIPS 2025 virtual page also exists, probably a workshop (unverified) — [NeurIPS](https://neurips.cc/virtual/2025/131065)
  - Mechanism: a Challenger is trained with GRPO, rewarded by the uncertainty (self-consistency) of a frozen Solver. The Solver then trains on filtered questions using majority-vote pseudo-labels.
  - Results: +6.49 math and +7.54 general reasoning on Qwen3-4B-Base — [arXiv](https://arxiv.org/html/2508.05004v4)
  - [bk] Additional details:
    - The uncertainty reward is 1 − 2|p̂ − 0.5|, with a BLEU-clustering repetition penalty.
    - Questions are kept only if solver consistency falls in a band around 50%.
    - It runs a few (about 3) co-evolution iterations, and the paper notes that pseudo-label accuracy falls as difficulty rises.
- **SQLM (Self-Questioning Language Models)**
  - Paper: Chen et al., arXiv 2508.03682 [venue unverified] — [arXiv](https://arxiv.org/html/2508.03682v3)
  - Mechanism: an asymmetric proposer and solver.
  - Proposer reward: given only when a problem is "not too easy or too difficult". The solver is rewarded by majority vote when no ground truth exists; for coding, proposer-written unit tests are used [bk].
- **Language Self-Play (LSP)**
  - Paper: Kuba, Gu, Ma, Tian, Mohan (Meta Superintelligence Labs, UC Berkeley), arXiv 2509.07414 — [arXiv](https://arxiv.org/pdf/2509.07414)
  - Venue: listed on the ICLR 2026 virtual site; main track vs. workshop unverified — [ICLR](https://iclr.cc/virtual/2026/10018625)
  - Mechanism: a Challenger writes instructions and a Solver follows them, run on Llama-3.2-3B-Instruct for instruction following.
  - [bk] Details: both roles are one model, trained with a min–max objective and a reward model as judge. A "self-quality" reward is added to prevent adversarial nonsense prompts.
- **Socratic-Zero**
  - Paper: Wang, Jiao, Zhang, Peng, … L. Zhang, arXiv 2509.24726, no venue found [V] — [arXiv](https://arxiv.org/html/2509.24726v1)
  - Mechanism: three agents, Teacher, Solver and Generator.
  - [bk] Details:
    - A frozen strong Teacher LLM inspects the Solver's failures and writes refined or harder problems.
    - The Generator is trained to imitate the Teacher's question-design strategy. Its reward is a Gaussian-shaped utility centred on a target Solver success rate.
  - Relevance: **closest LLM analogue to the user's mediator.** A third agent sees one side's outcomes and builds the other side's inputs.
- **SPICE (Self-Play In Corpus Environments)**
  - Paper: Meta FAIR / NUS, arXiv 2510.24684 [venue unverified] — [arXiv](https://arxiv.org/abs/2510.24684v1); [blog](https://benjamin-eecs.github.io/blog/2025/spice/)
  - Mechanism: the Challenger writes questions from documents with document-grounded verifiable answers. The Reasoner answers without the document, which creates information asymmetry.
  - Challenger reward: based on the variance of the Reasoner's success across attempts, so it peaks at 50% solve rate.
  - Results: +8.9% math and +9.8% general reasoning, beating R-Zero and AZR. A fixed (not co-trained) Challenger gives slower, smaller gains.
- **Agent0**
  - Paper: arXiv 2511.16043; listed on the ICLR 2026 virtual site, main vs. workshop unverified — [arXiv](https://arxiv.org/abs/2511.16043v1); [ICLR](https://www.iclr.cc/virtual/2026/10018654)
  - Mechanism: a curriculum agent and an executor agent, both starting from the same base model, with tool-integrated reasoning (code interpreter).
  - Curriculum reward: R_unc (executor uncertainty) + R_tool (tool use) + R_rep (repetition penalty). The executor uses majority-vote pseudo-labels.
  - Results: +18% math and +24% general reasoning on Qwen3-8B-Base. Code: github.com/aiming-lab/Agent0.
- **Multi-Agent Evolve (MAE)**
  - Paper: arXiv 2510.23595 [venue unverified] — [arXiv](https://arxiv.org/html/2510.23595v3)
  - Mechanism: a Proposer, a Solver and a **Judge**, all from one LLM.
  - Rewards: the Judge rewards the Solver for accurate reasoning. The Proposer gets a quality reward from the Judge plus a difficulty reward that grows when the Solver fails.
  - Relevance: the closest "referee" design. The Judge grades both sides, but it does not construct their inputs.
- **Triadic self-evolution (Proposer / Solver / Verifier)**
  - Paper: arXiv 2603.02218 [venue unverified] — [arXiv](https://arxiv.org/pdf/2603.02218)
  - Mechanism: a verifier role provides the training signal in math and coding.
- **Guided Self-Evolving LLMs with Minimal Human Supervision**
  - Paper: arXiv 2512.02472 [venue unverified] — [arXiv](https://arxiv.org/html/2512.02472v1)
- **Self-play SWE-RL (SSR)**
  - Paper: Wei et al. (Meta FAIR + UIUC), arXiv 2512.18552; ICML 2026, PMLR v306 [V] — [arXiv](https://arxiv.org/abs/2512.18552); [ICML 2026](https://icml.cc/virtual/2026/poster/66747); [PMLR](https://proceedings.mlr.press/v306/wei26x.html)
  - Mechanism: one policy is both bug-injector and bug-solver in real repositories. Each bug is specified by a **test patch**, which makes it verifiable. "Higher-order bugs" are built from the solver's failed repairs.
  - Results: +10.4 on SWE-bench Verified and +7.8 on SWE-Bench Pro, beating a human-data baseline.
  - Ablations: injection-only or solve-only training is much worse. Vanilla prompted injection collapses to trivial one-line bugs.
- **SWE-growth [2026]**
  - Paper: Liang et al., arXiv 2611.23876, preprint (18 Nov 2026) [V] — [arXiv](https://arxiv.org/abs/2611.23876)
  - Mechanism: an Injector, a Student and a Teacher. Tasks the Teacher solves but the Student fails become SFT demonstrations. Mixed-outcome tasks with a positive Teacher–Student gap are used for RL. Task eligibility, which depends on Teacher outcomes, guides Injector updates.
  - Results: SWE-bench Pro 27.7 → 31.7 and TerminalBench 2.1 11.0 → 17.2 by Round 2, on Qwen3-Coder-30B-A3B.
  - Relevance: the Teacher works as an eligibility filter that sits between the Injector and the Student, which partly resembles a mediator.
- **Other 2026 self-play variants found (abstracts not fetched)**
  - Tool-R0: self-evolving tool-learning agents from zero data — [arXiv 2602.21320](https://arxiv.org/html/2602.21320v1)
  - π-Play: multi-agent self-play via privileged self-distillation — [arXiv 2604.14054](https://arxiv.org/pdf/2604.14054)
  - Skill Self-Play: co-evolving skills — [arXiv 2607.22529](https://arxiv.org/pdf/2607.22529v1)
  - STRETCH: a unified self-taught framework — [arXiv 2609.18642](https://arxiv.org/pdf/2609.18642)

**Generator–tester background for code**
- **CodeT**
  - Paper: Chen et al., ICLR 2023, arXiv 2207.10397 [bk] — [arXiv](https://arxiv.org/abs/2207.10397)
  - Mechanism: the LLM writes both code and tests, and dual execution agreement ranks the solutions. This is inference-time only, with no co-training. It is the ancestor of CURE and Sol-Ver.

### Inferences
- In 2025–2026 LLM self-play, the dominant template is: shared weights, GRPO on both roles, and a proposer reward that peaks near 50% solver success, with uncertainty and variance as proxies. The user's design differs on three axes, and each is a selling point if it is positioned carefully:
  - The agents are separate.
  - They never interact directly; a mediator builds their inputs.
  - There are reviewer agents.
- The ICLR/ICML 2026 accept list (R-Zero, SSR, possibly Agent0 and LSP) shows that reviewers accept "zero-data co-evolution" as a contribution. They now expect, however, explicit evidence on collapse and stability (see Q3 and Q5).

### Gaps
- Venues not confirmed: SPC, Sol-Ver, SQLM, SPICE, MAE, Self-Challenging, SPIRAL, eva, Socratic-Zero. Agent0 and LSP are listed on the ICLR 2026 site, but whether they are main-track or workshop papers was not confirmed.
- Exact proposer-reward formulas marked [bk] (R-Zero, SQLM, Socratic-Zero, LSP) should be checked against the PDFs.

---

## Q2. Classic background: AlphaZero, asymmetric self-play, UED, POET, coevolution pathologies and remedies

### Takeaway
The proposer–solver loop is a rediscovery of three older lines of work:
- **Asymmetric self-play** (Sukhbaatar 2018).
- **Unsupervised environment design**: PAIRED's regret, PLR/ACCEL's level replay and editing, POET's minimal criterion and transfer.
- **Competitive coevolution**: Hillis' host–parasite sorting networks, and the long GECCO-era literature on pathologies (cycling, disengagement, forgetting, mediocre stable states) and archive or Pareto remedies.

The user's generator-versus-algorithm-designer system is literally host–parasite coevolution (instances as parasites, heuristics as hosts). That literature should be cited, and its remedies should be explicitly borrowed or contrasted.

### Cited Findings
- **AlphaZero**
  - Paper: Silver et al., Science 2018 [bk] — [Science](https://doi.org/10.1126/science.aar6404)
  - Content: symmetric self-play with MCTS. The opponent is the current policy, and the game rules act as a perfect verifier.
- **Asymmetric self-play**
  - Paper: Sukhbaatar et al., "Intrinsic Motivation and Automatic Curricula via Asymmetric Self-Play", ICLR 2018, arXiv 1703.05407 [bk] — [arXiv](https://arxiv.org/abs/1703.05407)
  - Mechanism: Alice proposes a task by acting, and Bob must reverse or repeat it. Alice's reward is max(0, t_Bob − t_Alice), so she is pushed toward tasks just beyond Bob's ability but within her own. This is the direct ancestor of "difficulty at the solver's frontier."
  - Follow-up: OpenAI's asymmetric self-play for robot manipulation (Plappert et al., arXiv 2101.04882) [bk] — [arXiv](https://arxiv.org/abs/2101.04882)
- **PAIRED / Unsupervised Environment Design**
  - Paper: Dennis et al., NeurIPS 2020, arXiv 2012.02096 [bk] — [arXiv](https://arxiv.org/abs/2012.02096)
  - Mechanism: the adversary's reward is *regret*, the antagonist's return minus the protagonist's return. Adding an antagonist prevents unsolvable environments, because an impossible level gives zero regret.
  - Relevance: the canonical fix for the "unsolvable instance" degeneracy. The user's analogue would be the gap between a reference or best-known solver and the current heuristic.
- **Prioritized Level Replay (PLR)**
  - Paper: Jiang et al., ICML 2021, arXiv 2010.03934 [bk] — [arXiv](https://arxiv.org/abs/2010.03934)
  - Mechanism: replay levels with high positive value-loss (a learning-potential proxy).
- **Robust PLR**
  - Paper: Jiang et al., NeurIPS 2021, arXiv 2110.02439 [bk] — [arXiv](https://arxiv.org/abs/2110.02439)
- **ACCEL**
  - Paper: Parker-Holder et al., ICML 2022, arXiv 2203.01302 [bk] — [arXiv](https://arxiv.org/abs/2203.01302)
  - Mechanism: evolve levels by small edits to high-regret levels, keeping the curriculum at the frontier.
- **POET**
  - Paper: Wang et al., arXiv 1901.01753 [bk] — [arXiv](https://arxiv.org/abs/1901.01753)
  - Mechanism: open-ended co-evolution of environment and agent pairs. A **minimal criterion** keeps new environments not too easy and not too hard, and agents are transferred between environments.
- **Enhanced POET**
  - Paper: Wang et al., ICML 2020, arXiv 2003.08536 [bk] — [arXiv](https://arxiv.org/abs/2003.08536)
  - Mechanism: adds the domain-general PATA-EC novelty measure based on agent ranking, instead of hand-designed environment features.
- **"No Regrets" / learnability sampling**
  - Paper: Rutherford et al., NeurIPS 2024, arXiv 2408.15099 [bk] — [arXiv](https://arxiv.org/abs/2408.15099)
  - Finding: score = p(1 − p), maximal at a 50% success rate. It outperforms regret approximations in practice.
  - Relevance: this is exactly the form later used by SPICE (variance) and R-Zero.
- **Learning progress**
  - ALP-GMM: Portelas et al., CoRL 2019, arXiv 1910.07224 [bk] — [arXiv](https://arxiv.org/abs/1910.07224)
  - OMNI (an LLM judges "interestingness"): Zhang et al., ICLR 2024, arXiv 2306.01711 [bk] — [arXiv](https://arxiv.org/abs/2306.01711)
- **PSRO (Policy-Space Response Oracles)**
  - Paper: Lanctot et al., NeurIPS 2017, arXiv 1711.00832 [bk] — [arXiv](https://arxiv.org/abs/1711.00832)
  - Mechanism: populations, a meta-game Nash solver, and best responses. This is the remedy for cycling in non-transitive games, and ASRO adopts it for heuristics (see Q4).
- **Hillis 1990**
  - Paper: "Co-evolving parasites improve simulated evolution as an optimization procedure", Physica D 42 [bk] — [DOI](https://doi.org/10.1016/0167-2789(90)90076-2)
  - Content: sorting networks (hosts) co-evolved with test-case sets (parasites). The parasites kept the population from stalling on easy tests.
  - Relevance: the earliest direct analogue of the user's instance-generator versus algorithm-designer setup.
- **Hall of fame / competitive fitness sharing / shared sampling**
  - Paper: Rosin & Belew, Evolutionary Computation 5(1), 1997 [bk] — [DOI](https://doi.org/10.1162/evco.1997.5.1.1)
- **Red Queen and coevolutionary progress tracking (CIAO plots)**
  - Paper: Cliff & Miller, ECAL 1995 [bk] — [Springer](https://link.springer.com/chapter/10.1007/3-540-59496-5_331)
- **Disengagement, cycling, relativism**
  - Paper: Watson & Pollack, "Coevolutionary dynamics in a minimal substrate", GECCO 2001 [bk] — [PDF via CiteSeerX/Brandeis](https://www.cs.brandeis.edu/~richardw/)
  - Content: identifies disengagement (one side becomes too strong, so the gradient is lost), cycling in intransitive games, and focusing or over-specialisation.
  - Note: URL approximate; verify.
- **Pareto coevolution**
  - Paper: Ficici & Pollack, "Pareto optimality in coevolutionary learning", ECAL 2001 [bk] — [Springer](https://link.springer.com/chapter/10.1007/3-540-44811-X_34)
  - Content: treats each test as an objective, which avoids collapsing to a scalar average.
- **IPCA / LAPCA archives**
  - Paper: De Jong, GECCO 2004 [bk] — [Springer](https://link.springer.com/chapter/10.1007/978-3-540-24854-5_55)
  - Content: archives with monotonic progress guarantees.
- **Mediocre stable states**
  - Paper: Ficici & Pollack, "Challenges in coevolutionary learning: arms-race dynamics, open-endedness, and mediocre stable states", ALife VI, 1998 [bk] (no URL verified)
- **Survey**
  - Paper: Popovici, Bucci, Wiegand, De Jong, "Coevolutionary Principles", Handbook of Natural Computing, 2012 [bk] — [Springer](https://link.springer.com/referenceworkentry/10.1007/978-3-540-92910-9_31)
  - Content: a taxonomy of solution concepts (best worst-case, maximisation of expected utility, Pareto, Nash) and pathologies.
- **Miconi**
  - Paper: "Why coevolution doesn't 'work': superiority and progress in coevolution", EuroGP 2009 [bk] — [Springer](https://link.springer.com/chapter/10.1007/978-3-642-01181-8_5)
  - Content: distinguishes local, historical and global progress. Beating your current opponent does not imply global progress.

### Inferences
- **Pathology mapping onto the user's system:**
  - **Disengagement:** the generator makes instances where every heuristic fails equally, or none does, so there is no signal. Remedies: regret against a reference solver (PAIRED/ASRO), and a minimal criterion (POET).
  - **Cycling:** the generator alternates instance families and the designer forgets old ones. Remedies: a hall of fame or archive, and a PSRO meta-Nash.
  - **Focusing / over-specialisation:** the generator exploits one weakness. Remedies: Pareto coevolution, and diversity or novelty terms.
  - **Mediocre stable states and relativism:** in-loop "wins" do not mean global progress. Remedy: report fixed external benchmarks across iterations, measuring Miconi's global progress.
- **The mediator as a solution concept:** the user's mediator can be framed as implementing a specific coevolutionary "solution concept" (Popovici et al.). Examples are choosing which archive members or instances to show the designer, or which heuristics to show the generator. This is a principled way to argue the mediator's novelty.

### Gaps
- None of the classic references were re-fetched this session. Verify the bibliographic details, especially Watson & Pollack 2001 and Ficici & Pollack 1998.

---

## Q3. Proposer reward designs, verifiability, and anti-collapse mechanisms

### Takeaway
Proposer rewards fall into five families:
1. **Learnability at about 50% solve rate:** AZR, R-Zero, SPICE, SQLM, Socratic-Zero, "No Regrets".
2. **Regret or a gap to a reference:** PAIRED, eva, ASRO, ACEvo.
3. **Difficulty plus a quality judge:** MAE, LSP.
4. **Solver-failure-derived:** SSR higher-order bugs, SWE-growth Teacher–Student gap, Socratic-Zero teacher refinement.
5. **Novelty or diversity add-ons:** repetition penalties, memory banks, skill-level diversity, vocabulary dropout.

Verifiability comes from one of these:
- executors (code: AZR, CURE, SSR test patches);
- external solvers (OPT-Zero, ASRO reference solvers);
- grounding documents (SPICE);
- or, weakest, majority-vote pseudo-labels (R-Zero, Agent0, SQLM). The 2026 diagnosis papers identify these as a main source of drift.

### Cited Findings
- **AZR:** the proposer is rewarded for "learnability". Code executor validation ensures tasks are well-formed and deterministic — [arXiv](https://arxiv.org/abs/2505.03335)
- **SPICE:** the Challenger reward is the variance of the Reasoner's success. Corpus grounding gives verifiable answers and prevents the hallucinated self-labels of ungrounded self-play. Both corpus grounding and co-training the Challenger matter in ablations — [arXiv](https://arxiv.org/abs/2510.24684v1)
- **R-Zero:** the Challenger reward comes from the frozen Solver's self-consistency uncertainty, and Solver labels come from majority vote — [arXiv](https://arxiv.org/html/2508.05004v4)
- **Agent0:** the curriculum reward is executor uncertainty + tool-use reward + repetition penalty — [arXiv](https://arxiv.org/abs/2511.16043v1)
- **SQLM:** the proposer is rewarded only when a problem is neither too easy nor too hard. The solver uses majority vote as a correctness proxy — [arXiv](https://arxiv.org/html/2508.03682v3)
- **MAE:** the Proposer reward = Judge quality score + difficulty reward that rises when the Solver fails. The Judge scores general-domain answers — [arXiv](https://arxiv.org/html/2510.23595v3)
- **SSR:** bugs are specified by test patches, which makes them verifiable. Vanilla injection collapses to superficial one-line edits, so higher-order bugs built from solver failures keep difficulty up — [arXiv](https://arxiv.org/abs/2512.18552)
- **AnchorLoop (Self-Evolve With a Reference)** [2026]
  - Paper: Liao, Zhao, Cao, arXiv 2610.09856, 7 Oct 2026, preprint — [arXiv](https://arxiv.org/abs/2610.09856)
  - Failure modes identified in Agent0-style loops:
    - GRPO advantages vanish when all sampled answers agree.
    - Uncertainty rewards favour disagreement, which does not necessarily mean learnability.
  - Fix: a frozen previous-iteration Executor serves as an anchor, with a cross-reference advantage and an agreement-difference curriculum reward.
  - Results: +2.5 math and +2.8 general over Agent0 on 13 benchmarks. It keeps improving when the baseline plateaus.
- **R-Diverse** [2026]
  - Paper: Li et al., arXiv 2602.13103, preprint — [arXiv](https://arxiv.org/abs/2602.13103)
  - Failure mode, "Diversity Illusion":
    - **Local:** diversity is enforced only within a batch, so training cycles across iterations.
    - **Surface:** questions differ in wording but need the same skills.
  - Fixes: a Memory-Augmented Penalty (persistent memory bank across iterations, essentially a hall of fame or archive) and Skill-Aware Measurement.
  - Evidence: reports that R-Zero shows "non-sustained improvement".
- **Vocabulary Dropout** [2026]
  - Paper: arXiv 2604.03472 — [arXiv](https://arxiv.org/html/2604.03472v2)
  - Finding: proposer stagnation sets in early and coincides with an early plateau of solver gains. Standard diversity metrics fail to detect it.
  - Fix: a non-stationary constraint on the proposer's vocabulary.
- **R-Quest ("Questioning the Questions")** [2026]
  - Paper: Li, C. Huang (R-Zero author), … J. Huang, arXiv 2610.04299, Oct 2026 — [arXiv](https://arxiv.org/abs/2610.04299)
  - Failure modes:
    - Performance collapse over rounds.
    - **Invalid questions grow across rounds, and answer-consistency filtering *increases* their share.**
    - Lexical diversity controls miss equivalent problems.
  - Fix: the solver is trained to reject invalid questions, and those judgments set questioner rewards and filter data. A frozen base model gives pairwise novelty feedback.
  - Results: 10 rounds, peaking at the last; beats R-Zero by 17.32 points on 12 benchmarks.
- **Algorithmic mode collapse in code-level autonomous research loops** [2026]
  - Paper: arXiv 2609.00077 — [arXiv](https://arxiv.org/pdf/2609.00077)
  - Findings:
    - The gap between in-loop metric gains and held-out gains widens.
    - Mechanism entropy collapses by about 0.6 nats while surface diversity stays flat.
  - Relevance: high for a heuristic-design loop.
- **Related RLVR collapse papers (not fetched)** [2026]
  - "Understanding and Preventing Catastrophic Strategy Collapse in RLVR" — [arXiv 2610.02835](https://arxiv.org/pdf/2610.02835)
  - "Measuring and Mitigating Solution Mode Collapse in RLVR" — [arXiv 2610.11064](https://arxiv.org/pdf/2610.11064)

### Inferences
- **The user's design already contains anti-collapse structure that 2026 papers add after the fact:**
  - **Reviewer agents** play the role of R-Quest's validity filter and MAE's quality Judge.
  - **The mediator** can keep a persistent archive, playing the role of R-Diverse's memory bank, a hall of fame, or a PSRO pool.
  - **Optimization instances are objectively verifiable:** feasibility checks plus objective value against a reference solver. That avoids the majority-vote pseudo-label drift documented for R-Zero and Agent0.
- **Recommended proposer reward for instance generation:** regret or a normalized gap to a strong reference solver (ASRO-style), gated by a feasibility/validity check (reviewer) and a minimal criterion (not trivially solved, not beyond the reference). Novelty should be measured at the "skill/mechanism" level, not on the surface. This matches the R-Diverse and 2609.00077 findings.
- **Reviewers will probably ask** for:
  - multi-iteration curves (at least 5–10 rounds) on *fixed external* benchmarks;
  - ablations of the mediator (versus direct interaction) and of the reviewers;
  - a mechanism-diversity metric.

### Gaps
- No paper found gives a formal comparison of proposer-reward families on the same testbed. "No Regrets" (UED) is the closest, and it is not LLM-based.

---

## Q4. LLM self-play applied to optimization / heuristics / OR, or to algorithm/code generation with test generators

### Takeaway
At least four works directly co-evolve **instance or problem generators against LLM-designed solvers or heuristics**:
- **ACEvo (formerly EALG)**;
- **ASRO** (game-theoretic, PSRO-style; ICML 2026 virtual-site listing);
- **PIAC** (portfolios plus potential-aware instance generation);
- **OPT-Zero** (proposer–solver RL for optimization modeling, solver-grounded).

These are the closest competitors to the user's submission. None, as far as their abstracts and fetched text show, uses a mediator that builds both sides' inputs with no direct interaction, or reviewer agents per stage. This should be flagged to the competitor researcher.

### Cited Findings
- **ACEvo / EALG**
  - Paper: arXiv 2506.02594; v1 title "EALG: Evolutionary Adversarial Generation of Language Model–Guided Generators for Combinatorial Optimization", now listed as "ACEvo: Adversarial Co-Evolution of Problem Distributions and Solvers for Combinatorial Optimization"; v2 2026; venue unverified — [arXiv v1](https://arxiv.org/html/2506.02594v1); [arXiv current](https://arxiv.org/html/2506.02594)
  - Mechanism: the LLM mutates instance-generation *programs* toward a larger relative optimality gap and synthesises solver code to shrink it.
  - Feedback: an "Evolutionary Reflection" step gives failure-mode feedback.
  - Results: generated instances raise the gaps of FunSearch, EoH, KGLS and ReEvo.
- **ASRO (Algorithm Space Response Oracles), "Game-Theoretic Co-Evolution for LLM-Based Heuristic Discovery"**
  - Paper: Ke, Li, Xing, Zhang, Cheng, arXiv 2601.22896, Jan/Feb 2026 — [arXiv](https://arxiv.org/abs/2601.22896)
  - Venue: the search surfaced an ICML 2026 poster page — [ICML 2026](https://icml.cc/virtual/2026/poster/60545). The arXiv page lists no venue, so treat it as likely ICML 2026 and verify.
  - Mechanism:
    - Solver and instance-generator programs are players in a two-player zero-sum game, and each side keeps a growing strategy pool.
    - LLM best-response oracles play against mixed meta-strategies (approximate minimax, by LP or multiplicative weights).
    - The payoff is the normalized gap (V − v*)/v*, with references from CP-SAT or Martello–Toth bounds (bin packing), Concorde (TSP), and PyVRP (CVRP).
    - A fixed base generator supplies part of the instances, for stability.
    - T = 8 iterations.
  - Results: TSP gap 0.05 vs. 0.27 for EoH. OBP Hard28-SA 12.45 vs. 40.02. CVRP-X 13.65 vs. 25.71.
  - Self-play (pool-size-1) ablation: beats EoH but loses to ASRO, especially on larger TSPLIB. The paper names cycling as a risk of EALG-style memoryless self-play — [arXiv HTML](https://arxiv.org/html/2601.22896v2)
- **PIAC ("Evolving Parallel Algorithm Portfolios via Potential-Aware Instance Generation with LLMs")**
  - Paper: arXiv 2608.06808 [2026] — [arXiv](https://arxiv.org/pdf/2608.06808)
  - Content: criticises co-evolution that equates instance quality with hardness, and proposes a potential-gain metric that needs no reference solutions.
- **OPT-Zero ("Learning to Optimize through Solver-Grounded Self-Play")**
  - Paper: Jiang, Wu, Zhou, Xu, Nuijten, Zhang, arXiv 2609.34205, 28 Sep 2026, preprint — [arXiv](https://arxiv.org/abs/2609.34205v1)
  - Mechanism: one LLM is both Proposer and Solver. The Proposer generates optimization problems with formulation and code; the Solver solves from the natural-language description alone. External optimization-solver feedback grounds the rewards, and alternating RL training forms an auto-curriculum.
  - Results: matches data-dependent SOTA with no curated data.
- **Adjacent work**
  - CALM, co-evolution of algorithms and the LLM (fine-tuning during heuristic search), ICLR 2026 — [ICLR 2026 PDF](https://proceedings.iclr.cc/paper_files/paper/2026/file/75ed738c083f8941cfc990245e4f6265-Paper-Conference.pdf)
  - COvolve, environment and policy design as a zero-sum game, cited in arXiv 2609.18642 — [arXiv](https://arxiv.org/pdf/2609.18642)
- **Code with test generators**
  - CURE (coder–tester co-evolution) — [NeurIPS 2025](https://neurips.cc/virtual/2025/poster/115329)
  - Sol-Ver — [arXiv](https://arxiv.org/abs/2502.14948)
  - CodeT — [arXiv](https://arxiv.org/abs/2207.10397)
  - SSR (bug injection as test-patch-specified task generation) — [arXiv](https://arxiv.org/abs/2512.18552)
  - AZR (program triplets) — [arXiv](https://arxiv.org/abs/2505.03335)

### Inferences
- ASRO is the most dangerous competitor on the "generator vs. heuristic designer" axis. It already has a game-theoretic solution concept, strategy pools, and an ICML 2026 listing. The user must differentiate on:
  - the mediator, with information asymmetry and the two sides never meeting;
  - reviewer agents;
  - possibly agentic (not single-oracle) designers;
  - and/or a richer instance-quality notion than raw hardness (PIAC's criticism).
- If the user's mediator selects which archived opponents or instances each side sees, it is functionally a meta-strategy solver. The paper should say so explicitly, compare against a PSRO/ASRO-style meta-Nash and a memoryless self-play baseline, and argue what the LLM mediator adds, such as semantic summarisation of failure modes (similar to ACEvo's Evolutionary Reflection and Socratic-Zero's Teacher).

### Gaps
- Exact iteration counts and anti-collapse details for ACEvo, PIAC and OPT-Zero were not extracted. Only abstracts or summaries were fetched.
- ASRO's appendix self-play numbers were truncated.

---

## Q5. Long-horizon stability: iteration counts, saturation, documented failure modes

### Takeaway
Most LLM self-play papers run few outer iterations: about 3 for R-Zero-style loops [bk], 2 rounds for SWE-growth, and 8 for ASRO. Gains typically saturate or reverse after a few rounds.

2026 papers explicitly document the problem, then report that their fixes sustain improvement over about 10 rounds:
- non-sustained improvement in R-Zero (R-Diverse);
- early proposer stagnation (Vocabulary Dropout);
- vanishing advantages and plateau (AnchorLoop);
- performance collapse with a growing share of invalid questions (R-Quest);
- trivial-bug collapse (SSR);
- in-loop versus held-out divergence (2609.00077).

Long-horizon stability is therefore an open, reviewer-salient issue. A paper that shows 10+ stable rounds on fixed external benchmarks would stand out.

### Cited Findings
- **Iteration counts and plateaus**
  - R-Diverse: R-Zero shows non-sustained improvement, with early gains degrading as self-play continues — [arXiv](https://arxiv.org/abs/2602.13103)
  - R-Quest: performance collapses under repeated self-training. Its own method is evaluated over 10 rounds, peaking at round 10 — [arXiv](https://arxiv.org/abs/2610.04299)
  - AnchorLoop: the unanchored Agent0 baseline shows diminishing gains in later iterations — [arXiv](https://arxiv.org/abs/2610.09856)
  - Vocabulary Dropout: stagnation sets in early and coincides with an early plateau of solver capability — [arXiv](https://arxiv.org/html/2604.03472v2)
  - ASRO: T = 8 co-evolution iterations — [arXiv HTML](https://arxiv.org/html/2601.22896v2)
  - SWE-growth: results reported "by Round 2" — [arXiv](https://arxiv.org/abs/2611.23876)
- **Failure modes**
  - SSR: vanilla bug injection collapses to superficial one-line modifications — [arXiv](https://arxiv.org/abs/2512.18552)
  - SPICE: a fixed Challenger gives slower, smaller gains, so co-evolution is needed for sustained difficulty — [arXiv](https://arxiv.org/abs/2510.24684v1)
  - 2609.00077: in-loop metric gains diverge from held-out gains, and mechanism-level entropy collapses while surface diversity is flat — [arXiv](https://arxiv.org/pdf/2609.00077)
  - Classic analogues: disengagement and cycling (Watson & Pollack 2001 [bk]); local vs. global progress (Miconi 2009 [bk]) — [Springer](https://link.springer.com/chapter/10.1007/978-3-642-01181-8_5)

### Inferences
- The dominant documented failure chain in 2025–2026 LLM self-play:
  1. Pseudo-label or consistency rewards let invalid or ambiguous problems in.
  2. The proposer reuses modes (diversity illusion).
  3. Advantages vanish.
  4. The solver plateaus or declines within about 3–5 rounds.
- The user's design removes link 1 through objective verification and reviewers, and can attack link 2 through a mediator-held archive. The ICML paper should therefore show:
  - 10+ rounds;
  - external fixed benchmarks every round (Miconi's global progress, or CIAO-style plots);
  - a mechanism-diversity measure for both instances and heuristics;
  - an ablation that removes the mediator or archive, showing cycling or forgetting.

### Gaps
- No LLM self-play paper found runs dozens of rounds or more. Evidence beyond about 10 rounds is absent.
- R-Zero's exact per-iteration numbers were not extracted this session ([bk] says about 3 iterations).
