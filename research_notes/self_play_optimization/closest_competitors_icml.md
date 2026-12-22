# Closest Competitors (Novelty Threats) and ICML 2027 Submission Context
Idea under check: long-running multi-agent LLM system. A problem-generator agent and an algorithm-designer agent compete through self-play and never interact directly. A meta-agent mediator builds each side's inputs, reviewer agents audit every stage, each side has a growing knowledge base, and a decision agent recommends or benchmarks algorithms for users. Focus is heuristics for combinatorial and continuous optimization.

Research date: 2026-12-09. Verification status: entries marked [VERIFIED] were checked on the arXiv abstract page or the venue page during this session. Entries marked [SNIPPET] are known only from search-result snippets. Entries marked [PRIOR KNOWLEDGE] were not re-checked in this session.

## Q1. Which 2024–2026 works overlap most with the idea? (ranked threats)

### Takeaway
The core mechanism, LLM-driven adversarial co-evolution of heuristic programs and instance-generator programs, is already published. The strongest case is ASRO, a zero-sum game with PSRO-style strategy pools, accepted as an ICML 2026 poster. ACEvo/EALG (2025, Haoran Ye co-author) and MOSAIC (Jul 2026) also cover it. No work found combines all of the following: a mediator agent that builds both sides' inputs, reviewer/audit agents, per-side growing knowledge bases, operation over weeks or months, and a user-facing decision/benchmarking agent. Novelty must therefore be claimed at the system and long-horizon level, not at the level of co-evolving solvers and instances.

### Cited Findings

**HIGH-overlap threats**

1. **ASRO — "Game-Theoretic Co-Evolution for LLM-Based Heuristic Discovery"**
   - Authors: Xinyi Ke, Kai Li, Junliang Xing, Yifan Zhang, Jian Cheng (CASIA C2DL; Tsinghua).
   - arXiv: 2601.22896 (v1 30 Jan 2026, v2 9 Feb 2026). Venue: ICML 2026 poster, OpenReview id z9x30tqLUV. [VERIFIED] — [arXiv](https://arxiv.org/abs/2601.22896); [ICML 2026 poster](https://icml.cc/virtual/2026/poster/60545)
   - Shared with the idea:
     - Treats heuristic discovery as program-level co-evolution between a solver and an instance generator.
     - Models the interaction as a two-player zero-sum game.
     - Each side keeps a growing strategy pool, expanded by LLM best-response oracles against mixed opponent meta-strategies.
     - Frames the result as "an adaptive, self-generated curriculum". — [arXiv abs](https://arxiv.org/abs/2601.22896)
   - Further details:
     - Generators are executable programs that define stochastic instance distributions.
     - Payoff is the expected normalized gap, and meta-strategies come from an LP or multiplicative weights.
     - Convergence is tracked with exploitability and NashConv.
     - Problems are online bin packing, TSP, and CVRP. Baselines are EoH plus classical heuristics, with ablations including "EoH self-play" and a ReEvo-style oracle.
     - Backbones are DeepSeek-V3.2 and LLaMA-3-8B. T = 8 co-evolution iterations.
     - Stated limitations: approximate reference optima add noise, extra compute is traded for robustness, and the method has not been taken beyond CO. — [arXiv HTML v2](https://arxiv.org/html/2601.22896v2)
   - Missing relative to the idea:
     - No mediator agent that writes inputs. The meta-solver is a numerical Nash/LP mixer, not an LLM agent.
     - No reviewer/audit agents and no free-form knowledge base (notes, data). It keeps only strategy pools.
     - Short horizon (8 iterations), not weeks or months.
     - No user-facing decision or benchmarking agent, and no continuous optimization.
     - [VERIFIED from HTML; no KB, mediator, or reviewers described]
   - Threat level: **HIGHEST**. Reviewers will cite it immediately, so it must be a baseline or a clearly differentiated comparison.

2. **ACEvo — "Adversarial Co-Evolution of Problem Distributions and Solvers for Combinatorial Optimization"**
   - Earlier title (v1): "EALG: Evolutionary Adversarial Generation of Language Model–Guided Generators for Combinatorial Optimization".
   - Authors: Ruibo Duan, Yuxin Liu, Haoran Ye (ReEvo author), Xinyao Dong, Zhiqiang Xu, Chenglin Fan.
   - arXiv: 2506.02594 (v1 3 Jun 2025; v2 9 Aug 2026). No venue listed. [VERIFIED] — [arXiv](https://arxiv.org/abs/2506.02594); v1 title from [arXiv HTML v1](https://arxiv.org/html/2506.02594v1)
   - Shared with the idea:
     - A closed loop in which LLMs evolve both heuristic-solver programs and problem-generator programs.
     - The generator produces progressively harder instances while the solver adapts, giving an "automated adversarial curriculum".
     - Evaluated on TSP, OP, and CVRP. Generated instances give larger gaps than standard benchmarks, and the solvers do better under distribution shift.
     - Presented as a testbed for adversarial feedback and co-adaptation. — [arXiv](https://arxiv.org/abs/2506.02594)
     - The v1 snippet reports that its ACO solvers for the Orienteering Problem beat ReEvo heuristics on EALG's hard instances. — [arXiv HTML v1](https://arxiv.org/html/2506.02594v1)
   - Missing relative to the idea: no mediator agent, reviewer agents, persistent knowledge base, long-horizon operation, or user service.
   - Threat level: **HIGH**. It also establishes that the ReEvo group's network already works on this mechanism.

3. **MOSAIC — "Adversarial Co-evolution of Specialist Heuristics and Problem Instances for LLM-based Automated Heuristic Design"**
   - Authors: Oguzhan Gungordu, Siheng Xiong, Faramarz Fekri (Georgia Tech per author list; affiliation not checked).
   - arXiv: 2608.07544 (31 Jul 2026). No venue listed. [VERIFIED] — [arXiv](https://arxiv.org/abs/2608.07544)
   - Shared with the idea:
     - Instances and specialist heuristics co-evolve adversarially inside a Quality-Diversity archive indexed by instance features.
     - Each cell stores a heuristic, representative instances, and LLM-written insights, which together act as a persistent memory.
     - A reflection LLM contrasts heuristics and produces insights.
     - A decision tree maps feature regions to winning heuristics.
     - Greedy selection extracts a complementary portfolio.
     - The archive doubles as a co-evolved benchmark.
     - Evaluated on TSP, knapsack, and CVRP. — [arXiv](https://arxiv.org/abs/2608.07544)
   - Overlap with specific components:
     - The knowledge-base component (insight notes plus instances plus code per region).
     - A primitive form of the decision agent (portfolio plus feature-based selection).
     - A primitive form of the "self-play problem set as benchmark" component.
   - Missing relative to the idea: a mediator agent, reviewer/audit agents, an open-ended long-running deployment, users' own algorithms or frameworks as inputs, and continuous optimization.
   - Threat level: **HIGH**, and the closest match on the KB, portfolio, and benchmark components.

**MEDIUM-overlap threats (share the self-play/adversarial dynamic or the system architecture, but in a different domain or with only part of the loop)**

4. **Digital Red Queen (DRQ): Adversarial Program Evolution in Core War with LLMs**
   - Authors: Akarsh Kumar et al. (MIT, Sakana AI).
   - arXiv: 2601.03335 (6 Jan 2026). Code: github.com/SakanaAI/drq. [VERIFIED via search] — [arXiv](https://arxiv.org/abs/2601.03335); [Sakana](https://sakana.ai/drq/)
   - Shared with the idea:
     - LLM self-play program evolution with open-ended "Red Queen" dynamics.
     - Each round evolves a new program that must beat all previous ones.
     - Explicitly argues that static-objective LLM evolution misses adversarial dynamics.
     - Programs become more general, but diversity across runs falls (convergence pressure).
   - Missing relative to the idea: optimization problems (the domain is Core War warriors), the asymmetric generator/solver roles (it is symmetric), and the mediator, reviewers, KB, and users.
   - Use: "Red Queen" framing plus prior art showing that self-play LLM program evolution is published. It also warns about diversity collapse, a risk the idea faces.

5. **COvolve: Adversarial Co-Evolution of LLM-Generated Policies and Environments via Two-Player Zero-Sum Game**
   - Authors: Alkis Sygkounas, Rishi Hazra, Andreas Persson, Pedro Zuidberg Dos Martires, Amy Loutfi.
   - arXiv: 2603.28386 (30 Mar 2026). [VERIFIED via search] — [arXiv](https://arxiv.org/abs/2603.28386)
   - Shared with the idea:
     - LLM "Environment Designer" vs. "Policy Designer", both writing code.
     - Framed as zero-sum unsupervised environment design.
     - A mixed-strategy Nash meta-policy prevents forgetting.
   - Missing relative to the idea: the optimization domain (it covers driving, mazes, and navigation), plus the mediator, reviewers, KB, and decision agent.
   - Use: a second instance of the generator-vs-solver code-level zero-sum game outside CO.

6. **OPT-Zero — "Learning to Optimize through Solver-Grounded Self-Play"**
   - Authors: Xia Jiang, Yaoxin Wu, Chenyu Zhou, Mengzhu Xu, Wim P.M. Nuijten, Yingqian Zhang (TU/e group).
   - arXiv: 2609.34205 (28 Sep 2026). [VERIFIED] — [arXiv](https://arxiv.org/abs/2609.34205)
   - Shared with the idea:
     - A Proposer generates optimization problems, formulations, and solving code at rising difficulty.
     - A Solver formulates and solves them from natural language.
     - Both are trained alternately with RL using external-solver verification, in an auto-curriculum with zero external data.
   - Missing relative to the idea: heuristic algorithm design (it targets optimization modeling), an agentic or evolutionary loop over code archives (it updates weights via RL), and the mediator, reviewers, KB, and users.
   - Threat: medium. It occupies the "zero-data self-play for optimization" phrasing.

7. **CORAL: Towards Autonomous Multi-Agent Evolution for Open-Ended Discovery**
   - Authors: Ao Qu, …, Cathy Wu, Bryan Kian Hsiang Low, Jinhua Zhao, Paul Pu Liang (MIT and others).
   - arXiv: 2604.01658 (v1 2 Apr 2026; v3 2 Sep 2026). [VERIFIED] — [arXiv](https://arxiv.org/abs/2604.01658)
   - Shared with the idea:
     - Long-running multi-agent LLM evolution with shared persistent memory.
     - Isolated workspaces and "evaluator separation", which is close to the reviewer/audit idea.
     - Resource, session, and health management (heartbeats).
     - Targets mathematical, algorithmic, and systems optimization tasks, with SOTA on 10 tasks.
     - Uses four co-evolving agents on a kernel task.
   - Missing relative to the idea: the agents cooperate, with no adversarial or self-play dynamic and no problem generator. There is also no user decision agent.
   - Threat: the infrastructure claim ("long-running multi-agent with persistent memory") is already taken.

8. **AlgoEvo: Self-Evolving Agentic Search for Automated Algorithm Discovery**
   - Authors: Junhao Qiu, Qinglong Hu, Ji Cheng, Xialiang Tong, Liyong Lin, Qingfu Zhang (CityU / Huawei).
   - arXiv: 2609.15820 (14 Sep 2026; v2 27 Sep 2026). [VERIFIED] — [arXiv](https://arxiv.org/abs/2609.15820)
   - Shared with the idea:
     - An autonomous agent edits code using runtime feedback.
     - A "design skill hub" plus a hierarchical experience bank organizes trajectories into a task-level tree and consolidates cross-task skills, i.e. a knowledge-accumulating KB.
     - Reports SOTA on 6 benchmarks with as little as 7% of the evaluation budget.
   - Missing relative to the idea: instance generation, self-play, a mediator, reviewers, and user recommendation.
   - Threat: the "ever-growing knowledge base for an algorithm designer" component, from the Zhang Qingfu group.

9. **EoH-S: Evolution of Heuristic Set using LLMs for Automated Heuristic Design**
   - Authors: Fei Liu, Yilu Liu, Qingfu Zhang, Xialiang Tong, Mingxuan Yuan.
   - arXiv: 2508.03082. Venue: AAAI-26 (vol. 40 no. 43, pp. 37090–37098). [VERIFIED via search] — [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/41038); [arXiv](https://arxiv.org/abs/2508.03082v1)
   - Shared with the idea:
     - Designs a small complementary heuristic set so each instance is served well by at least one member.
     - Has theory: the objective is monotone and supermodular.
     - Evaluated on OBP, TSP, and CVRP.
   - Missing relative to the idea: generated instances (they are fixed) and the self-play, mediator, reviewers, and KB components.
   - Relevance: prior art for the "portfolio for decision agent" part, and an example of a theory hook that ICML reviewers like.

10. **InstSpecHH — "LLM-Driven Instance-Specific Heuristic Generation and Selection"**
    - arXiv: 2506.00490 (2025). [SNIPPET]
    - Partitions the problem class into subclasses by instance features, designs heuristics per subclass, and selects among them.
    - Overlaps with the decision agent (feature-to-heuristic selection). Lacks instance generation and self-play. — [arXiv](https://arxiv.org/abs/2506.00490)

11. **HeurAgenix: Leveraging LLMs for Solving Complex Combinatorial Optimization Challenges**
    - Microsoft Research Asia. arXiv: 2506.15196 (Jun 2025). Code: github.com/microsoft/HeurAgenix. [VERIFIED via search] — [arXiv](https://arxiv.org/abs/2506.15196v2)
    - Two stages: LLM heuristic evolution, then an adaptive selector (an LLM or a fine-tuned small model) that picks a heuristic per problem state.
    - Evaluated on TSP, CVRP, MKP, JSSP, and MaxCut.
    - Overlaps with the decision/selection agent. Lacks instance generation, self-play, and a KB.

12. **Co-FunSearch — "The Art of Being Difficult: Combining Human and AI Strengths to Find Adversarial Instances for Heuristics"**
    - Authors: Nikoleit, Anand, Naredla, Röglin. arXiv: 2601.16849 (Jan 2026). [SNIPPET]
    - Uses FunSearch-style LLM search plus humans to generate adversarial instances for fixed heuristics.
    - Reports disproving output-polynomial runtime of Nemhauser–Ullmann for knapsack, and raising the best-fit bin packing random-order lower bound from 1.3 to 1.5.
    - Overlaps with the problem-generator side (LLM-generated hard instances for heuristics). There is no solver co-evolution. — [arXiv](https://arxiv.org/abs/2601.16849)

**LOW-overlap (foundational baselines or single components)**

13. **AlphaEvolve** (Novikov et al., Google DeepMind, arXiv 2506.13131, May/Jun 2025). An LLM evolutionary coding agent with automated evaluators and a static objective. It is the obvious baseline and framing reference, with no instance co-evolution. [VERIFIED via search] — [arXiv](https://arxiv.org/abs/2506.13131); [DeepMind blog](https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/)

14. **MCTS-AHD** (arXiv 2501.08603, ICML 2025). MCTS over heuristic space. A baseline only. [arXiv link seen in search; ICML 2025 venue from PRIOR KNOWLEDGE] — [arXiv](https://arxiv.org/pdf/2501.08603)

15. **ReEvo** (Haoran Ye et al., NeurIPS 2024). Reflective evolution over heuristics. A baseline only. — [OpenReview forum](https://openreview.net/forum?id=483IPG0HWL)

16. **EoH** (Fei Liu et al., ICML 2024) and **FunSearch** (Nature 2024). Static-benchmark evolution baselines. [PRIOR KNOWLEDGE; FunSearch Nature PDF seen] — [FunSearch](https://www.nature.com/articles/s41586-023-06924-6.pdf)

17. **LLaMEA** (arXiv 2405.20132; IEEE TEVC). LLM-generated metaheuristics for continuous BBOB. Relevant to the continuous-optimization side but has no problem generation. — [arXiv](https://arxiv.org/abs/2405.20132)

18. **LLM-driven generation of continuous optimization problems** (component prior art for the generator agent in the continuous setting):
    - "LLM Driven Design of Continuous Optimization Problems with Controllable High-level Properties" (arXiv 2601.18846, 2026). Generates problems whose ELA landscape properties match targets. — [arXiv](https://arxiv.org/html/2601.18846)
    - LLM-EBG, "An Evolutionary Framework for Automatic Optimization Benchmark Generation via LLMs". Evolves benchmark functions that expose GA vs. DE differences. [SNIPPET; ResearchGate only] — [ResearchGate](https://www.researchgate.net/publication/399931436_An_Evolutionary_Framework_for_Automatic_Optimization_Benchmark_Generation_via_Large_Language_Models)
    - BLADE benchmark suite (arXiv 2504.20183). Has instance-generation mechanisms for LLM-driven algorithm design. — [arXiv](https://arxiv.org/pdf/2504.20183)

19. **ARES** (multi-agent AHD framework, Swarm and Evolutionary Computation 2026). Roles are theorist, experimenter, and critic (ablation-based validation), with a "Strategy Table" carrying experience across generations. It overlaps with the reviewer/critic agent and the KB, but has no adversarial instances. [SNIPPET] — [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2210650226002075)

20. **OnDesign — "Online Automated Algorithm Design with LLMs"**
    - Authors: Zhang, Li, Wu, Feng, Kay Chen Tan. arXiv 2609.25325 (Sep 2026). [VERIFIED]
    - A multi-agent framework that redesigns the algorithm during a run, for BO and evolutionary continuous and mixed-variable optimization. No cross-run KB, instance generation, or recommendation. — [arXiv](https://arxiv.org/abs/2609.25325)

21. **Other 2026 component works seen only in snippets** [SNIPPET]:
    - CoEvo-AHD (arXiv 2606.00718). Co-evolves operator populations for coupled problems such as TTP and TPP. "Co-evolution" here is not adversarial instances. — [arXiv](https://arxiv.org/pdf/2606.00718)
    - EPOCH (arXiv 2610.17379). Coverage-aware evolution plus generator fine-tuning. — [arXiv](https://arxiv.org/pdf/2610.17379)
    - AHD Agent (arXiv 2605.08756). An agentic-RL heuristic designer. — [arXiv](https://arxiv.org/html/2605.08756)
    - "Hierarchical Representations for Cross-task AHD using LLMs" (Fei Liu et al.; ICLR 2026 submission). — [OpenReview](https://openreview.net/forum?id=dgvx86qybJ)

22. **LLM-for-algorithm-selection prior art (decision agent)**:
    - AS-LLM, "Large Language Model-Enhanced Algorithm Selection: Towards Comprehensive Algorithm Representation" (IJCAI 2024; arXiv 2311.13184). Uses LLM-extracted code features for problem–algorithm matching. — [IJCAI](https://ijcai.org/proceedings/2024/579)
    - Benchmarks with algorithm-selection stages [SNIPPET]:
      - FrontierOR (arXiv 2605.25246). The best LLM succeeds on 39% of the full set vs. Gurobi. — [arXiv](https://arxiv.org/abs/2605.25246)
      - Opti-Agent-Bench (arXiv 2607.10768). — [arXiv](https://arxiv.org/html/2607.10768v1)
      - BBOWP-Bench (arXiv 2608.02612). — [arXiv](https://arxiv.org/abs/2608.02612)
      - HeuriGym (ICLR 2026). — [ICLR](https://proceedings.iclr.cc/paper_files/paper/2026/file/2e49934cac6cb8604b0c67cfa0828718-Paper-Conference.pdf)

### Inferences
- **What is already claimed.** "LLM co-evolution of heuristic solvers and instance generators" is published three times: ACEvo 2025, ASRO at ICML 2026, and MOSAIC 2026. "Long-running multi-agent with persistent memory for algorithm discovery" is claimed by CORAL. "Experience bank / skill hub" is claimed by AlgoEvo. "Portfolio plus selection from co-evolved archive" is claimed by MOSAIC, EoH-S, and HeurAgenix. Any one of these as a headline contribution will be judged incremental.
- **Remaining novelty surface.** Candidate claims, from strongest to weakest:
  - (a) An LLM-agent mediator that shapes both sides' inputs through information asymmetry (the competitors never see each other) to keep competition "legitimate and intense". ASRO uses a numeric Nash mixer, R-Zero uses uncertainty-based rewards, and SWE-growth uses a teacher.
  - (b) Explicit audit agents against reward hacking and degenerate instances. The closest are CORAL's evaluator separation and AutoCode's validator/checker.
  - (c) Weeks-to-months horizon, with evidence of sustained improvement and no collapse. DRQ reports diversity convergence, so a long-horizon non-collapse result would be new.
  - (d) The user-facing service: recommend, adapt, or benchmark a user-supplied algorithm or framework on the evolving problem set.
  - (e) Unifying combinatorial and continuous optimization. All three HIGH threats are CO-only (routing, packing, knapsack).
- **Required baselines.** Reviewers will likely expect ASRO and ACEvo as direct baselines, MOSAIC as a portfolio baseline, and EoH/ReEvo/AlphaEvolve-style static baselines (OpenEvolve, ShinkaEvolve) under an equal token and evaluation budget.

### Gaps
- Could not confirm a peer-reviewed venue for ACEvo, MOSAIC, OPT-Zero, CORAL, or AlgoEvo; all are arXiv-only as of their abstract pages.
- ARES, InstSpecHH, Co-FunSearch, EPOCH, CoEvo-AHD, and LLM-EBG details are from search snippets only. Their full texts were not read.
- Did not separately search Yaochu Jin's or Ke Tang's groups or Zhichao Lu for 2026 co-evolution papers. Nothing from them surfaced in the co-evolution queries, but absence is not confirmed.
- "LLM4AD" platform (arXiv 2412.17287, Zhang Qingfu group) is relevant to "benchmark a user's algorithm-design framework", but its existence and ID were not verified in this session (search returned nothing).
- Did not check ShinkaEvolve, OpenEvolve, CodeEvolve, DeepEvolve, or ThetaEvolve. They are likely static-objective evolution baselines.

## Q2. Code-domain analogues that could be argued as prior art (coder vs. test/problem generator self-play)

### Takeaway
The generator-vs-solver self-play pattern is well established in code and reasoning LLM training. Representative works are CURE (NeurIPS 2025 Spotlight), Absolute Zero (NeurIPS 2025), R-Zero (ICLR 2026), Self-play SWE-RL (ICML 2026), and AutoCode (ICLR 2026). Reviewers can argue that the idea "ports proposer–solver self-play to heuristic design". The key difference is that these works mostly update model weights with RL, whereas the idea evolves code and knowledge artifacts with frozen LLM agents over a long horizon.

### Cited Findings
- **CURE / "Co-Evolving LLM Coder and Unit Tester via Reinforcement Learning"** (arXiv 2506.03136; NeurIPS 2025 Spotlight).
  - One model acts as both coder and unit-test generator, with rewards from their interaction outcomes and no ground-truth code.
  - Reports +5.3% code-generation accuracy and +9.0% Best-of-N on Qwen2.5-Instruct.
  - — [NeurIPS](https://neurips.cc/virtual/2025/poster/115329); [arXiv](https://arxiv.org/abs/2506.03136v2)
- **Absolute Zero: Reinforced Self-play Reasoning with Zero Data** (arXiv 2505.03335; NeurIPS 2025).
  - A single LLM acts as proposer and solver. A code executor validates self-proposed tasks and verifies answers.
  - Claims SOTA among zero-data models on coding and math.
  - — [arXiv](https://arxiv.org/abs/2505.03335); [NeurIPS](https://neurips.cc/virtual/2025/poster/116121)
- **R-Zero: Self-Evolving Reasoning LLM from Zero Data** (arXiv 2508.05004; ICLR 2026). Huang et al., Tencent AI Seattle / WashU.
  - The Challenger is rewarded for questions at the edge of the Solver's ability (via Solver uncertainty). The Solver trains on filtered questions with majority-vote pseudo-labels.
  - Reports +6.49 on math for Qwen3-4B-Base.
  - — [arXiv](https://arxiv.org/abs/2508.05004); [ICLR 2026](https://iclr.cc/virtual/2026/poster/10011147)
- **Self-play SWE-RL — "Toward Training Superintelligent Software Agents through Self-Play SWE-RL"** (Wei, Sun, …, Synnaeve, Sida Wang; Meta). arXiv 2512.18552 (Dec 2025); PMLR v306 (ICML 2026).
  - A bug-injector and a solver share parameters. The injector's reward depends on the solver's success rate.
  - Vanilla injection prompting collapses to trivial one-line bugs, which is directly relevant to the idea's "legitimate competition" concern.
  - Reports +10.4 on SWE-bench Verified and +7.8 on SWE-Bench Pro. Injection-only and repair-only ablations are worse.
  - — [arXiv](https://arxiv.org/abs/2512.18552); [ICML 2026](https://icml.cc/virtual/2026/poster/66747); [PMLR](https://proceedings.mlr.press/v306/wei26x.html)
- **SWE-growth: Teacher-Guided Adaptive Self-Play for SWE Agents** (arXiv 2611.23876). A teacher-guided variant on top of SSR, conceptually near the "mediator" role. [SNIPPET] — [arXiv](https://arxiv.org/pdf/2611.23876)
- **AutoCode: LLMs as Problem Setters for Competitive Programming** (arXiv 2510.12803; ICLR 2026).
  - Multi-role loop of Validator, Generator, Checker, and Interactor. New problems are verified by cross-checking an efficient reference solution against brute force.
  - Reports about 99% consistency with official judgments vs. under 81% for HardTests.
  - Notes that LLMs recombine known algorithmic knowledge but struggle with truly novel paradigms.
  - — [arXiv](https://arxiv.org/pdf/2510.12803); [ICLR 2026](https://iclr.cc/virtual/2026/poster/10010624)
- **CodeContests+.** A generator–validator agent pair for test cases, with validator feedback returned to the generator. — [arXiv](https://arxiv.org/pdf/2506.05817)
- **Tool-R0** (arXiv 2602.21320). Generator/Solver self-play from zero data for tool learning. [SNIPPET] — [arXiv](https://arxiv.org/pdf/2602.21320)

### Inferences
- **How to position against these.** The idea should acknowledge these as the "proposer–solver self-play" lineage. It can differentiate on:
  - (i) No weight updates: an artifact-level and knowledge-level evolution of code archives, which also works with closed API models.
  - (ii) Separated, information-asymmetric roles via a mediator, rather than shared parameters.
  - (iii) Optimization-specific legitimacy checks (feasibility, non-degenerate hardness, avoiding instances that are hard only through size).
- **Expected question.** SSR's "trivial bug collapse" and DRQ's diversity convergence are evidence that reviewers will ask how the mediator and reviewers prevent degenerate competition. This needs an ablation.

### Gaps
- Sol-Ver, CodeT, and a "competitive-programming problem generation + solving self-play" paper beyond AutoCode were not separately verified in this session.

## Q3. Relevant accepted papers at ICML 2025/2026, NeurIPS 2025, ICLR 2026 (NeurIPS 2026)

### Takeaway
The most important accepted paper is ASRO at ICML 2026, which is directly on topic. Self-play SWE-RL is also at ICML 2026, and EoH and MCTS-AHD were ICML papers. ICML has repeatedly accepted LLM-AHD work, so the topic fits, but the bar is "beyond ASRO".

### Cited Findings
- ICML 2026: ASRO poster (Tue 7 Jul 2026, KST, consistent with Seoul). — [ICML](https://icml.cc/virtual/2026/poster/60545)
- ICML 2026: Self-Play SWE-RL. — [ICML](https://icml.cc/virtual/2026/poster/66747)
- ICLR 2026: R-Zero, AutoCode, HeuriGym, and MoH (meta-optimization for heuristic generation; its PDF is marked "Published as a conference paper at ICLR 2026"). — [R-Zero](https://iclr.cc/virtual/2026/poster/10011147); [AutoCode](https://iclr.cc/virtual/2026/poster/10010624); [HeuriGym](https://proceedings.iclr.cc/paper_files/paper/2026/file/2e49934cac6cb8604b0c67cfa0828718-Paper-Conference.pdf); [MoH PDF](https://openreview.net/pdf?id=tIQZ7pVN6S)
  - MoH's limitations admit outer-loop computational overhead and weak cross-problem transfer of a single meta-optimizer. — [OpenReview PDF](https://openreview.net/pdf?id=tIQZ7pVN6S)
- NeurIPS 2025: CURE (Spotlight) and Absolute Zero. — [CURE](https://neurips.cc/virtual/2025/poster/115329); [AZR](https://neurips.cc/virtual/2025/poster/116121)
- AAAI-26: EoH-S. — [AAAI](https://ojs.aaai.org/index.php/AAAI/article/view/41038)

### Inferences
- The "solver–instance generator game" has been validated by ICML reviewers once already (ASRO). That helps topical fit but raises the novelty bar.

### Gaps
- NeurIPS 2026 (Dec 2026) accepted-paper list was not scanned. OpenReview pages are behind a bot-verification challenge that could not be passed automatically. The user should manually search the NeurIPS 2026 and ICLR 2027 submission lists for "co-evolution", "instance generator", "self-play heuristic".
- MCTS-AHD's ICML 2025 status and EoH's ICML 2024 status come from prior knowledge and were not re-verified.

## Q4. ICML 2027: dates, location, policies

### Takeaway
ICML 2027 is the 44th ICML, in Rio de Janeiro (Riocentro), Brazil, 31 Jul – 6 Aug 2027. The abstract deadline is 14 Jan 2027 and the full paper deadline is 22 Jan 2027, both AoE, which is about 5–6 weeks from today (2026-12-09). New policies: two-stage review with early rejection, submission caps, mandatory reciprocal reviewers, contribution-type selection, and an AI disclosure statement.

### Cited Findings
- **Dates** (all AoE) — [ICML 2027 CFP](https://icml.cc/Conferences/2027/CallForPapers)
  - Suggested OpenReview account creation deadline: 31 Dec 2026.
  - Submission site opens: 8 Jan 2027.
  - Abstract deadline: 14 Jan 2027. Author lists are frozen after this.
  - Full paper deadline: 22 Jan 2027, strict.
  - First-stage rejection notification: 23 Feb 2027, with a short justification.
  - Final decisions: 3 May 2027.
  - No separate supplementary deadline.
- **Discrepancy:** a search snippet quoted a "suggested OpenReview account creation deadline" of 8 Jan 2027, while the CFP page says 31 Dec 2026. Use the CFP. — [CFP](https://icml.cc/Conferences/2027/CallForPapers)
- **Location:** Rio de Janeiro, Brazil, 31 Jul – 6 Aug 2027, in person. Attendance is optional for accepted authors, but proceedings-only papers need one virtual registration. The ICML blog post of 24 Nov 2026 by PCs Furong Huang, Julien Mairal, Courtney Paquette, Weijie Su, and Andrew Gordon Wilson confirms the location and the 22 Jan deadline. — [CFP](https://icml.cc/Conferences/2027/CallForPapers); [ICML blog](https://blog.icml.cc/)
- **Format:**
  - 8-page main text, plus 1 extra page at camera-ready.
  - Unlimited references, impact statement, and appendices, in a single file.
  - An impact statement is required. Lay summaries are required at camera-ready.
  - The CFP says a policy update is due "by December 15" but the format will not change.
  - — [CFP](https://icml.cc/Conferences/2027/CallForPapers)
- **New policies** — [CFP](https://icml.cc/Conferences/2027/CallForPapers)
  - Two-stage review: an AC screens for first-stage rejection, and an SAC must confirm.
  - Primary contribution type must be chosen: General, Theory, Application-driven, Concept and Feasibility, Negative Results, Datasets/Evaluations/Benchmarks, or Position.
  - Authors with multiple submissions must self-rank them.
  - At most 20 submissions per author.
  - Each submission must designate one reciprocal reviewer, and one author can be designated for at most 6 submissions.
  - Authors with 3 or more submissions must serve on the PC.
  - Authors not eligible as reciprocal reviewers may appear on at most 2 submissions.
  - Non-compliant submissions are desk-rejected.
  - Prompt injection and collusion are prohibited.
- **LLM policy** — [CFP](https://icml.cc/Conferences/2027/CallForPapers)
  - Authors must include an AI Disclosure Statement (outside the page limit) for substantive generative-AI use such as ideation, code, analysis, or drafting.
  - If AI is part of the method, it must be described reproducibly.
  - Reviewers follow a single policy equal to ICML 2026 "Policy B": privacy-compliant LLMs may help understand papers and polish text, but judgment may not be delegated.
- **Dual submission:** concurrent ICML submissions with overlapping authors are treated as prior work. Non-archival workshops are fine. — [CFP](https://icml.cc/Conferences/2027/CallForPapers)

### Inferences
- **Contribution type.** For a systems-heavy multi-agent paper, the "Concept and Feasibility" or "Application-driven" type may set reviewer expectations better than "General".
- **Desk-rejection risks.** The two-stage early rejection (23 Feb) makes the first page critical. The ASRO/ACEvo/MOSAIC differentiation should appear in the abstract and introduction, or an AC may screen the paper as incremental.
- **AI disclosure.** The system is itself an LLM methodology and likely involves AI-assisted coding, so the AI Disclosure Statement and full prompt and agent specifications are mandatory.

### Gaps
- The full 24 Nov 2026 blog post ("New Peer Review Policies for ICML 2027") could not be read; only its header was retrieved. The promised "by December 15" policy update had not yet been checked.

## Q5. Recurring reviewer critiques of LLM-for-algorithm-design and multi-agent-system papers

### Takeaway
Actual OpenReview reviews could not be retrieved, because openreview.net and api2.openreview.net returned a bot-verification challenge. Published critiques and the papers' own limitation sections show consistent attack lines:
- weak or narrow evaluation and poor generalization;
- unaccounted LLM and compute cost;
- backbone and prompt sensitivity, and few seeds;
- doubtful "scientific insight" claims;
- missing equal-budget baselines;
- for co-evolution specifically, noisy references and convergence/collapse.

### Cited Findings
- **Narrow evaluation and poor generalization.** Sim, Renau, Hart, "Beyond the Hype: Benchmarking LLM-Evolved Heuristics for Bin Packing" (EvoApplications 2025, arXiv 2501.11411) — [arXiv](https://arxiv.org/abs/2501.11411)
  - LLM-heuristic papers test on few datasets with few instances.
  - Most LLM-evolved heuristics generalize poorly vs. simple classic heuristics.
  - Gains in small instance-space regions must be weighed against generation cost.
- **"Scientific insight" claims questioned.** Herrmann & Pallez, "An In-depth Study of LLM Contributions to the Bin Packing Problem" (arXiv 2510.27353; accepted to ACM TELO) — [arXiv](https://arxiv.org/abs/2510.27353)
  - LLM-generated heuristics are readable but opaque even to experts.
  - Simpler and more interpretable hand-designed algorithms do as well, which suggests the instances are easy.
  - The FunSearch novelty claim rests on a mistaken assumption that the instances had been studied before.
  - LLM outputs need rigorous validation.
- **Reproducibility and accounting.** A benchmarking-best-practices paper for LLM-driven algorithm design recommends reporting token usage, LLM calls, candidate evaluations, wall-clock time, the number of independent runs and their seeds. It flags contamination and prompt and backend sensitivity. [SNIPPET; alphaxiv link, identity not fully verified] — [alphaxiv](https://www.alphaxiv.org/abs/2611.llm-automated-algorithm-design-benchmarking.pdf)
- **Known pitfalls listed by a 2026 metaheuristic-design paper.** Pitfalls in FunSearch/EoH-style work: overly simple problems, prompt-wording variance, LLM-version variance, incomplete logging. [SNIPPET] — [ACM DL PDF](https://dl.acm.org/doi/pdf/10.1145/3795101.3807753)
- **Backbone inconsistency.** A 2026 paper (AHD Agent, arXiv 2605.08756) reports EoH and ReEvo behaving inconsistently across LLM backbones. It also notes that function-evaluation cost differs (EoH 139.0 FE vs. MCTS-AHD 94.9 vs. ReEvo 91.4 over successful runs) and that frameworks degrade with tool injection on TSP-ACO. [SNIPPET; competitor-reported] — [arXiv](https://arxiv.org/html/2605.08756)
- **Robustness and stability.** Competitors report ReEvo is unstable with GPT-4o-mini (hallucinated library calls). [SNIPPET; competitor claim] — [OpenReview PDF](https://openreview.net/pdf/3c82c31c3fcf6e9472b5391ee798497c85c51d6c.pdf)
- **Overhead and limited transfer.** MoH (ICLR 2026) admits outer-loop overhead and weak transfer across distinct CO problems. — [OpenReview PDF](https://openreview.net/pdf?id=tIQZ7pVN6S)
- **Co-evolution-specific weaknesses (self-admitted by ASRO).** Approximate reference optima (CP-SAT, PyVRP) inject noise into the payoff matrix, ASRO trades extra compute for robustness, and it is limited to CO. — [ASRO HTML](https://arxiv.org/html/2601.22896v2)
- **Degeneration in adversarial loops.** Self-play SWE-RL shows naive generators collapse to trivial outputs. DRQ shows convergence and reduced diversity across runs. — [SSR](https://arxiv.org/abs/2512.18552); [DRQ](https://arxiv.org/abs/2601.03335)
- **Seed variance in general LLM evaluation.** Large Pass@1 swings across 20 seeds; at least 10 seeds recommended for small benchmarks. — [Sober Look](https://arxiv.org/html/2504.07086v1)

### Inferences
Likely ICML reviewer critiques of the idea, with pre-emptive answers:
1. **"Engineering, not science / system paper."** The multi-agent architecture (mediator, reviewers, KB, decision agent) invites this. Provide falsifiable research questions, component ablations (remove mediator / reviewers / KB / self-play), and ideally a formal hook. Options are a game-theoretic view of the mediator (e.g., information design / curriculum as approximate equilibrium-finding versus ASRO's LP), or a guarantee of non-degeneracy. EoH-S's supermodularity result is an example of the light theory reviewers reward.
2. **"Cost."** Weeks or months of LLM agents is expensive. Report total tokens, dollars, GPU/CPU-hours, and the quality-vs-cost curve over time. Compare to ASRO/ACEvo/EoH/AlphaEvolve-style baselines at equal budget.
3. **"Is the competition legitimate?"** Show that generated problems are feasible, non-trivial, not adversarial only through scale, and transfer to standard benchmarks (TSPLIB, CVRPLib, BBOB, OR-Library). Show the solver gains on held-out human benchmarks, not only on self-generated sets. This mirrors DRQ's held-out human warriors.
4. **"Generalization / overfitting to own generator."** Use out-of-distribution test suites and cross-run variance (at least 5–10 independent runs with seeds).
5. **"Novelty vs. ASRO / ACEvo / MOSAIC / CORAL."** Explicit comparison table and direct baselines are needed.
6. **"Reproducibility of a months-long run."** Release logs, KB snapshots, and seeds. Show results at intermediate checkpoints and a shorter reproducible configuration.
7. **"Decision agent is just algorithm selection."** Compare with AS-LLM / HeurAgenix / portfolio baselines and classic AS (e.g., per-instance selection with oracle and single-best gaps).

### Gaps
- Could not read actual OpenReview reviews for EoH, ReEvo, MCTS-AHD, ASRO, or any AlphaEvolve-style ICML submission, because of the OpenReview bot check. The user can log in manually and read: ReEvo [forum 483IPG0HWL](https://openreview.net/forum?id=483IPG0HWL), ASRO [forum z9x30tqLUV](https://openreview.net/forum?id=z9x30tqLUV), and the Hierarchical Cross-task AHD ICLR 2026 submission [forum dgvx86qybJ](https://openreview.net/forum?id=dgvx86qybJ).
- The critique list above is inferred from published critiques and self-reported limitations, not from verbatim reviewer text.
