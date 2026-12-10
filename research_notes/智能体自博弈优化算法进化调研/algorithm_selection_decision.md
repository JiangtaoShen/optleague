# Algorithm Selection, Portfolios, LLM Algorithm Recommendation, and NL-to-Optimization: the decision-agent side

Scope: the user-facing "decision agent" in a solver/generator self-play system. It (i) picks or adapts an algorithm from an accumulated library for a user's problem, and (ii) benchmarks a user-supplied algorithm on self-play-generated problems.

Verification legend:
- **[V]**: venue or ID confirmed this session from a primary page (arXiv abs, PMLR, ICML, IJCAI, AAAI, or ACL Anthology).
- **[S]**: confirmed only from a search snippet or secondary listing.
- **[PK]**: bibliographic data from prior knowledge, with a canonical DOI or URL; not re-fetched this session.
- **[T]**: title-level lead only; the content was not read.
- **2025H2–2026** marks recent works (2025-07 to 2026-12).

## Q1. Classic per-instance algorithm selection, configuration, portfolios, hyper-heuristics, instance space analysis

### Takeaway
Classic algorithm selection (AS) follows Rice's (1976) four-space model: problem space, feature space, algorithm space and performance space. A selector maps hand-crafted instance features to an algorithm. SATzilla, AutoFolio and ASlib made this a standard empirical discipline. Algorithm configuration (ParamILS, SMAC, irace) handles the continuous or parametric version of the problem. Instance space analysis (ISA) adds the "footprint" view: where in feature space each algorithm is strong. ISA is also the natural tool for checking whether self-play-generated instances cover the regions where user problems fall. The decision agent can be framed as Rice's selector, with an LLM replacing the hand-crafted feature map and a growing, LLM-generated algorithm space.

### Cited Findings
- **Rice, J. R. (1976). "The Algorithm Selection Problem."** *Advances in Computers* 15:65–118. Defines the problem space P, feature space F, algorithm space A and performance space Y, and the selection mapping S: F→A. It is the canonical formalism for the decision agent. [PK] — [DOI](https://doi.org/10.1016/S0065-2458(08)60520-3)
- **Xu, Hutter, Hoos, Leyton-Brown (2008). "SATzilla: Portfolio-based Algorithm Selection for SAT."** *JAIR* 32:565–606. Uses empirical hardness models (per-solver runtime regression on instance features) plus pre-solvers and a backup solver. It won several SAT competitions and is the prototype per-instance portfolio. [PK] — [DOI](https://doi.org/10.1613/jair.2490)
- **Lindauer, Hoos, Hutter, Schaub (2015). "AutoFolio: An Automatically Configured Algorithm Selector."** *JAIR* 53:745–778. Applies algorithm configuration (SMAC) to the selector itself, choosing among selection approaches and hyperparameters per scenario. [PK] — [DOI](https://doi.org/10.1613/jair.4726)
- **Bischl et al. (2016). "ASlib: A Benchmark Library for Algorithm Selection."** *Artificial Intelligence* 237:41–58. Provides a standard format (features, runtimes, CV splits) across SAT, MaxSAT, QBF, ASP, CSP, MIP and other domains. Standard metrics are PAR10 and the closed gap between the single best solver (SBS) and the virtual best solver (VBS). [PK] — [DOI](https://doi.org/10.1016/j.artint.2016.04.003)
- **Kerschke, Hoos, Neumann, Trautmann (2019). "Automated Algorithm Selection: Survey and Perspectives."** *Evolutionary Computation* 27(1):3–45. The reference survey, covering discrete and continuous AS and per-set versus per-instance selection. [PK] — [DOI](https://doi.org/10.1162/evco_a_00242)
- **Kerschke & Trautmann (2019). "Automated Algorithm Selection on Continuous Black-Box Problems by Combining Exploratory Landscape Analysis and Machine Learning."** *Evolutionary Computation* 27(1):99–127. Builds ELA features to select a BBOB optimizer. [PK] — [DOI](https://doi.org/10.1162/evco_a_00236)
- In continuous BBO, ELA (exploratory landscape analysis) features are the usual selector input. Feature-based selectors can beat the SBS on BBOB, but evaluation is sensitive to cross-validation choices. — [Benchmarking Feature-based AS Systems for Black-box Numerical Optimization (arXiv 2109.08177)](https://arxiv.org/html/2109.08377v4) [S]
- The MA-BBOB paper (an affine-combination problem generator) reports that the basic scheme of predicting the best algorithm from landscape features does not give optimal results on its generated functions. Generated benchmarks expose selector brittleness. — [MA-BBOB, arXiv 2312.11083](https://arxiv.org/pdf/2312.11083) [S]
- **2026:** "On the Structural (Dis)Agreement of Landscape Representations in Black-Box Optimization" finds that no single representation fully captures algorithm performance. — [arXiv 2605.28121](https://arxiv.org/abs/2605.28121) [S]
- **Deep-learning AS (no hand-crafted features):** Loreggia, Malitsky, Samulowitz, Saraswat (2016), "Deep Learning for Algorithm Portfolios," AAAI. Renders an instance's text file as an image and feeds it to a CNN selector. It is the direct ancestor of 2026 text-embedding selectors. [PK] — [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/10170)
- Prager et al., "Black Box Algorithm Selection by Convolutional Neural Network" (CNN on sampled landscape images). — [arXiv 2001.01685](https://arxiv.org/pdf/2001.01685) [S]
- **2026:** CNN-driven AS from contour plots, evaluated on the BBOB-2009 protocol. It beats the SBS and is competitive with ELA baselines. — [arXiv 2605.20797](https://arxiv.org/pdf/2605.20797) [S]
- DoE2Vec learns landscape features with an autoencoder. — [arXiv 2304.01219](https://arxiv.org/pdf/2304.01219) [S]
- **Algorithm configuration:**
  - Hutter, Hoos, Leyton-Brown, Stützle (2009), "ParamILS," *JAIR* 36:267–306 (iterated local search in configuration space). [PK] — [DOI](https://doi.org/10.1613/jair.2861)
  - Hutter, Hoos, Leyton-Brown (2011), "SMAC: Sequential Model-Based Optimization for General Algorithm Configuration," LION 5 (random-forest surrogate with intensification). [PK] — [DOI](https://doi.org/10.1007/978-3-642-25566-3_40)
  - Lindauer et al. (2022), "SMAC3," *JMLR* 23(54). [PK] — [JMLR](https://jmlr.org/papers/v23/21-0888.html)
  - López-Ibáñez et al. (2016), "The irace package: Iterated racing for automatic algorithm configuration," *Operations Research Perspectives* 3:43–58 (racing with statistical elimination). [PK] — [DOI](https://doi.org/10.1016/j.orp.2016.09.002)
- **Portfolios:**
  - Huberman, Lukose, Hogg (1997), "An Economics Approach to Hard Computational Problems," *Science* 275:51–54. [PK] — [DOI](https://doi.org/10.1126/science.275.5296.51)
  - Gomes & Selman (2001), "Algorithm portfolios," *AIJ* 126:43–62. Shows that running complementary solvers in parallel or interleaved reduces risk. [PK] — [DOI](https://doi.org/10.1016/S0004-3702(00)00081-3)
- **Hyper-heuristics:** Burke et al. (2013), "Hyper-heuristics: a survey of the state of the art," *JORS* 64:1695–1724. Separates selection hyper-heuristics, which choose among low-level heuristics online, from generation hyper-heuristics, which build new heuristics (for example via GP). LLM-based automated heuristic design (AHD) is the modern generation hyper-heuristic. [PK] — [DOI](https://doi.org/10.1057/jors.2013.71)
- **Instance space analysis (algorithm footprints):**
  - Smith-Miles, Baatar, Wreford, Lewis (2014), "Towards objective measures of algorithm performance across instance space," *Computers & OR* 45:12–24. Projects instances to 2D and defines each algorithm's footprint. [PK] — [DOI](https://doi.org/10.1016/j.cor.2013.11.015)
  - Smith-Miles & Bowly (2015), "Generating new test instances by evolving in instance space," *Computers & OR* 63:102–113. Evolves instances to fill empty regions of instance space; a precursor of the problem-generator agent. [PK] — [DOI](https://doi.org/10.1016/j.cor.2015.04.022)
  - Smith-Miles & Muñoz (2023), "Instance Space Analysis for Algorithm Testing: Methodology and Software Tools," *ACM Computing Surveys* 55(12). Covers the MATILDA toolkit. [PK] — [DOI](https://doi.org/10.1145/3572895)

### Inferences
- The SBS–VBS gap and PAR10 / closed-gap metrics from ASlib are the natural, reviewer-recognized way to report decision-agent quality. Report "fraction of the SBS→VBS gap closed over the accumulated library" on held-out user problems.
- ISA footprints give a principled way to show that self-play-generated instances span the space where user problems lie, and to visualize which library entries own which regions.
- Smith-Miles & Bowly (2015) is an important prior for the generator agent: "evolve instances toward uncovered regions" predates LLM self-play by a decade and should be cited.

### Gaps
- Exact page numbers for some [PK] items were not re-verified this session.
- Kotthoff's AI Magazine survey (2014) and the AS deep-learning line after 2016 (for example graph neural network selectors for SAT and MIP) were not searched.

## Q2. LLM-era algorithm selection and recommendation, heuristic-library retrieval, and portfolios of LLM-generated heuristics

### Takeaway
The work splits into three strands, which have converged fast in 2025–2026:
1. **LLMs as representation learners for classic AS:** AS-LLM (IJCAI 2024) and ZeroFolio (2026) embed algorithm code or raw instance text.
2. **LLM agents that read an NL problem description and select or configure algorithms directly, with no performance history:** Agentic Optimization (Nov 2026) and BBOWP-Bench (2026).
3. **Libraries or portfolios of LLM-generated heuristics with retrieval or selection:** HeurAgenix, InstSpecHH, EoH-S (AAAI 2026), DASH, MOSAIC (2026), EPOCH, MuEvo.

MOSAIC is the closest prior to the user's design. It adversarially co-evolves instances and specialist heuristics into a quality-diversity archive, then extracts a complementary portfolio. A known weakness across this line is that portfolio quality is often reported with oracle per-instance selection. A real decision agent that replaces the oracle is therefore the gap the submission can fill.

### Cited Findings
**LLMs as AS representation learners**
- **Wu, Zhong, Wu, Jiang, Tan (2024). "Large Language Model-Enhanced Algorithm Selection: Towards Comprehensive Algorithm Representation" (AS-LLM).** IJCAI 2024; arXiv 2311.13184. [V]
  - The authors present it as the first use of LLMs in AS: a pretrained LLM extracts algorithm features from code text.
  - It has three modules: problem representation, algorithm representation (with feature selection), and similarity calculation.
  - It claims generalization to algorithms not seen in training, with a theoretical bound on model complexity. Code: wuxingyu-ai/AS-LLM.
  - Relevance: the decision agent's library grows with new LLM-generated algorithms, and algorithm-side embeddings let it score new entries without re-collecting a full performance matrix.
  - Links: [IJCAI](https://ijcai.org/proceedings/2024/579), [arXiv](https://arxiv.org/html/2311.13184v2), [GitHub](https://github.com/wuxingyu-ai/as-llm)
- **Wu et al. (2024). "Unlock the Power of Algorithm Features: A Generalization Analysis for Algorithm Selection."** arXiv 2405.11349. Provides generalization bounds for AS when algorithm features are used. Venue not confirmed this session (possibly ICML 2024) [S]. — [arXiv](https://arxiv.org/pdf/2405.11349)
- **2026 — Szeider, S. "Algorithm Selection with Zero Domain Knowledge via Text Embeddings" (ZeroFolio).** arXiv 2604.19753 (v1 2026-03-20; v3 2026-10-05). No venue. [V]
  - Treats each raw instance file as text, embeds it with a pretrained embedding model, and selects by inverse-distance weighted kNN, with line shuffling during serialization.
  - On 11 ASlib scenarios (SAT, MaxSAT, QBF, ASP, CSP, MIP, graph) it beats a random forest on hand-crafted features in 9/11 scenarios and a per-scenario-tuned random forest in 8/11. It comes close to AutoFolio on the three ICON-2015 scenarios without tuning.
  - Relevance: a strong, simple baseline the decision agent must beat. Embed the user problem, retrieve the nearest self-play problems, and vote over their best solvers.
  - Link: [arXiv](https://arxiv.org/abs/2604.19753)

**LLM agents that read the NL problem and select or configure**
- **2026 — Mashak & Schrum. "Agentic Optimization: LLM Agents Select and Configure Algorithms for Engineering Design."** arXiv 2611.31275 (2026-11-15). cs.NE; no venue. [V]
  - An LLM agent outside the optimization loop reads an NL problem description and selects, configures and launches multi-objective EAs using parametric knowledge only, with no performance history.
  - Tested on four engineering benchmarks plus a SARS-CoV-2 docking task, using HV and IGD+ with corrected statistical tests.
  - The GPT, DeepSeek and Qwen agents beat all baselines overall. Sometimes they win with the same algorithm as a baseline but a better configuration, so configuration matters as well as selection. Results depend strongly on the model.
  - Relevance: the closest direct competitor to the decision agent without a library. The submission's claim would be that library- and benchmark-grounded selection beats parametric-knowledge-only selection.
  - Link: [arXiv](https://arxiv.org/html/2611.31275v1)
- **2026 — BBOWP-Bench: "Evaluating LLMs on Black-Box Optimization Word Problems."** arXiv 2608.02612. [S]
  - The LLM must infer the search space and choose an optimizer from a fixed pool, given an NL task.
  - Choices shift with budget: one model's share of Bayesian-optimization picks falls from 56.5% (small budget) to 30.4% (large budget).
  - Link: [arXiv](https://arxiv.org/html/2608.02612)
- **2026 — "A Closer Look at Agentic BBO: Benchmarking LLM Agents for Black-Box Optimization."** arXiv 2610.12183. Benchmarks LLM agents on noiseless BBOB. [S] — [arXiv](https://arxiv.org/html/2610.12183v1)
- **2026 — "Select-then-Solve: Paradigm Routing as Inference-Time Optimization for LLM Agents."** arXiv 2604.06753. A per-task router over reasoning paradigms. It is the general-agent analogue of per-instance AS. [S] — [arXiv](https://arxiv.org/abs/2604.06753)
- No paper was found that tests an LLM as a landscape-feature-based selector on BBOB; this looks like a gap. — [search summary context: arXiv 2610.12183](https://arxiv.org/html/2610.12183v1) [S]

**Libraries of LLM-generated heuristics, with retrieval and selection**
- **Zhang, Liu, Lu, Wu, Liu, Ong, Tang. "LLM-Driven Instance-Specific Heuristic Generation and Selection" (InstSpecHH).** arXiv 2506.00490 (2025-05-31; v3 2026-03-16). No venue. [V]
  - Partitions the problem class into feature-based subclasses, generates an LLM+EA heuristic per subclass, and lets similar instances share a heuristic.
  - Evaluated on 4,500 OBPP subclasses and 365 CVRP subclasses, with average gap reductions of 6.06% (OBPP) and 0.66% (CVRP) over problem-specific methods.
  - Relevance: the explicit "instance features → which generated heuristic" mapping.
  - Link: [arXiv](https://arxiv.org/abs/2506.00490)
- **HeurAgenix: "Leveraging LLMs for Solving Complex Combinatorial Optimization Challenges."** arXiv 2506.15196 (2025). [S]
  - Two phases. In the library phase, an LLM contrasts seed and better solutions to evolve heuristics. In the solving phase, a selector (a fine-tuned LLM) picks a heuristic from the library at each step.
  - The claim that the fine-tuned 7B model reaches GPT-4o level comes only from a secondary summary and is unverified.
  - Links: [arXiv](https://arxiv.org/html/2506.15196v1), [secondary](https://lacuna.tiptreesystems.com/work/heuragenix-leveraging-llms-for-solving-complex-combinatorial-optimization/wrk_e352deb778bf3d194eb9ce844c87a4b2)
- **2026 — DASH: "Rethinking LLM-Driven Heuristic Design: Generating Efficient and Specialized Solvers via Dynamics-Aware Optimization."** arXiv 2601.20868. [S]
  - Its Profiled Library Retrieval archives specialized solvers during evolution and retrieves them for warm starts.
  - This keeps a lower gap under distribution shift and cuts LLM adaptation cost by about 90%.
  - Relevance: direct evidence that retrieving from an accumulated solver library beats re-generating from scratch.
  - Link: [arXiv](https://arxiv.org/html/2601.20868v2)
- **EXEMPLAR: "Efficient Heuristics Generation for Solving COPs Using LLMs."** arXiv 2505.12627; KDD '25 per snippet [S]. Uses RAG-like example selection from a knowledge base for heuristic generation. — [arXiv](https://arxiv.org/pdf/2505.12627)
- **EoH-S: "Evolution of Heuristic Set Using LLMs for Automated Heuristic Design"** (Liu et al.). AAAI 2026 (AAAI OJS). [V venue via OJS URL]
  - Evolves a small complementary set in which every instance is served well by at least one member. Uses greedy coverage-based survival and a complementary-aware search that combines dissimilar heuristics.
  - **Caveat:** the set is evaluated with oracle per-instance selection (best member chosen per test instance), so deployment needs a learned selector or running all members.
  - Links: [AAAI](https://ojs.aaai.org/index.php/AAAI/article/download/41038/44999), [GitHub](https://github.com/FeiLiu36/EoH-S), [oracle-selection critique](https://www.emergentmind.com/topics/evolution-of-heuristic-set-eoh-s)
- **2026 — MOSAIC: "Adversarial Co-evolution of Specialist Heuristics and Problem Instances for LLM-based Automated Heuristic Design"** (Gungordu, Xiong, Fekri). arXiv 2608.07544 (2026-07-31). No venue. [V]
  - Builds a quality-diversity grid archive indexed by structural instance features; each cell stores a specialist heuristic, representative instances and "insights".
  - Instances evolve to expose heuristic weaknesses, and heuristics evolve to cover them.
  - Discriminative instance generation separates heuristic pairs, and a decision tree finds the feature regions where each wins.
  - A greedy portfolio is extracted from the archive.
  - It claims to beat state-of-the-art LLM-AHD methods across COPs, sizes and backbones; no numbers in the abstract.
  - **This is the closest prior art to the user's solver/generator co-evolution plus decision step and must be cited and contrasted.**
  - Link: [arXiv](https://arxiv.org/html/2608.07544)
- **2026 — EPOCH: "Coverage-Aware Evolution with Experiential Preference Optimization for LLM-based AHD."** arXiv 2610.17379. Tracks per-instance gaps to optimize coverage rather than average fitness; builds on EoH-S. [S] — [arXiv](https://arxiv.org/pdf/2610.17379)
- **2026 — MuEvo: "LLM-Driven Evolution of Multi-Heuristic Ensemble."** arXiv 2608.03636. [T] — [arXiv](https://arxiv.org/pdf/2608.03636)
- **2026 (Dec) — "Self-Validating Heuristics: Reliable Delivery under Distribution Shift in LM-Driven Online Heuristic Design."** arXiv 2612.01959. Relevant to a decision agent that must deliver safely on shifted user problems. [T] — [arXiv](https://arxiv.org/html/2612.01959)
- **2026 — OptGraph: "LLMs Enhanced Evolutionary Optimization via Graph Retrieval-Augmented Generation."** arXiv 2607.27918. [T] — [arXiv](https://arxiv.org/pdf/2607.27918)
- **HeuriGym: "An Agentic Benchmark for LLM-Crafted Heuristics"** (Chen et al., Cornell, 2025; arXiv 2506.07972). Nine COPs. [S] — [PDF](https://www.cs.cornell.edu/gomes/pdf/2025_chen_arxiv_heurigym.pdf)

### Inferences
- **Novelty angle:** EoH-S and MOSAIC produce portfolios but rely on oracle or greedy best-of-set evaluation. A learned or LLM decision agent that selects without oracle access, measured as the fraction of the oracle/VBS gap closed, is a concrete differentiator.
- **Required baselines for the decision agent:**
  1. SBS from the library.
  2. ZeroFolio-style embedding kNN.
  3. AS-LLM-style learned selector.
  4. Parametric-only LLM selection (Agentic Optimization style).
  5. Oracle/VBS as the upper bound.
- DASH's roughly 90% cost reduction is the best citable evidence that "retrieve and adapt from the library" is cheaper than "generate fresh". It supports adapting rather than re-evolving in the decision agent.

### Gaps
- No numerical results were retrieved for MOSAIC, EPOCH, MuEvo or HeurAgenix.
- The HeurAgenix venue was not verified.
- The "MILP-Solve-Free Selection of LLM-Generated MILP Programs" paper (seen in a reference list near arXiv 2602.03318) could not be confirmed; only the title was seen.
- No 2025–2026 survey dedicated to "LLM for algorithm selection" was found. The wuxingyu-ai/LLM4EC list is a useful index ([GitHub](https://github.com/wuxingyu-ai/LLM4EC)).

## Q3. NL-to-optimization modeling agents (formulate, choose solver, solve)

### Takeaway
The NL4Opt → OptiMUS → Chain-of-Experts → ORLM → LLMOPT → OptiBench/OptMATH → Autoformulation lineage mostly targets formulation correctness (LP/MILP into solver code, with Gurobi or COPT fixed). Solver or algorithm choice is usually implicit. 2026 work moves toward:
- skill or experience libraries indexed by problem archetype (OptSkills, Findings EMNLP 2026; ArchOR, Oct 2026);
- solver-in-the-loop interaction (PEARL);
- formulation improvement (Voboril & Szeider);
- verification of generated models (ORSMT, SemOPT, falsification test batteries);
- efficiency of the chosen formulation ("Right Answers, Costly Models").

OptSkills and ArchOR are the most direct LLM analogues of "retrieve from an accumulated library and adapt". They report an incrementally growing skill library.

### Cited Findings
**Core lineage**
- **NL4Opt (Ramamonjison et al.).** NeurIPS 2022 Competition Track (PMLR 220); arXiv 2303.08233. Two subtasks: entity recognition and NL→LP formulation. [PK] — [arXiv](https://arxiv.org/abs/2303.08233)
- **OptiMUS (AhmadiTeshnizi, Gao, Udell).** ICML 2024 (41st ICML, Vienna). A modular LLM agent that formulates and solves MILPs from NL, with the NLP4LP dataset. [S] (venue confirmed via reference listing). OptiMUS-0.3 (arXiv 2407.19633) scales the approach to long, large problems. — [arXiv 2407.19633](https://arxiv.org/pdf/2407.19633)
- **Chain-of-Experts (Xiao et al.).** ICLR 2024. Multi-agent "experts" (modeling, programming, reviewing) coordinated by a conductor, with the ComplexOR dataset. [PK] — [OpenReview](https://openreview.net/forum?id=HobyL1B9CZ)
- **ORLM (Huang / Tang et al.).** arXiv 2405.17743. Semi-automated synthesis of NL–formulation–code triples (OR-Instruct) and fine-tuned open models, with the IndustryOR benchmark. Its journal venue (reportedly INFORMS *Operations Research*, 2025) was **not confirmed** this session. — [arXiv](https://arxiv.org/abs/2405.17743); synthesis description cited in [AutoOR, ICML 2026](https://icml.cc/virtual/2026/78174) [S]
- **LLMOPT (Jiang et al.).** ICLR 2025 [V via the arXiv PDF header]. A five-element formulation, multi-instruction SFT plus KTO alignment, and self-correction. — [arXiv 2410.13213](https://arxiv.org/pdf/2410.13213)
- **OptiBench / ReSocratic (Yang et al.).** ICLR 2025; arXiv 2407.09887. A benchmark with nonlinear and tabular problems, plus reverse (solution→question) data synthesis. [PK] — [arXiv](https://arxiv.org/abs/2407.09887)
- **OptMATH (Lu et al.).** arXiv 2502.11102. Bidirectional data synthesis: generate instances from seeded problem generators, back-translate to NL, and filter by rejection. Cited as ICML 2025 in one reference list [S]. — [arXiv](https://arxiv.org/pdf/2502.11102)
  - Relevance: OptMATH's "generator → NL → verify" loop is a data-side analogue of the user's problem-generator agent.
- **MAMO (Huang et al.).** arXiv 2405.13144. A benchmark (EasyLP / ComplexLP / ODE) that checks solver outputs. Venue unverified [PK]. — [arXiv](https://arxiv.org/abs/2405.13144)
- **Autoformulation (Astorga, Liu, Xiao, van der Schaar).** "Autoformulation of Mathematical Optimization Models Using LLMs," ICML 2025, PMLR 267:1864–1886 [V]. Uses LLM-guided MCTS over formulation hypotheses, addressing hypothesis-space size, search under uncertainty and correctness checking. — [PMLR](https://proceedings.mlr.press/v267/astorga25a.html), [ICML](https://icml.cc/virtual/2025/poster/46554)
- **OR-LLM-Agent (Zhang & Luo).** arXiv 2503.10009. An agent that splits OR tasks into modeling, code and debugging. No venue found [S]. — [arXiv](https://arxiv.org/abs/2503.10009)
- **OptimAI.** "Optimization from Natural Language Using LLM-Powered AI Agents," arXiv 2504.16918. Roles are formulator, planner, coder and code-critic. The planner proposes multiple solution strategies and selects among them (UCB-style plan switching per prior knowledge; not re-read). [S] — [arXiv](https://arxiv.org/pdf/2504.16918)
  - Relevance: an explicit "choose the solving strategy" step inside an NL pipeline.
- **OptiTree.** NeurIPS 2025 (cited as such in a reference list). Tree-search problem decomposition for modeling. [S/T] — referenced in [awesome-fm4co](https://github.com/ai4co/awesome-fm4co)

**Skill and experience libraries (2026)**
- **2026 — OptSkills: "Learning Generalizable Optimization Skills from Problem Archetypes via Cluster-Based Distillation."** arXiv 2605.29829; Findings of EMNLP 2026 (ACL Anthology 2026.findings-emnlp.394) [V-ish; the anthology URL exists, but sources differ on date].
  - Clusters problems into archetypes and distills workflow-level skills from successful and failed trajectories.
  - An LLM selector matches the problem against skill names and descriptions.
  - The library is refined or expanded incrementally on new problems to improve OOD generalization.
  - Relevance: the closest NL-optimization analogue of a decision agent over a growing knowledge base.
  - Links: [arXiv](https://arxiv.org/abs/2605.29829), [ACL Anthology](https://aclanthology.org/2026.findings-emnlp.394/), [GitHub](https://github.com/fujiwaranoM0kou/OptSkills)
- **2026 — ArchOR: "Structure-Aware Skill Retrieval and Arbitration for Optimization Modeling"** (Liu, Hou, Cao, Wang, Chen, Chen). arXiv 2610.41909 (2026-10-30). [V]
  - Motivation: NL agents are fragile under rewording and store instance-tied experience.
  - Adds CARL (low-rank prototype residual re-ranking of cached skills) and S³R (structural signatures ranked by weighted Jaccard, with semantic re-rank on the top-K).
  - A baseline-preserving arbitration rule decides when structural retrieval overrides the default selector.
  - With a DeepSeek-V4.1-Flash backbone and the OptSkills library it reaches 65.00% micro-avg Pass@1 on five benchmarks, +1.64 pp micro and +2.68 pp macro over OptSkills.
  - Relevance: shows that structure-based retrieval beats surface-NL retrieval for selecting from a library. The "arbitration" idea maps directly onto a decision agent deciding whether to trust retrieval.
  - Link: [arXiv](https://arxiv.org/abs/2610.41909)

**Other 2025H2–2026 work**
- **2026 — "Improving Constraint Models with LLM Agents"** (Voboril & Szeider). arXiv 2608.08127. The agent proposes reformulations of a constraint model and checks them against the original. The reformulated models beat the originals on 21/27 instances. The authors frame this as complementary to AS and configuration, which leave the model unchanged. [S] — [arXiv](https://arxiv.org/pdf/2608.08127v1)
  - Relevance: "adapt" in "select/adapt" can mean reformulating the model, not only choosing a solver.
- **2026 title-level leads [T]:**
  - PEARL, solver-in-the-loop interactive NL optimization modeling ([arXiv 2607.18256](https://arxiv.org/pdf/2607.18256))
  - COOPA, a modular LLM agent architecture for OR ([arXiv 2606.27611](https://arxiv.org/pdf/2606.27611))
  - ORPilot, a production-oriented agentic LLM-for-OR tool ([arXiv 2605.02728](https://arxiv.org/pdf/2605.02728))
  - SemOPT, fixing semantic errors via reward-guided search ([arXiv 2609.37361](https://arxiv.org/pdf/2609.37361))
  - ORSMT, SMT-based verification and repair ([arXiv 2610.29145](https://arxiv.org/pdf/2610.29145))
  - falsification-based verification of LLM-generated models ([arXiv 2607.16646](https://arxiv.org/pdf/2607.16646))
  - "Right Answers, Costly Models: The Efficiency Gap in LLM-based Optimization Modeling" ([arXiv 2609.38884](https://arxiv.org/pdf/2609.38884))
  - "LLMs Can Design Near-Optimal OR Algorithms" ([arXiv 2608.27296](https://arxiv.org/pdf/2608.27296))
  - EvoOpt-LLM, evolving industrial optimization models ([arXiv 2602.01082](https://arxiv.org/pdf/2602.01082))
  - "Think in Strategies, Act with Tools," traceable agentic optimization for COPs ([arXiv 2610.14736](https://arxiv.org/pdf/2610.14736))
  - AutoOR, post-training LLMs to autoformalize OR problems, ICML 2026 ([ICML](https://icml.cc/virtual/2026/78174))
- **ORGEval** (arXiv 2510.27610): graph-theoretic evaluation of LLM optimization models, checking model equivalence without solving. [S] — [arXiv](https://arxiv.org/pdf/2510.27610)

### Inferences
- Most NL→Opt pipelines fix the solver (Gurobi, COPT, Pyomo). They do not pick among algorithms per instance and are scored on formulation accuracy, not solution quality per unit time. The user's decision agent sits on top of them: formulation is one step, algorithm choice from a co-evolved library is another.
- OptSkills and ArchOR give an evaluation template (Pass@1 across NL4Opt, MAMO, IndustryOR, OptiBench, OptMATH-style suites) and a library-retrieval baseline. Using these benchmarks as "user problems" lets the paper speak to the NL4Opt community.
- "Right Answers, Costly Models" suggests a metric angle: correct but inefficient formulations or solver choices. The decision agent can be scored on time-to-quality, not only correctness.

### Gaps
- The ORLM journal venue, MAMO venue, OR-LLM-Agent venue and Chain-of-Experts details were not verified this session (marked [PK] or [S]).
- No paper was found that combines NL formulation with per-instance choice among many heterogeneous algorithms (exact MILP versus metaheuristics versus LLM-generated heuristics) using learned performance models. This looks like an open niche for the submission. The search may not have been exhaustive.

## Q4. Test-time scaling and continual improvement: does performance on user problems improve as the library grows?

### Takeaway
There is qualitative and some quantitative evidence that accumulated libraries help:
- DASH reports about 90% lower adaptation cost from library warm starts.
- OptSkills and ArchOR use an incrementally expanded skill library for OOD generalization.
- General lifelong-agent work (KEEL, LifeMem, Agent Workflow Memory, ReasoningBank) shows the benefit and the failure modes: library bloat, stale entries and efficiency pressure that call for validation and pruning.

No paper was found that reports a clean scaling curve of "user-problem performance vs. library size" for an optimization decision agent. Such a curve would be a distinctive contribution.

### Cited Findings
- **DASH** (arXiv 2601.20868, 2026): library retrieval keeps a lower gap under distribution shift with about 90% lower LLM adaptation cost. [S] — [arXiv](https://arxiv.org/html/2601.20868v2)
- **OptSkills** (Findings EMNLP 2026): an initial library is then "incrementally improved on newly encountered problems" by refining or expanding skills, using new trajectories to improve OOD generalization. [S] — [arXiv](https://arxiv.org/html/2605.29829v1)
- **ArchOR** (arXiv 2610.41909, 2026): better retrieval over a fixed released library adds +1.64 / +2.68 pp. Retrieval quality, not just library size, drives gains. [V] — [arXiv](https://arxiv.org/abs/2610.41909)
- **"Lifelong Learning of LLM-based Agents: A Roadmap"** (arXiv 2501.07278, 2025): frames an agent that continually refines its knowledge base, and flags the need for storage and retrieval that scale as the base grows. [S] — [arXiv](https://arxiv.org/pdf/2501.07278)
- **2026 — KEEL: "Holding a Steady Course: Knowledge Evolution from Expertise and Lessons for Continual Agent Learning."** arXiv 2610.34043. Model weights stay frozen. The agent stores skills (from successes) and lessons (from failures), and each claim is confirmed, contradicted or retired as evidence builds up. The knowledge base is an evolving state, not an append-only store. [S] — [arXiv](https://arxiv.org/html/2610.34043)
- **2026 — LifeMem: "Enabling Lifelong Experience Reuse for LLM Agents."** arXiv 2609.12655. Cross-environment experience transfer. [S] — [arXiv](https://arxiv.org/pdf/2609.12655)
- **2026 — "Continual Learning Exam: Benchmarking Long-Horizon RSI and Experiential Learning in LLM Agents."** arXiv 2610.33956. Defines agent continual learning as updating persistent harness state (memories, skills) or weights from trajectories. [S] — [arXiv](https://arxiv.org/pdf/2610.33956)
- **2026 — "Scaling Teams or Scaling Time? Memory Enabled Lifelong Learning in LLM Multi-Agent Systems."** arXiv 2604.03295. Directly relevant to a multi-agent system with growing memory. [T] — [arXiv](https://arxiv.org/pdf/2604.03295)
- Memory-growth efficiency pressure (Agent Workflow Memory, ReasoningBank) motivates compression and pruning. [S, secondary summary] — [emergentmind topic page](https://www.emergentmind.com/topics/lifelong-learning-for-llm-based-agents)
- **MOSAIC** (2026): the archive grows by co-evolution, and the final portfolio is selected greedily, so the size–quality trade-off is handled by selection rather than by keeping everything. [V] — [arXiv](https://arxiv.org/html/2608.07544)

### Inferences
- **Suggested experiment:** plot decision-agent performance on a fixed held-out user set (closed SBS→VBS gap, or Pass@1 for NL tasks) against self-play rounds and library size. Run it with and without pruning or KEEL-style retirement. This answers "does it get better as it grows?", which current literature only implies.
- ArchOR's result implies that retrieval and selection quality is a separate axis from library growth. Ablate the selector at a fixed library size and vary the library size with a fixed selector.

### Gaps
- No published "library-size scaling law" for algorithm or heuristic libraries was found.
- Specific numbers for KEEL, LifeMem and the Continual Learning Exam were not retrieved.

## Q5. Generated benchmark suites for evaluating external, user-supplied algorithms (benchmark-as-a-service, dynamic and evolving benchmarks)

### Takeaway
Two traditions are relevant:
1. **Optimization:** instance generators and instance-space-guided generation (Smith-Miles & Bowly 2015; MA-BBOB) and benchmarking platforms (IOHprofiler / IOHexperimenter, ASlib-style scenario formats). These already evaluate arbitrary external algorithms on generated instances.
2. **LLM evaluation:** dynamic or contamination-resistant benchmarks (Dynabench 2021, DyVal, LiveCodeBench, LiveBench, Benchmark Self-Evolving at COLING 2025, FutureX at ICLR 2026, EvoProbe 2026).

The self-play generator fits both: it is an adaptive instance generator that keeps producing discriminative, uncontaminated problems. MOSAIC's "discriminative instance generation" is the closest optimization-side precedent for generating instances that separate algorithms. A 2026 study warns that "dynamic" benchmarks reduce contamination but do not eliminate it.

### Cited Findings
**Optimization-side generators and platforms**
- **MA-BBOB** (Vermetten et al.), arXiv 2312.11083: a BBO problem generator using affine combinations and shifts of BBOB functions, used to stress-test algorithms and selectors. [S] — [arXiv](https://arxiv.org/html/2312.11083)
- **Smith-Miles & Bowly (2015)** evolve instances into targeted regions of instance space, which gives diverse and discriminating test sets for any algorithm. [PK] — [DOI](https://doi.org/10.1016/j.cor.2015.04.022)
- **Instance space analysis / MATILDA** is an online tool where users upload algorithm performance and receive footprints, a "benchmark/analysis-as-a-service" precedent. [PK] — [DOI](https://doi.org/10.1145/3572895)
- **IOHprofiler / IOHexperimenter** (Doerr et al. 2018 arXiv 1810.05281; de Nobel et al., *ACM TELO* 2024): a modular platform for benchmarking arbitrary user-plugged iterative optimization heuristics. [PK] — [arXiv](https://arxiv.org/abs/1810.05281)
- **MOSAIC** (2026): an LLM evolutionary loop generates instances that separate pairs of heuristics, and a decision tree localizes the winning regions. The co-evolved instances reach higher feature-space coverage and discrimination than evolutionary instance-generation baselines. [V] — [arXiv](https://arxiv.org/html/2608.07544)
- **HeuriGym** (2025): an agentic benchmark for LLM-crafted heuristics on nine COPs, an external-algorithm evaluation harness for LLM heuristic designers. [S] — [PDF](https://www.cs.cornell.edu/gomes/pdf/2025_chen_arxiv_heurigym.pdf)

**LLM-side dynamic and evolving benchmarks**
- **Dynabench** (Kiela et al., NAACL 2021): human-and-model-in-the-loop adversarial dataset creation. [PK] — [ACL Anthology](https://aclanthology.org/2021.naacl-main.324/)
- **Benchmark Self-Evolving** (Wang et al., COLING 2025): "A Multi-Agent Framework for Dynamic LLM Evaluation." Multi-agent rewriting of existing instances into new variants (for example context or question perturbations) reduces contamination bias. [V via ACL Anthology URL] — [ACL Anthology](https://aclanthology.org/2025.coling-main.223.pdf)
- **LiveCodeBench** (Jain et al., ICLR 2025) and **LiveBench** (ICLR 2025) refresh their questions over time from recent contest or competition sources to resist contamination. [S] — [contamination survey repo](https://github.com/SeekingDream/Static-to-Dynamic-LLMEval)
- **DyVal** (Zhu et al., ICLR 2024) generates reasoning tasks from DAGs with controllable complexity. **ITD** rewrites leaked samples while keeping their complexity. [S] — [survey repo](https://github.com/SeekingDream/Static-to-Dynamic-LLMEval)
- **Survey:** "Recent advances in LLM benchmarks against data contamination: From static to dynamic evaluation." [S] — [GitHub](https://github.com/SeekingDream/Static-to-Dynamic-LLMEval)
- **2026 — FutureX** (ICLR 2026): a live benchmark of future-prediction tasks for LLM agents, contamination-free by construction. [S] — [ICLR proceedings](https://proceedings.iclr.cc/paper_files/paper/2026/file/21315abf210cef71317e887e9cda78b3-Paper-Conference.pdf)
- **2026 — EvoProbe: "Evaluation-Driven Benchmark Evolution for LLM Agents."** arXiv 2610.19433. [T] — [arXiv](https://arxiv.org/pdf/2610.19433)
- **2026 — "Does Capability Transfer to Subjective Behavior…? A Self-Evolving, Trust-by-Construction Evaluation Paradigm."** arXiv 2605.27914. [T] — [arXiv](https://arxiv.org/pdf/2605.27914)
- **2026 caution:** "Novel Claim or Déjà Vu? Rethinking 'Contamination-Free' Dynamic Evaluation…" (arXiv 2607.23514) finds that dynamic benchmarks reduce contamination but do not remove it; a non-trivial share of claims remained at risk. [S] — [arXiv](https://arxiv.org/html/2607.23514v1)
- **2026 — "Benchmark Contamination: A Taxonomy Organized by Defeated Mitigation."** arXiv 2608.29463. [T] — [arXiv](https://arxiv.org/pdf/2608.29463)
- **Dynamic code-reasoning benchmarking under contamination**, arXiv 2503.04149. [T] — [arXiv](https://arxiv.org/pdf/2503.04149)

### Inferences
- **Framing the "benchmark a user's algorithm" feature:**
  1. Problems are freshly generated by the generator agent, so they are contamination-resistant in the LiveCodeBench / Benchmark Self-Evolving sense.
  2. The problems are discriminative (MOSAIC-style), in that they separate algorithms rather than only being hard.
  3. The problems cover the instance space (ISA footprints).
- Report the user algorithm's footprint relative to the library's VBS, in IOHprofiler / ISA style.
- **Validity threats to address:** (a) the generator may be biased toward the solver agent's blind spots, which over-represents adversarial regions relative to real distributions; (b) generated problems can leak if the generator LLM memorized public benchmarks (the 2607.23514 caution).
- Suggested mitigations: report results on both the generated set and external standard suites (TSPLIB, CVRPLIB, ASlib, BBOB, NL4Opt/MAMO/IndustryOR), and give rank correlations between them as evidence that the generated benchmark is valid.

### Gaps
- No LLM-era "benchmark-as-a-service for optimization algorithms" paper (users submit code and an LLM-generated instance suite evaluates it) was found. This seems to be an open framing; the search may not have been exhaustive.
- Venues for LiveCodeBench and LiveBench (ICLR 2025) and Benchmark Self-Evolving come from snippets and URLs, not full pages.
- The EvoProbe content was not read.
