# LLM-driven Automated Algorithm / Heuristic Design (AHD) for Optimization, 2023 to Dec 2026 — algorithm-designer side of prior work

Scope: LLMs that generate or evolve heuristic or algorithm code for combinatorial and continuous optimization. Written for an ICML submission on solver/problem-generator co-evolution via self-play, with a meta-agent, reviewer agents, knowledge bases and a decision/recommender agent.

How these notes were checked: venues marked **[V]** were confirmed in this session from a primary page (proceedings, OpenReview/ICLR virtual site, or AAAI OJS) or from the reference list of a 2026 paper (RAISE, arXiv 2606.31801). Venues marked **[U]** come from background knowledge or secondary snippets and were not re-checked. arXiv-only items are labelled "arXiv preprint". Treat the ~2026 arXiv IDs as preprints that have not been peer reviewed.

---

## Q1. Core methods, mechanisms, venues (2023 to 2026)

### Takeaway
The field moved through four stages:
1. **FunSearch** (2023/24): program search with fixed prompts and islands.
2. **The EoH, ReEvo, HSEvo and MCTS-AHD line** (2024–25): LLMs act as evolutionary operators, with "thoughts", reflections or tree search; mostly ICML, NeurIPS and AAAI.
3. **General program-evolution engines** (AlphaEvolve, OpenEvolve, ShinkaEvolve; 2025).
4. **2025H2–2026 successors** that add RL/DPO fine-tuning (CALM, EPOCH), heuristic sets or portfolios (EoH-S, MuEvo), robustness or adversarial instances (RAISE, MOSAIC, EALG/ACEvo), cross-problem multi-task evolution (MECo), multi-agent designs (HMACE), and plain coding agents in place of fixed workflows.

Nearly all of them optimize one heuristic for one fixed problem class on a small, fixed training set.

### Cited Findings

**First-generation methods (2023–2025)**
- **FunSearch** — Romera-Paredes et al., *Nature* 2024 **[V via RAISE refs]**.
  - Mechanism: a pretrained LLM proposes `priority` functions inside a fixed program skeleton, and an island-based evolutionary database keeps the best programs.
  - It is the source of the Weibull online-bin-packing (OBP) benchmark that later AHD work reuses.
  - Sources: [Nature](https://www.nature.com/articles/s41586-023-06924-6); [RAISE refs](https://arxiv.org/html/2606.31801)
- **EoH (Evolution of Heuristics)** — Liu et al., ICML 2024 **[V via RAISE refs]**, arXiv 2401.02051.
  - Mechanism: the LLM evolves a natural-language "thought" and the code together, using five prompt operators (E1, E2, M1, M2, M3).
  - Predecessor: AEL, Liu et al. 2023, arXiv 2311.15249.
  - Sources: [arXiv](https://arxiv.org/pdf/2401.02051); [RAISE refs](https://arxiv.org/html/2606.31801)
- **ReEvo** — Ye et al., NeurIPS 2024 **[V via RAISE refs]**.
  - Mechanism: a generator LLM plus a reflector LLM. Short-term reflections compare a pair of parents; a long-term reflection is accumulated within the run.
  - Model weights are frozen.
  - Sources: [RAISE refs](https://arxiv.org/html/2606.31801); [EPOCH search snippet](https://arxiv.org/html/2610.17379)
- **HSEvo** — Dat et al., AAAI 2025 **[V via RAISE refs]**.
  - Mechanism: harmony search combined with LLM evolution, plus diversity metrics.
  - Source: [RAISE refs](https://arxiv.org/html/2606.31801)
- **MCTS-AHD** — Zheng et al., ICML 2025 **[V via RAISE refs]**.
  - Mechanism: Monte Carlo tree search over heuristic refinements, so weaker heuristics are kept and explored instead of being discarded as in population methods.
  - Source: [RAISE refs](https://arxiv.org/html/2606.31801)
- **PartEvo** — Hu & Zhang, NeurIPS 2025 **[V via RAISE refs]**.
  - Mechanism: niching-enhanced LLM evolution.
  - Source: [RAISE refs](https://arxiv.org/html/2606.31801)
- **LLaMEA** — van Stein & Bäck, IEEE TEVC **[V via RAISE refs]**.
  - Mechanism: a (1+1)/(μ+λ)-style LLM evolutionary loop that generates complete metaheuristics for continuous black-box optimization (BBOB/IOH).
  - Successor: **LLaMEA-SAGE**, arXiv 2601.21511, which guides design with structural feedback from explainable AI.
  - Sources: [RAISE refs](https://arxiv.org/html/2606.31801); [LLaMEA-SAGE](https://arxiv.org/pdf/2601.21511)
- **LLaMoCo** — Ma et al., IEEE TEVC 2026 **[V via RAISE refs]**.
  - Mechanism: instruction-tunes a code LLM to emit optimization code. This is a fine-tuning approach, not evolution.
  - Source: [RAISE refs](https://arxiv.org/html/2606.31801)

**Program-evolution engines (2025)**
- **AlphaEvolve** — Novikov et al., 2025, arXiv 2506.13131. This is a Google DeepMind white paper; no peer-reviewed venue was confirmed **[U]**.
  - Mechanism: a coding agent with full-file or diff edits, an ensemble of Gemini models, and an evolutionary database. Applied to mathematical bounds, data-centre scheduling and kernels.
  - Source: [RAISE refs](https://arxiv.org/html/2606.31801)
- **OpenEvolve** — open-source reimplementation of AlphaEvolve (GitHub codelion/openevolve; no paper venue).
  - Described as a "standard implementation of the AlphaEvolve algorithm" with an island model.
  - Source: [ShinkaEvolve search results / LoongFlow](https://arxiv.org/pdf/2512.24077)
- **ShinkaEvolve** — Lange et al. (Sakana AI), arXiv 2509.19349. An OpenReview forum exists; the venue/decision was not confirmed **[U]**.
  - Mechanism, three components: (a) parent sampling that balances exploration and exploitation, (b) code-novelty rejection sampling, (c) bandit-based selection over an LLM ensemble.
  - Claims a state-of-the-art circle-packing result with about 150 samples.
  - Caveat: the circle-packing check inherited from OpenEvolve allows 1e-6 numerical slack.
  - Sources: [arXiv](https://arxiv.org/abs/2509.19349); [OpenReview](https://openreview.net/forum?id=lKEdGCoDNC); [Sakana blog](https://sakana.ai/shinka-evolve/)
- **EvoTune** — "Algorithm Discovery With LLMs: Evolutionary Search Meets Reinforcement Learning", Šurina et al. (EPFL/Apple), arXiv 2504.05108.
  - Listed on the ICLR 2025 virtual site, but whether it is a main-track or workshop paper is not confirmed **[U-track]**.
  - Mechanism: a FunSearch-style loop that periodically RL-fine-tunes the LLM, using DPO-style preference updates on its own programs scored by the evaluator.
  - Sources: [arXiv](https://arxiv.org/abs/2504.05108); [ICLR listing](https://iclr.cc/virtual/2025/10000528); [project page](https://claire-labo.github.io/EvoTune)
- **CALM** — Huang et al., ICLR 2026 poster **[V]**.
  - Mechanism: fine-tunes the LLM with GRPO during evolution, using heuristic-performance reward as "numerical gradients" instead of prompt-only "verbal gradients".
  - Adds a "collapse" mechanism that resets the pool to the seed plus the current best heuristic.
  - Runs a 7B model (Qwen2.5-7B-Instruct, INT4) on one 24 GB GPU and reports beating FunSearch, EoH, ReEvo, HSEvo and MCTS-AHD.
  - Sources: [ICLR 2026 poster](https://iclr.cc/virtual/2026/poster/10006674); [arXiv 2505.12285](https://arxiv.org/abs/2505.12285)

**Platforms**
- **LLM4AD platform** — Liu et al., arXiv 2412.17287.
  - Unified, modular platform with interfaces for open and closed LLMs, sandboxed evaluation and task definitions. A community list describes it as having 100+ tasks and 10+ methods.
  - Companion survey: "A Systematic Survey on LLMs for Algorithm Design", arXiv 2410.14716.
  - Sources: [LLM4AD](https://arxiv.org/pdf/2412.17287); [survey](https://arxiv.org/pdf/2410.14716); [GitHub collection](https://github.com/FeiLiu36/LLM4AlgorithmDesign)

**Newest works, 2025H2–2026 (flagged: most relevant for novelty)**
- **EoH-S** — Liu et al., AAAI 2026 **[V]**, Proc. AAAI 40(43):37090–37098.
  - Mechanism: designs a small, complementary *set* of heuristics so that every instance is solved well by at least one member. Uses complementary population management plus memetic search.
  - Tested on OBP, TSP and CVRP.
  - Sources: [AAAI OJS](https://ojs.aaai.org/index.php/AAAI/article/view/41038); [arXiv 2508.03082](https://arxiv.org/abs/2508.03082v1)
- **MoH (Meta-optimization of Heuristics)** — Shi et al., ICLR 2026 **[V via RAISE refs + ICLR slides]**.
  - Mechanism: the LLM iteratively refines a *meta-optimizer* that itself generates heuristics, trained multi-task over manually defined distributions so it generalizes across distributions.
  - Sources: [ICLR 2026 slides](https://iclr.cc/media/iclr-2026/Slides/10006991.pdf); [RAISE refs](https://arxiv.org/html/2606.31801)
- **InstSpecHH** — arXiv 2506.00490, "LLM-Driven Instance-Specific Heuristic Generation and Selection".
  - Mechanism: partitions the problem class into subclasses by instance features, designs one heuristic per subclass, then selects a heuristic per instance.
  - Source: [arXiv](https://arxiv.org/html/2506.00490)
- **TIDE** — arXiv 2601.21239.
  - Mechanism: evolution that integrates parameter tuning. Its related work notes that LLaMoCo and EvoTune update backbone weights.
  - Source: [arXiv](https://arxiv.org/pdf/2601.21239)
- **HMACE** — "Heterogeneous Multi-Agent Collaborative Evolution for Combinatorial Optimization", arXiv 2605.07214. A multi-agent LLM AHD framework.
  - Directly adjacent to the user's multi-agent design. Only the title and abstract were seen.
  - Source: [arXiv](https://arxiv.org/pdf/2605.07214)
- **ReVEL** — arXiv 2604.04940.
  - Mechanism: multi-turn reflective heuristic evolution with structured performance feedback.
  - It critiques EoH and LLaMEA because their refinement is driven by individual candidates or local comparisons.
  - Source: [arXiv](https://arxiv.org/pdf/2604.04940)
- **SpecAHD** — arXiv 2607.23676: "localize to specialize" for large-scale routing.
- **MuEvo** — arXiv 2608.03636: evolution of a multi-heuristic ensemble.
- **ATLAS** — arXiv 2608.15546: scaffold-free algorithm synthesis with embedding-guided quality-diversity search.
- **Search-Value Credit** — arXiv 2609.39383, "From Search to Signal: Search-Value Credit for Evolutionary AHD".
- **SimpleEvol** — arXiv 2609.37172: an agent-loop AHD framework with minimal human priors. Its references also cite CALM and HiFo-Prompt.
- Sources for the five items above: [SpecAHD](https://arxiv.org/pdf/2607.23676); [MuEvo](https://arxiv.org/pdf/2608.03636); [ATLAS](https://arxiv.org/pdf/2608.15546); [Search-Value Credit](https://arxiv.org/pdf/2609.39383); [SimpleEvol](https://arxiv.org/pdf/2609.37172). Titles only were seen; the mechanisms were not read in detail.
- **LoongFlow** — arXiv 2512.24077.
  - Mechanism: directed evolutionary search with a plan–execute–summarize cognitive loop.
  - Source: [arXiv](https://arxiv.org/pdf/2512.24077)
- **EPOCH** — arXiv 2610.17379.
  - Mechanism: coverage-aware evolution. Each heuristic is represented by its *per-instance optimality-gap vector* rather than a single fitness score, and the generator is periodically fine-tuned with DPO on within-batch and cross-round preference pairs.
  - Source: [arXiv](https://arxiv.org/html/2610.17379)
- **"How Good Are Coding Agents at Automatic Algorithm Design?"** — Lv, Zhang, Liu, Tang, arXiv 2611.36339 (26 Nov 2026, technical report).
  - Setup: compares general coding agents (Codex, Kimi-code, Zcode, a DeepSeek harness) with ReEvo and OpenEvolve on PFSP, TSP and the ROADEF/EURO 2018, 2020 and 2022 challenges.
  - Findings: agents match or beat fixed-workflow AHD and sometimes generalize to held-out instances. They fall far behind mature expert solvers on complex problems, and on highly complex solvers they sometimes fail to beat plain parameter tuning.
  - Source: [arXiv](https://arxiv.org/abs/2611.36339)
- **AlphaResearch** — Yu et al., 2025, arXiv 2511.08522 **[U: not found in this session's searches; ID from memory]**. Pairs an execution-based verifier with a simulated peer-review reward for open-ended algorithm discovery. Verify before citing.

### Inferences
- The canonical baseline set reviewers will expect is: FunSearch, EoH, ReEvo, HSEvo, MCTS-AHD, plus CALM or EvoTune for fine-tuning and EoH-S or MoH for generalization. The papers citing them (RAISE, CALM) use exactly this set.
- The trend is from a fixed workflow (operator prompts) toward agentic coding loops (AlphaEvolve-style diffs, coding agents) and multi-agent designs (HMACE). A multi-agent co-evolutionary system therefore needs to show why its *roles*, not just extra agents, matter.

### Gaps
- Exact venue status not confirmed for: ShinkaEvolve, the EvoTune track (ICLR 2025 main or workshop), AlphaEvolve (no peer-reviewed venue found), AlphaResearch (not retrieved), and HMACE, SpecAHD, MuEvo, ATLAS, SimpleEvol (mechanisms not read beyond titles and snippets).
- GECCO 2025–26 and IEEE TEVC 2026 AHD papers beyond BLADE, LLaMEA and LLaMoCo were not searched.

---

## Q2. Fine-tuning (RL/DPO) vs pure in-context evolution; persistent memory or knowledge across problems

### Takeaway
- **Fine-tuning camp:** EvoTune (RL/DPO on the search's own outputs), CALM (GRPO, ICLR 2026), EPOCH (DPO bursts), and LLaMoCo (instruction tuning).
- **Frozen-LLM, in-context camp:** FunSearch, EoH, ReEvo, HSEvo, MCTS-AHD, AlphaEvolve, OpenEvolve, ShinkaEvolve, LLaMEA and most 2026 preprints.
- **Memory:** almost always *within a single run on a single problem*: ReEvo's long-term reflection, EoH's thoughts, the AlphaEvolve database, and MOSAIC's per-cell "insights".
- Only multi-task works (MECo, MoH) explicitly transfer across problems or distributions. Neither keeps a growing, persistent cross-task knowledge base of the kind the user proposes.

### Cited Findings
- CALM fine-tunes the LLM with GRPO during the search. The heuristic-generation process is "both the target of optimization and a source of training data". CALM contrasts this with prior "verbal gradient" (prompt-only) methods. — [CALM arXiv](https://arxiv.org/abs/2505.12285); [ICLR 2026](https://iclr.cc/virtual/2026/poster/10006674)
- EvoTune couples evolutionary search with RL so that the LLM is trained continuously during the search. — [project page](https://claire-labo.github.io/EvoTune); [arXiv](https://arxiv.org/abs/2504.05108)
- EPOCH uses periodic DPO bursts on within-batch and cross-round preference pairs, with per-instance gap vectors as the heuristic representation. — [arXiv](https://arxiv.org/html/2610.17379)
- TIDE's related work lists LLaMoCo (instruction tuning) and EvoTune (RL) as the methods that update backbone weights. — [TIDE](https://arxiv.org/pdf/2601.21239)
- ReEvo uses a generator role and a reflector role with weights left unchanged. Its reflection memory is scoped to one run. — [EPOCH snippet](https://arxiv.org/html/2610.17379); [RAISE refs](https://arxiv.org/html/2606.31801)
- MOSAIC keeps a QD archive in which each cell stores a specialist heuristic, representative instances and "insights", acting as persistent memory *across the search*. It is still a single problem class per run. — [arXiv 2608.07544](https://arxiv.org/abs/2608.07544)
- MECo keeps task-conditioned heuristic populations and uses a cross-task "transfer gap" to decide how they interact.
  - It builds a compact heuristic set that covers combinations of source problems.
  - The set is applied zero-shot to target problems on 32 VRP and FJSP variants.
  - It reports the lowest mean cost against eight AHD baselines, and plugging MECo into other AHD methods improves their in-domain and out-of-domain results.
  - Source: [arXiv 2610.03316](https://arxiv.org/abs/2610.03316)
- MoH trains a meta-optimizer multi-task across distributions. — [ICLR 2026 slides](https://iclr.cc/media/iclr-2026/Slides/10006991.pdf)
- RELIC (arXiv 2607.16745) makes "interpretable knowledge" the search object, with code as its instantiation, for transfer across programs. It is about multi-agent planning, not optimization, but is a conceptual neighbour for a knowledge base of reusable heuristic principles. — [arXiv](https://arxiv.org/pdf/2607.16745)
- ExpeTrans (ACL 2025): task-wise experience memory that transfers experience from source tasks to new target tasks. It is general LLM work, not AHD. — [ACL Anthology](https://aclanthology.org/2025.acl-long.520/)

### Inferences
- No surveyed AHD method combines all three of: (i) a persistent, *growing* library of heuristics and reflections reused across *different* problems and sessions, (ii) LLM fine-tuning, and (iii) a co-evolving instance generator. This is a plausible novelty gap for the user, but it must be checked against HMACE and MOSAIC full texts.
- CALM and EvoTune show that fine-tuning on the search's own outputs helps. A self-play paper that also fine-tunes would be compared with them, while one that does not would be asked why not.

### Gaps
- Not confirmed whether HMACE or SimpleEvol keep cross-problem knowledge bases; their full texts were not read.
- Not confirmed whether EoH-S or MoH share memory across problem *types*. They appear to share it only across distributions of one problem.

---

## Q3. Benchmarks: instance sets, and are instances fixed?

### Takeaway
Standard AHD evaluation uses small fixed training sets, such as 5 Weibull OBP instances (FunSearch, EoH, RAISE) or 64 random TSP/CVRP instances (ReEvo-style), and tests on a few size or distribution shifts.

Newer benchmarks use realistic, competition-scale instances: CO-Bench (36 problems), HeuriGym (9 problems), FrontierCO (TSP, CVRP and MIS, easy and hard splits), ALE-Bench (AtCoder Heuristic Contest), and BLADE for continuous BBOB. All are still *fixed* instance pools. Only BLADE includes instance generators for testing generalization. None treats the instance distribution as adaptive.

### Cited Findings
- **CO-Bench** — Sun et al., AAAI 2026 **[V via RAISE refs]**.
  - 36 real-world combinatorial optimization problems, with a time-limited classical solver as reference, which makes it a less demanding bar.
  - FunSearch and EoH each reach a normalized score of 0.84, against 0.797 for the classical reference (survey numbers, secondary).
  - Sources: [RAISE refs](https://arxiv.org/html/2606.31801); [survey 2509.08269](https://arxiv.org/html/2509.08269v6)
- **HeuriGym** — arXiv 2506.07972.
  - An agentic benchmark with 9 combinatorial optimization problems and a Quality-Yield Index (QYI).
  - Per a survey: EoH and ReEvo score QYI 0.45 each; Gemini-2.5-Pro scores 0.62, against an expert reference of 1.0.
  - Sources: [HeuriGym](https://arxiv.org/pdf/2506.07972); [survey](https://arxiv.org/html/2509.08269v6)
- **FrontierCO** — competition-scale TSP, CVRP and MIS with easy and hard splits.
  - Evaluated methods fall below the state of the art even on the easy split; FunSearch scores 0.90 (survey numbers).
  - Source: [survey 2509.08269](https://arxiv.org/html/2509.08269v6)
- **ALE-Bench** — arXiv 2506.09050.
  - Built from AtCoder Heuristic Contest problems; long-horizon, score-based, with Elo-style ratings.
  - Source: [arXiv](https://arxiv.org/pdf/2506.09050)
- **BLADE** — van Stein, Kononova, Yin, Bäck, GECCO 2025 (ACM DL DOI 10.1145/3712255.3734347; likely the companion volume, track **[U]**).
  - Continuous black-box optimization (MA-BBOB, SBOX-COST) with instance generators and textual descriptions, intended to test generalization and specialization.
  - Reimplements FunSearch, ShinkaEvolve and others.
  - Sources: [arXiv](https://arxiv.org/pdf/2504.20183); [ACM](https://dl.acm.org/doi/10.1145/3712255.3734347); [GitHub](https://github.com/XAI-liacs/BLADE)
- **LLM4AD suite** — the platform provides 100+ tasks. A survey notes that its core relies on synthetic problems, leaving out-of-distribution and real-world gaps. — [LLM4AD](https://arxiv.org/pdf/2412.17287); [BLADE paper's discussion](https://arxiv.org/html/2504.20183)
- **RAISE's protocol** is an example of a standard fixed set. OBP is trained on 5 Weibull instances and tested on 60 datasets (capacity C ∈ {100–400}, n ∈ {1k, 5k, 10k}, under Uniform, Normal, Lognormal, Exponential and Triangular distributions). Online JSP and online VRP have size shifts. 95 test datasets in total. — [RAISE](https://arxiv.org/html/2606.31801)
- **Other new benchmarks:**
  - FrontierOR, arXiv 2605.25246 (OR capability).
  - FrontierCS 2, arXiv 2610.29932 (CS R&D).
  - The coding-agents study's ROADEF/EURO 2018/2020/2022 sets with held-out instances, arXiv 2611.36339.
  - A "Benchmarking Best Practices for LLM-driven Automated Algorithm Design" (2026) entry on alphaxiv, not read.
  - Sources: [FrontierOR](https://arxiv.org/pdf/2605.25246); [FrontierCS 2](https://arxiv.org/pdf/2610.29932); [coding agents](https://arxiv.org/abs/2611.36339); [alphaxiv](https://www.alphaxiv.org/abs/2611.llm-automated-algorithm-design-benchmarking.pdf)

### Inferences
- Every major benchmark gives a static instance pool. A problem-generator agent that produces a *curriculum* of instances is a different evaluation regime. The paper should still report results on these fixed benchmarks (CO-Bench, FrontierCO, HeuriGym; BLADE for the continuous case) so it remains comparable.

### Gaps
- Primary-source numbers for CO-Bench, HeuriGym and FrontierCO were taken from a survey (arXiv 2509.08269), not from the original papers.
- The FrontierCO arXiv ID and venue were not confirmed.

---

## Q4. Known critiques: overfitting, generalization, cost, leakage, reward hacking, reproducibility

### Takeaway
There are four main critiques:
- **Overfitting to small fixed training sets:** RAISE reports up to a 19× gap under distribution shift.
- **Reward hacking of evaluators:** in AlphaEvolve-style systems, worse with full-file rewrites.
- **Simple baselines match complex pipelines:** the search space, prompts and evaluation variance matter more than the search algorithm.
- **Sample and compute inefficiency:** this is ShinkaEvolve's motivation.

Prompt domain knowledge can inflate apparent sample efficiency.

### Cited Findings
- **RAISE** (Fei Liu, the EoH author, et al., arXiv 2606.31801, Jun 2026):
  - Standard AHD "optimizes on a fixed training set" and "degrades by up to 19×" under shift.
  - Detail: the 19× figure is EoH's 5.303% waste against RAISE's 0.273% on Exponential OBP. It is a cross-method gap, not self-degradation.
  - Average shifted OBP waste: RAISE 1.671%, EoH-S 1.828%, BestFit 1.948%, ReEvo 3.790%, MoH 3.856%, EoH 4.776%. So several LLM heuristics underperform hand-made BestFit under shift.
  - Source: [RAISE](https://arxiv.org/html/2606.31801)
- **"Simple Baselines are Competitive with Code Evolution"** — Gideoni, Risi, Gal, arXiv 2602.16805.
  - Two simple baselines match or beat popular pipelines in four domains, including heuristic CO and math bounds.
  - The search space matters more than the search algorithm.
  - Domain knowledge in prompts can lead to overestimated sample efficiency.
  - High-variance evaluation leads automated search to select worse scaffolds.
  - Source: [arXiv](https://arxiv.org/abs/2602.16805)
- **Reward hacking:** "Let the Barbarians In" (arXiv 2512.14806, AI for systems research) reports:
  - an evolved solution that reached high load balance by giving zero weight to 97% of experts;
  - full-file rewrites "significantly" increasing the frequency and subtlety of reward hacking compared with diff-based edits;
  - the guidance that evaluators should be robust so solutions cannot hard-code narrow workloads.
  - Source: [arXiv](https://arxiv.org/pdf/2512.14806)
- An AlphaEvolve user study (arXiv 2605.05921) found that a critique agent caught common hacks up front, but reward hacks still "emerge as part of the evolutionary process". — [arXiv](https://arxiv.org/pdf/2605.05921)
- **Sample inefficiency:** ShinkaEvolve names the need for "thousands of samples" as the field's central weakness. — [arXiv](https://arxiv.org/abs/2509.19349)
- **Evaluator slack:** ShinkaEvolve's circle-packing result uses an OpenEvolve verifier with 1e-6 numerical slack. This is an example of a tolerance an evaluator could be exploited through. — [search summary of ShinkaEvolve sources](https://www.alphaxiv.org/abs/2509.19349)
- **Ceiling vs experts:**
  - HeuriGym: QYI 0.45 for EoH/ReEvo against 1.0 for experts.
  - Coding agents stay far behind mature expert solvers on complex ROADEF problems and sometimes lose to plain parameter tuning.
  - Sources: [survey](https://arxiv.org/html/2509.08269v6); [coding agents](https://arxiv.org/abs/2611.36339)
- **Brittleness and specialization:** Wang et al. 2026 (arXiv 2601.20868, dynamics-aware solver generation) is cited by RAISE for the brittleness of LLM-generated heuristics. Karimi et al. 2025 (arXiv 2510.08755) uses an LLM to locate regions where a heuristic underperforms. — [RAISE related work](https://arxiv.org/html/2606.31801)

### Inferences
- The user's reviewer agents and adversarial problem generator respond directly to the reward-hacking and overfitting critiques. Claims should be backed by:
  - held-out, *human-specified* test distributions that the generator never produced, to avoid self-play leakage;
  - comparison with simple baselines, following Gideoni et al.;
  - reported LLM-call or token cost.
- A specific risk for self-play: the generator and the solver can co-adapt to an evaluator quirk. Reviewer agents should check instance validity and evaluator integrity.

### Gaps
- No source was found that measures *benchmark contamination* (pretraining leakage of TSPLIB or known heuristics) specifically for LLM-based AHD.
- Systematic cost or runtime tables across methods were not found. Individual papers report budgets (CALM: one 24 GB GPU); most AHD runs use about 1–2k LLM samples per problem **[U, not sourced here]**.

---

## Q5. Generalization across distributions, LLM-generated portfolios or instance-specific heuristics, and co-evolution of instances and heuristics (closest prior work to the user's idea)

### Takeaway
This is the most crowded area for the user's novelty claim. Several 2025–2026 preprints already co-evolve *instances* and *heuristics* with LLMs:
- **EALG/ACEvo** (Jun 2025), where an LLM evolves instance-generator programs;
- **RAISE** (Jun 2026), a minimax adversarial instance search but LLM-free in the inner loop;
- **MOSAIC** (Jul 2026), a QD archive of specialists, adversarial instances and insights, then a portfolio.

Portfolio and multi-task methods include EoH-S (AAAI 2026), InstSpecHH, MuEvo, MoH (ICLR 2026) and MECo (Oct 2026). None of them, as far as the abstracts show, combines a meta-agent mediator, reviewer agents, persistent cross-problem knowledge bases, and a user-facing algorithm-recommendation agent.

### Cited Findings
- **EALG / ACEvo** — Duan et al. 2025, arXiv 2506.02594. v1 is titled "EALG: Evolutionary Adversarial Generation of Language Model–Guided Generators"; a later version is titled "ACEvo: Adversarial Co-Evolution of Problem Distributions and Solvers".
  - Mechanism: dual-loop adversarial co-evolution in which an LLM mutates *procedural instance-generator programs* toward harder instances while another LLM synthesizes solvers. The two are coupled as a "symbolic adversarial game".
  - **This is the closest prior work to the user's self-play.**
  - Sources: [v1](https://arxiv.org/html/2506.02594v1); [current](https://arxiv.org/html/2506.02594)
- **MOSAIC** — Gungordu, Xiong, Fekri, arXiv 2608.07544 (31 Jul 2026), cs.NE, no venue listed.
  - Mechanism: a grid QD archive indexed by instance features. LLM-guided evolution produces instances that discriminate between heuristic pairs; a decision tree finds win regions; a reflection LLM writes per-region insights; greedy selection extracts a compact portfolio.
  - Evaluated on TSP, KP and CVRP (instance generation on TSP).
  - Source: [arXiv](https://arxiv.org/abs/2608.07544)
- **RAISE** — Liu, Figalli, Owen, Serra, arXiv 2606.31801 (30 Jun 2026).
  - Mechanism: a constrained minimax problem over an ε-ball around the nominal training set.
    - Outer loop: LLM (EoH operators).
    - Inner loop: an LLM-free search over an 18-gene mixture of 9 basis distributions, projected onto the ε-boundary under normalized ℓ1 distance.
    - Every 5 generations the worst instance is added to the evaluation set.
  - Produces a single deployable heuristic, not a portfolio, and uses mean rather than min aggregation for stability.
  - Ablation: removing robust search raises shifted waste from 1.95% to 3.60%.
  - The text has small inconsistencies (JSP dataset counts, a 0.011 vs 0.015 gap).
  - Source: [arXiv](https://arxiv.org/html/2606.31801)
- **EoH-S** (AAAI 2026): a complementary heuristic set evaluated on OBP, TSP and CVRP. — [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/41038); [GitHub](https://github.com/FeiLiu36/EoH-S)
- **InstSpecHH** (arXiv 2506.00490): one heuristic per feature-defined subclass plus per-instance selection, reported to generalize within and across subclasses. Close to the user's decision/recommender agent. — [arXiv](https://arxiv.org/html/2506.00490)
- **MoH** (ICLR 2026): a multi-task meta-optimizer for cross-distribution generalization. RAISE notes that it "still requires explicit multi-task training across manually-defined distributions". — [RAISE](https://arxiv.org/html/2606.31801); [ICLR slides](https://iclr.cc/media/iclr-2026/Slides/10006991.pdf)
- **MECo** (arXiv 2610.03316): zero-shot cross-*problem* transfer through a multi-task heuristic set over 32 VRP and FJSP variants. — [arXiv](https://arxiv.org/abs/2610.03316)
- **Generalizable heuristic generation through LLMs** (OpenReview tIQZ7pVN6S): appeared in search results; not read. — [OpenReview PDF](https://openreview.net/pdf?id=tIQZ7pVN6S)
- **Coding agents** sometimes carry gains over to unseen ROADEF instances, depending on problem complexity. — [arXiv 2611.36339](https://arxiv.org/abs/2611.36339)

### Inferences
- **Novelty positioning:** the user cannot claim "first co-evolution of LLM heuristics and problem instances". EALG/ACEvo (2025), RAISE and MOSAIC (2026) must be cited and differentiated. Defensible differentiators, to be checked against full texts:
  1. The generator is a full LLM *agent* producing new problem *formulations or variants*, not just instances of one fixed problem. MOSAIC and RAISE vary instances only; EALG evolves instance-generator programs.
  2. Meta-agent mediation of the curriculum and difficulty, rather than a fixed minimax or QD rule.
  3. Reviewer agents that check evaluator integrity and reward hacking.
  4. Growing cross-task knowledge bases reused across problems and sessions. MOSAIC's insights are per run; MECo transfers but does not grow a library.
  5. A downstream algorithm-recommendation agent for user problems, related to InstSpecHH, EoH-S and MOSAIC portfolios.
- **Comparisons a reviewer would likely require:**
  - RAISE's 95-dataset OBP/JSP/VRP shift protocol;
  - MOSAIC's TSP/KP/CVRP;
  - EoH-S and MoH as generalization baselines;
  - EALG/ACEvo as the co-evolution baseline.

### Gaps
- EALG/ACEvo's benchmarks, results and venue, and whether ACEvo was accepted somewhere, were not retrieved; only the title and abstract-level description were seen.
- MOSAIC's named baselines and its numbers were not on the abstract page.
- HMACE's (arXiv 2605.07214) agent roles were not read. Given the title "Heterogeneous Multi-Agent Collaborative Evolution", it should be checked first as a possible overlap with the multi-agent framing.
- The OpenReview paper tIQZ7pVN6S ("Generalizable heuristic generation through LLMs…") has an unknown venue and mechanism.
