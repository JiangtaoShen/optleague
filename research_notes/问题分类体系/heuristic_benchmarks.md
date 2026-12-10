# LLM 启发式/算法设计 benchmark 的问题选择与分类调研

调研日期：2026-12-09。用途：为多智能体启发式进化系统的“algorithm × problem”性能矩阵设计问题分类体系（含继承/变体关系）。
标记约定：**[已核实]** 表示本次直接从所列 URL（arXiv HTML / GitHub / HF API）读到；**[未核实]** 表示来自记忆或二手页面，或原文被截断没读全；**[未获取]** 表示没拿到完整信息。

---

## 0. 主实验对齐对象：ASRO（arXiv 2601.22896）

- 标题："Game-Theoretic Co-Evolution for LLM-Based Heuristic Discovery"，v2 发布于 2026-02-09。**ICML 2026 录用这一点在 arXiv 页面上没有确认**（页面只把 ICML 列为关键词/模板）[已核实] https://arxiv.org/html/2601.22896v2
- 三个问题与接口 [已核实，同上 URL]：

| 问题 | 固定框架 / 被进化的函数 | 训练分布 | 测试集 | gap 参考 | baseline |
|---|---|---|---|---|---|
| Online BPP (OBP) | online greedy，进化数值型 priority function | Weibull generator | Falkenauer T/U、Hard28（随机顺序与按尺寸升序到达）、Weibull | OR-Tools CP-SAT（能证最优时），否则 Martello–Toth lower bound | Best Fit, First Fit, EoH |
| TSP | 固定 GLS，进化 edge-distance update rule | uniform | held-out uniform TSP100 + TSPLIB（LIB-S ≤200 / M 201–500 / L 501–1000 / XL >1000） | Concorde | NI, FI, EoH |
| CVRP | 固定 greedy route construction，进化“给当前可行 customer 打分”的 priority function | 100×100 方格 uniform，demand ~ U[1, Q/3] | CVRPLIB A, B, E, F, M, P, X | PyVRP（固定时间预算，不一定是全局最优） | NN+2-opt, parallel insertion, EoH |

- 规模细节在 Appendix G.5，本次没有读到 [未获取]。

---

## 1. CO-Bench（AAAI 2026；arXiv 2504.04310）

- 会议：GitHub README 标题写的是 "[AAAI 2026]" [已核实] https://github.com/sunnweiwei/CO-Bench
- **36 个问题，分 8 类** [已核实] https://arxiv.org/html/2504.04310 。LLM4AD 仓库里正好有 36 个 `*_co_bench` 目录，可以交叉印证 [已核实] https://api.github.com/repos/Optima-CityU/LLM4AD/contents/llm4ad/task/optimization/co_bench

| 类别 | 数量 | 问题（原文名称） |
|---|---|---|
| Packing | 9 | Bin packing - one-dimensional; Multi-Demand Multidimensional Knapsack problem; Multidimensional knapsack problem; Container loading; Container loading with weight restrictions; Packing unequal circles; Packing unequal circles area; Packing unequal rectangles and squares; Packing unequal rectangles and squares area |
| Cutting | 4 | Assortment problem; Constrained guillotine cutting; Unconstrained guillotine cutting; Constrained non-guillotine cutting |
| Facility location | 4 | Capacitated warehouse location; Uncapacitated warehouse location; p-median - capacitated; p-median - uncapacitated |
| Scheduling | 7 | Aircraft landing; Common due date scheduling; Crew scheduling; Flow shop scheduling; Hybrid Reentrant Shop Scheduling; Job shop scheduling; Open shop scheduling |
| Routing | 3 | TSP; Vehicle routing: period routing; Resource constrained shortest path |
| Assignment | 2 | Assignment problem; Generalised assignment problem |
| Tree | 2 | Euclidean Steiner problem; Corporate structuring |
| Graph and set | 5 | MIS; Graph colouring; Equitable partitioning problem; Set partitioning; Set covering |

- 值得注意：同一问题会以“变体对”的形式出现，比如 capacitated/uncapacitated、constrained/unconstrained、guillotine/non-guillotine、带 weight restriction 的版本、“area” 目标版本。这正对应我们需要的 variant 关系。
- 实例：主要来自 **OR-Library**，每个问题引用了原始文献。共 6,482 个测试实例，最大实例约 11,000 个变量。TSP 的例子有 500/1,000/10,000 节点 [已核实] https://arxiv.org/html/2504.04310 。各问题的具体规模表本次没有读全 [未获取]。
- 接口：每个问题给出文本描述、starter `solve` 函数、`load_data`，`eval_func` 对 agent 隐藏。README 里的 `solve(**kwargs)` 返回单个 solution dict（TSP 返回 `{'tour': [...]}`）[已核实] https://github.com/sunnweiwei/CO-Bench 。属于“完整求解器”接口，不是嵌入固定框架的算子。
- 评分：每个实例的得分为 min(|h|,|h*|)/max(|h|,|h*|)，h* 是 optimal 或 BKS。不可行、报错或超时记 0。每个实例 10 s、单 CPU。经典 baseline 是人工调过的求解器，例如 LKH（TSP）、CPLEX（scheduling）、Gurobi（MIS）[已核实] https://arxiv.org/html/2504.04310

## 2. FrontierCO（arXiv 2505.16952）

- **8 个问题，5 个领域** [已核实] https://arxiv.org/html/2505.16952

| 问题 | 领域 | Easy 集 | Hard 集 | 来源 | BKS 验证求解器 |
|---|---|---|---|---|---|
| MIS | Graph | 36 个，1,404–7,995,464 节点 | 16 个，1,150–4,000 节点 | 2nd DIMACS, BHOSLib | KaMIS |
| MDS | Graph | 20 个，2,671–675,952 | 20 个，1.05M–4.30M | PACE 2025 | Gurobi |
| TSP | Routing | 29 个，1,002–18,512 | 19 个，1e4–1e7 | TSPLib, 8th DIMACS | LKH-3 |
| CVRP | Routing | 20 个，200–483 | 10 个，3,000–30,000 | Golden et al. 1998; Arnold et al. 2019 | HGS |
| CFLP | Facility location | 20 个，1000×1000 | 30 个，2000×2000 | Avella & Boccia 2009 等 | Gurobi |
| CPMP | Facility location | 31 个，100–4,461 设施 | 12 个，10,510–498,378 | Lorena & Senne; Stefanello; Gnägi & Baumann | GB21-MH |
| FJSP | Scheduling | 60 个，10–100 jobs | 20 个，最多 60 machines | Behnke & Geiger; Naderi & Roshanaei | CPLEX CP |
| STP (Steiner Tree) | Tree | 23 个，7,565–71,184 | 50 个，64–4,096（hypercube 等） | Leitner et al.; Rosseti et al. | SCIP-Jack |

- Hard 集看重结构难度（hypercube STP、SAT-induced MIS），不只是规模大。这提示分类体系里应该有一个 instance structure/difficulty 维度，和问题类本身分开。
- 指标：primal gap = |cost−c*|/max(|cost|,|c*|)。每个实例 1 h，不可行记 gap=1 [已核实] https://arxiv.org/html/2505.16952
- 接口：`solve` 必须 **yield 一串不断改进的解**，只评估超时前最后一个解（`YieldingEvaluator`；开发期 300 s，最终评测 1 h）[已核实] https://github.com/sunnweiwei/CO-Bench 和 https://github.com/sunnweiwei/FrontierCO 。它属于 anytime 接口。

## 3. HeuriGym（arXiv 2506.07972）

- **9 个问题，4 个领域** [已核实] https://arxiv.org/html/2506.07972 和 https://github.com/cornell-zhang/heurigym

| 领域 | 问题 | 难度 | 时限 | 实例来源 |
|---|---|---|---|---|
| EDA | Operator scheduling | ★ | 10 s | [未获取] |
| EDA | Technology mapping | ★★ | 10 s | expert = ABC 逻辑综合工具 |
| EDA | Global routing | ★★★ | 300 s | [未获取] |
| Compilers | E-graph extraction | ★ | 10 s | SmoothE (Cai et al. 2025) |
| Compilers | Intra-operator parallelism | ★★ | 60 s | ASPLOS'25 contest |
| CompBio | Protein sequence design | ★ | 10 s | Grand Canonical H/P model |
| CompBio | Mendelian error detection (`pedigree`) | ★★ | 10 s | 引用 Schiex cost function library |
| Logistics | Airline crew pairing | ★★ | 10 s | [未获取] |
| Logistics | Pickup and delivery w/ time windows (PDPTW) | ★★★ | 60 s | Li & Lim 2001（100–1000 点）; Sartori & Buriol 2020 |

- 每个问题有 5 个 demo 实例和“数十个”评测实例，共 218 个。评测实例和 demo 实例的规模相差至少一个数量级 [已核实]。
- 接口：LLM 写完整、自包含的程序，实现给定签名（函数名 + 输入路径 + 输出路径），不提示数据结构或算法。最多 8 核 [已核实] https://arxiv.org/html/2506.07972
- 参考：expert solutions，一般是文献 BKS。Gurobi MIP 只用于在小实例上估计 gap。指标为 Quality = mean min(1, c*/c)、Yield、QYI（两者的调和平均）[已核实]。逐问题的 expert 来源在 Appendix G Table 25，本次被截断 [未获取]。
- 与我们的关系：PDPTW 是 CVRPTW 的兄弟变体（pickup-delivery 配对 + TW），crew pairing 和 CO-Bench 的 Crew scheduling、Set partitioning 同族。

## 4. LLM4AD 平台（arXiv 2412.17287；GitHub Optima-CityU/LLM4AD）

- 论文 Table 1 的大类：**Optimization / Machine Learning / Scientific Discovery**。正文还提到 game theory、mathematics 和 continuous optimization，但表中没有对应任务 [已核实] https://arxiv.org/html/2412.17287
  - Optimization：CVRP(2), OVRP(2), OBP(1), TSP(2), VRPTW(2), Admissible Sets(1), FSSP*(2), EA*(1), MEA(1), MCP*(1), MKP*(1), Surrogate-based optimization(1)
  - ML：Acrobot, Mountain Car, Moon Lander, Cart Pole, Mountain Car Continuous*, Pendulum*
  - Science：Bacterial Growth, Nonlinear Oscillators(2), Material Stress Behavior, ODE(16), SRSD-Feynman Easy/Medium/Hard*(30/40/50)
- README 的四大类：Optimization / Machine Learning / Science Discovery / Math [已核实] https://github.com/Optima-CityU/LLM4AD 。README 在问题名后标注框架，如 "TSP, Construct heuristic"、"TSP, Guided local search"、"FSSP, Guided local search"、"Bayesian Optimization, Cost-aware Acquisition Function Design"、"Pymoo MOEA/D"，等于把“问题 × 框架”当作任务的单位。
- 仓库 `llm4ad/task/catalogue.json` 的计数规则写的是 "One Evaluation subclass = one interface"：共 67 个 interface，其中 CO-Bench 36 个、Feynman SRSD 1 个、其他 30 个 [已核实] https://raw.githubusercontent.com/Optima-CityU/LLM4AD/main/llm4ad/task/catalogue.json
- optimization 目录下的任务及模板签名 [已核实，来自各任务 `template.py`，路径 https://github.com/Optima-CityU/LLM4AD/tree/main/llm4ad/task/optimization ]：

| 任务目录 | 被进化的函数 | 默认实例（evaluation 签名） |
|---|---|---|
| online_bin_packing / online_bin_packing_2O | `priority(item: float, bins: np.ndarray) -> np.ndarray` | n_items=5000, capacity=100；2O 版使用 weibull_5k 数据 |
| tsp_construct | `select_next_node(current_node, destination_node, unvisited_nodes, distance_matrix) -> int` | 16 个实例，n=50 |
| tsp_gls_2O | `update_edge_distance(edge_distance, local_opt_tour, edge_n_used) -> np.ndarray` | — |
| cvrp_construct | `select_next_node(current_node, depot, unvisited_nodes, rest_capacity, demands, distance_matrix)` | n=50, capacity=40 |
| ovrp_construct | 与 CVRP 同签名 | n=50 |
| vrptw_construct | `select_next_node(..., rest_capacity, current_time, ...)` | n=50 |
| orienteering_construct | `select_next_node(..., prizes, remaining_budget)` | n=50 |
| jssp_construct | `determine_next_operation(...)` | 50 jobs × 10 machines |
| knapsack_construct | `select_next_item(remaining_capacity, remaining_items)` | 50 items |
| max_cut | `select_node_to_flip(candidates, cut_S, cut_T, adjacency)` | 100 nodes |
| qap_construct | `select_next_assignment(flow_matrix, distance_matrix)` | 20 facilities |
| set_cover_construct | `select_next_subset(selected_subsets, remaining_subsets, remaining_elements)` | 50 elements |
| cflp_construct | `select_next_assignment(assignments, remaining_customers, remaining_capacities, customer_demands, assignment_costs)` | 50 facilities |
| bp_1d_construct / bp_2d_construct | `determine_next_assignment(...)` | 1D: 500 bins |
| admissible_set, pymoo_moead, sampler_design, co_bench | — | — |

- 可以直接借用的观察：CVRP、OVRP、VRPTW 三个任务的 `select_next_node` 签名是**逐步加参数的超集关系**（TSP ⊂ CVRP，CVRP 加 `current_time` 得到 VRPTW，OP 加 `prizes`/`remaining_budget`）。这就是一个可以写进代码的“问题继承 → 接口继承”实例。
- 实例生成和规模：论文正文没有细写 [未获取]，上表来自 evaluation 构造参数的默认值。

## 5. FunSearch / EoH / ReEvo / MCTS-AHD 任务套件

### 5.1 FunSearch（Nature 2023）
- 问题：cap set、admissible sets（constant weight）、online bin packing，附录 B 还有 corners problem 和 Shannon capacity of cycle graphs [已核实] https://pmc.ncbi.nlm.nih.gov/articles/PMC10794145/ 。仓库目录为 cap_set、admissible_set、bin_packing、cyclic_graphs、corner_free_set [已核实] https://github.com/google-deepmind/funsearch
- Online BPP：OR-Library OR1–OR4（item 数递增）和 Weibull 5k/10k/100k。指标是相对 **L2 lower bound** 的 excess bins 比例。baseline 为 first fit、best fit（best fit 也是进化起点）。论文 Fig.2b 中被进化的函数叫 "heuristic" [已核实，同上 PMC]。OR1–OR4 的具体规模（120/250/500/1000 items，capacity 150）以及 Weibull 的 capacity=100 来自记忆 [未核实]。

### 5.2 EoH（ICML 2024；arXiv 2401.02051）[已核实] https://arxiv.org/html/2401.02051
| 问题 | 框架/接口 | 训练 | 测试 | 参考 / baseline |
|---|---|---|---|---|
| Online BPP | 构造式打分函数 "score"（item, 剩余容量 → 每个 bin 的分数） | 5 个 Weibull 5k，capacity 100 | Weibull 1k/5k/10k × capacity 100/500，各 5 个 | lb（lower bound）；First Fit, Best Fit, FunSearch |
| TSP | GLS，`update_edge_distance`；LS 算子为 relocate + 2-opt | 64 个 TSP100（uniform） | TSPLIB（rd100…kroB200），附录有随机 20/50/100 | Concorde（optimal）；OR-Tools、AM、POMO、LEHD、KGLS、GNNGLS 等 |
| FSSP (PFSP) | GLS landscape 更新（time matrix + 扰动优先级）；LS 算子为 relocate + swap | 64 个，50 jobs，2–20 machines | Taillard 20–100 jobs × 10–20 machines | Taillard upper bound；NEH, NEHFF, CDS, GUPTA, PFSPNet |

- EoH 仓库 `examples/` 后来扩展出大量任务（aco_pheromone, bbob_metaheuristic, bo_acquisition, cmaes_cov_update, de_mutation, moead_decomposition, nsga2_crowding, nurse_rostering, portfolio_construct, pso_velocity, sa_acceptance, tabu_tsp, tsp_rnr, gnn_aggregation, ale_pong 等）[已核实] https://api.github.com/repos/FeiLiu36/EoH/contents/examples 。这些按“被进化的算法组件”命名（mutation、crossover、acceptance、step-size……），说明“组件槽位”本身就是一个分类维度。

### 5.3 ReEvo（NeurIPS 2024；arXiv 2402.01145）
- 可用问题 [已核实] https://github.com/ai4co/reevo ：
  - TSP: `tsp_aco`, `tsp_aco_black_box`, `tsp_constructive`, `tsp_gls`, `tsp_pomo`, `tsp_lehd`
  - CVRP: `cvrp_aco`, `cvrp_aco_black_box`, `cvrp_pomo`, `cvrp_lehd`
  - BPP: `bpp_offline_aco`, `bpp_offline_aco_black_box`, `bpp_online`
  - MKP: `mkp_aco`(+black_box)；OP: `op_aco`(+black_box)；DPP: `dpp_ga`
- 函数签名 [已核实] https://github.com/ai4co/reevo/tree/main/prompts ：
  - ACO 类：`heuristics(distance_matrix) -> n×n` 边先验（TSP）；CVRP 增加 coordinates、demands、capacity；OP 用 `(prize, distance, maxlen)`；MKP 用 `(prize, weight) -> (n,)` 物品先验；offline BPP 用 `(demand, capacity) -> n×n`，“item i 与 j 同箱”的先验
  - GLS：`heuristics(distance_matrix)` 返回“边有多差”（penalty prior）
  - online BPP：`priority(item, bins_remain_cap) -> scores`
  - constructive：`select_next_node(current_node, destination_node, unvisited_nodes: set, distance_matrix)`
  - NCO（POMO/LEHD）：`heuristics(distance_matrix: torch.Tensor)`，用于 attention reshaping
  - DPP：`crossover(parents, n_pop)`（GA 算子）
- 实例 [已核实] https://arxiv.org/html/2402.01145 ：TSP/OP 是 [0,1]² uniform；CVRP demand ∈{1..9}、capacity 50、depot 在中心；OP maxlen 为 3/4/5/8/12（对应 n=50…1000）；MKP 的 value/weight ~U[0,1]；offline BPP capacity 150、item ~U[20,100]（Levine & Ducatelle）；DPP 为 10×10 PDN（Kim et al.）。GLS 在 TSP200 上训练，1200 次迭代。ACO 每个问题 5 个规模、在最小规模上训练。最终测试 64 个 held-out 实例。gap 的参考求解器本次没有读到 [未获取]。
- 论文自带的分类 [已核实]：COP 家族分为 routing（TSP/CVRP/OP）、subset（MKP）、grouping（BPP）、EDA（DPP）；算法框架分为 GLS、ACO、GA、constructive、NCO attention reshaping；评测分为 white-box 和 black-box prompting。

### 5.4 MCTS-AHD（ICML 2025；arXiv 2501.08603）
- 任务 × 框架 [已核实] https://arxiv.org/html/2501.08603 ：
  - Step-by-step construction：TSP（评估 64×N50；测试 N50/100/200 各 1000 个；gap 参考 LKH）、KP（N100, W25；参考 OR-Tools）、Online BPP（Weibull，1k–10k items，W=100/500）、ASP（n=15, w=10；测试 (12,7)…(24,17)）
  - ACO：TSP、CVRP、MKP、offline BPP，沿用 ReEvo 设置（含 black-box 版本）
  - GLS：TSP（KGLS，1200 次迭代；评估用 10×TSP200；测试 TSP100/200 各 1000 个，TSP500/1000 各 64 个）
  - BO：cost-aware acquisition function（Ackley/Rastrigin 训练，另 10 个合成函数测试）
- 仓库 `problems/` 目录：asp_constructive, bo_caf, bpp_offline_aco, bpp_online, car_mountain, cvrp_aco, kp_constructive, mkp_aco, tsp_aco, tsp_constructive, tsp_gls [已核实] https://api.github.com/repos/zz1358m/MCTS-AHD-master/contents/problems
- 分类方式：论文正文分为 NP-hard CO（§4.1）和 "other complex tasks"（§4.2），任务挂在框架下面 [已核实]。

## 6. ALE-Bench（arXiv 2506.09050；Sakana AI × AtCoder）

- 完整版 40 题（AHC 截至 2025-04），lite 版 10 题：ahc008, 011, 015, 016, 024, 025, 026, 027, 039, 046 [已核实] https://huggingface.co/datasets/SakanaAI/ALE-Bench （problem_ids_lite.txt）
- 分类维度（Table A1）[已核实] https://arxiv.org/html/2506.09050 ：Format（Short ≈4 h / Long 1–2 周）、Judge type（batch / **reactive**，即交互式）、top solution methods、**Genre**：
  - Packing：ahc001, 004, 040
  - Routing：ahc002, 005, 006, 009, 027, 028
  - Scheduling：future-contest-2022-qual, ahc044
  - Network：ahc007, 010, 017, 024, 045
  - Game：ahc008, 015, 035, toyota2023summer-final
  - Puzzle：ahc011, 014, 019
  - Partitioning：ahc012, 025, 031, 039, 041
  - Covering：ahc020
  - Planning：ahc021, 026, 032, 033, 034, 038, 042, 046
  - Inference：ahc003, 016, 030
- 指标：相对人类参赛者的 performance（类 Elo，0–3500），推荐使用 average performance。接口为完整程序（C++/Python/Rust），在 `Session` 中提交，scorer 用 Rust 实现 [已核实]。
- 启示：问题是“比赛题”而非经典 COP，没有 gap 和参考求解器，只看相对人类的排名。其 genre 维度（Routing/Packing/Scheduling/Partitioning/Covering）和经典 COP 分类高度重合，另外多出 Game/Inference/Planning/Puzzle 等非经典类。

## 7. LLaMEA / BLADE / IOH（连续黑箱优化）

- LLaMEA（arXiv 2405.20132）[已核实] https://arxiv.org/html/2405.20132 ：生成一个类，`__call__(self, f)` 在 `budget` 次评估内优化 f；问题为 BBOB 24 个函数（经 IOHexperimenter）；搜索时 d=5，测试 d=5/10/20；B=10,000；指标为归一化 AOCC；baseline 为 CMA-ES、CMA-best、DE（另比较了 EoH、random search）。仓库示例的实例化方式为 `namespace[solution.name](budget=1000, dim=5)` [已核实] https://github.com/XAI-liacs/LLaMEA 。`__init__(self, budget, dim)` 签名属于合理推断，原文没有直接写出 [未核实]。
- BLADE（arXiv 2504.20183；GitHub XAI-liacs/BLADE）[已核实] https://github.com/XAI-liacs/BLADE ：
  - 函数集：BBOB（24）、SBOX-COST（24）、MA-BBOB（generator）、GECCO MA-BBOB Competition Instances（1000 个）、HLP（High-Level Properties，generator）
  - 默认 suite：bbob_groups, bbob, ma_bbob, continuous_bbo, alphaevolve_math, combinatorial, default, quick, full
  - real-world 领域：Analysis, AutoML, Combinatorics, Fourier, Geometry, Kernel Tuner, Logistics, Matrix Multiplication via Tensor Decomposition, Number Theory, Packing
  - 论文的能力维度 [已核实] https://arxiv.org/html/2504.20183 ：Generalization（MA-BBOB，推荐 20 train / 50 test）、Problem Class Specialization（SBOX-COST 5 个 group：separable / low-moderate conditioning / high conditioning unimodal / multimodal adequate structure / multimodal weak structure）、Information Exploitation；指标为 AOCC、EAF、ELO；预算为 2000×d
  - photonics（Bragg mirror、ellipsometry、photovoltaic）在论文中提到，README 列表中没有看到 [部分核实]
- 启示：连续域的问题分类按**函数地形性质**（BBOB 的 5 个 group：可分性、条件数、多峰性、全局结构）组织，而不按应用领域组织。这和离散 COP 的“问题定义家族”是两个正交的体系。

## 8. 2025–2026 综述中的分类

- Zhang, Cheng, Yi, Tan, "A Systematic Survey on LLMs for Evolutionary Optimization: From Modeling to Solving"（arXiv 2509.08269，2025-09，最新版 2026-08，IEEE CIM）[已核实] https://arxiv.org/abs/2509.08269 ：按**方法 / 工作流**分类（modeling vs. solving；solving 再按 LLM 角色分为 stand-alone optimizer / low-level component / high-level manager），**不按问题类型分类**。benchmark 分组：modeling 类（NL4Opt, MAMO, NLP4LP, ComplexOR, IndustryOR, OptiBench, OptMath…）；algorithm generation 类（CO-Bench, FrontierCO, HeuriGym, ALE-Bench, LLM4AD）。问题层面只零散出现 "discrete or language-structured" vs. "numerical and high-dimensional continuous"，以及决策粒度 local vs. global [已核实] https://arxiv.org/html/2509.08269
- Liu et al., "A Systematic Survey on LLMs for Algorithm Design"（arXiv 2410.14716，v5 修订于 2026-01）[已核实] https://arxiv.org/html/2410.14716 ：LLM 角色分为 optimizer / predictor / extractor / designer；应用章节分为 5.1 Optimization Algorithms（5.1.1 Combinatorial, 5.1.2 Continuous）、5.2 ML Systems & Data Science（RL, NAS, Prompt Tuning, Graph Learning, Dataset Labeling…）、5.3 Scientific & Symbolic Domains（Symbolic Regression, Chemistry/Biology/Physics, Mechanics）。常用 CO 问题为 TSP, CVRP, BPP, FSSP, cap set, MKP, OP, DPP，以及 hybrid JSSP, SAT, MILP。
- 结论：**目前还没有专门针对“问题”的 taxonomy 综述**（本次检索范围内）。问题分类只散见于各 benchmark（CO-Bench 的 8 类、FrontierCO 的 5 领域、HeuriGym 的 4 领域、ALE-Bench 的 genre、BLADE 的 function group）。

## 9. 其他相关（同样使用 OBP/TSP/CVRP 三件套，仅从搜索摘要获得 [未核实]）
- EoH-S（AAAI 2026，heuristic set design；OBP、TSP、CVRP）https://ojs.aaai.org/index.php/AAAI/article/view/41038/44999
- "Generalizable Heuristic Generation Through LLMs with Meta-Optimization"（ICLR 2026；TSP、CVRP、online/offline BPP）https://arxiv.org/pdf/2505.20881
- InstSpecHH（按问题子类生成并选择启发式；OBPP、CVRP）https://arxiv.org/html/2506.00490v3

---

## 10. 综合

### 10.1 问题出现频次表（✓ 表示出现在该 benchmark 或论文的任务集中）

| 问题 | CO-Bench | FrontierCO | HeuriGym | LLM4AD | FunSearch | EoH | ReEvo | MCTS-AHD | ALE | ASRO | 合计 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| TSP | ✓ | ✓ | | ✓ | | ✓ | ✓ | ✓ | (Routing genre) | ✓ | 8 |
| Online BPP | | | | ✓ | ✓ | ✓ | ✓ | ✓ | | ✓ | 6 |
| CVRP | | ✓ | | ✓ | | (仓库) | ✓ | ✓ | | ✓ | 5–6 |
| Offline/1D BPP | ✓ | | | ✓ | | | ✓ | ✓ | | | 4 |
| MKP / KP | ✓（MKP, MD-MKP） | | | ✓ | | | ✓ | ✓（KP, MKP） | | | 4 |
| Flow shop (FSSP/PFSP) | ✓ | | | ✓ | | ✓ | | | | | 3 |
| Admissible set / cap set | | | | ✓ | ✓ | | | ✓ | | | 3 |
| JSSP / FJSP | ✓（JSSP） | ✓（FJSP） | | ✓ | | | | | | | 3 |
| MIS | ✓ | ✓ | | | | | | | | | 2 |
| Facility location (CFLP/UFLP) | ✓ | ✓ | | ✓ | | | | | | | 3 |
| p-median (CPMP) | ✓ | ✓ | | | | | | | | | 2 |
| Steiner tree | ✓（Euclidean） | ✓（graph STP） | | | | | | | | | 2 |
| OP（Orienteering） | | | | ✓ | | | ✓ | | | | 2 |
| VRPTW / PDPTW | | | ✓（PDPTW） | ✓（VRPTW） | | | | | | | 2 |
| Set cover / partitioning | ✓ | | (crew pairing) | ✓ | | | | | | | 2–3 |
| Crew scheduling / pairing | ✓ | | ✓ | | | | | | | | 2 |
| QAP / Assignment / GAP | ✓（AP, GAP） | | | ✓（QAP） | | | | | | | 2 |
| Max-cut / graph colouring / MDS | ✓（colouring） | ✓（MDS） | | ✓（max-cut） | | | | | | | 各 1 |
| BBOB / 连续黑箱 | | | | （EA, MEA） | | （仓库 bbob） | | （BO CAF） | | | LLaMEA/BLADE 主线 |
| DPP（decap placement） | | | | | | | ✓ | | | | 1 |

- 解读：**TSP、Online BPP、CVRP 是这一领域的“三件套”**，覆盖了 LLM-AHD 方法类论文的大多数（FunSearch → EoH → ReEvo → MCTS-AHD → ASRO / EoH-S / meta-optimization）。agentic 求解器 benchmark（CO-Bench / FrontierCO / HeuriGym / ALE）的问题面要宽得多，但几乎不包含 online 问题。

### 10.2 反复出现的分类维度

1. **应用领域 / 问题家族**（最常见）：Routing、Packing、Cutting、Scheduling、Facility location、Assignment、Graph/Set、Tree（CO-Bench 8 类；FrontierCO 5 领域；ReEvo 的 routing/subset/grouping；ALE 的 genre；HeuriGym 的 EDA/Compilers/CompBio/Logistics）。
2. **算法框架 / 被进化的组件槽位**（方法类论文的核心维度）：constructive（`select_next_node`、`priority`）、ACO heuristic matrix（边或物品先验）、GLS edge penalty（`update_edge_distance`）、GA operator（crossover）、NCO attention bias、BO acquisition、完整 solver（`solve()`）、anytime solver（yield）、metaheuristic class（`__call__(f)`）。LLM4AD 和 ReEvo 都把 **(problem, framework)** 作为任务单位，同一个问题可以有多个接口。
3. **决策时序**：online（OBP，以及 ALE 的 reactive）vs. offline。
4. **变量类型 / 空间**：离散组合 vs. 连续黑箱（BBOB 按地形性质分 5 组），另有符号/方程（SRSD）、控制策略（gym）。
5. **变体修饰符**：capacitated/uncapacitated、constrained/unconstrained、带 TW、open（OVRP）、带 prize/budget（OP）、带 weight restriction、目标函数的 area 版本，以及维度（1D/2D/3D、multi-dimensional、multi-demand）。CO-Bench 和 LLM4AD 的命名里普遍以变体对的形式出现。
6. **实例分布 / 难度**：uniform 合成 vs. 经典库（TSPLIB、CVRPLIB、OR-Library、Taillard、Weibull、Falkenauer、Hard28）；规模分档（ASRO 的 LIB-S/M/L/XL）；结构性难例（FrontierCO hard）。
7. **评测协议**：参考值类型（optimal / BKS / lower bound / 相对人类排名）、时间预算（10 s / 1 h / 每个算法 B 次评估）、单解 vs. anytime。

### 10.3 对我们分类体系的直接建议（推论，非文献结论）
- 问题节点和接口节点分开建模：`ProblemClass`（带继承 TSP ⊂ CVRP ⊂ CVRPTW、OVRP、OP 等变体边）× `Framework/Slot`（constructive-priority、ACO-matrix、GLS-penalty、full-solver……）。适用性判断等于“问题节点是否提供该 slot 所需的输入字段”。LLM4AD 的签名超集关系可以作为模板。
- online 与 offline 作为问题的一级属性：Online BPP 和 Offline BPP 共享 1D-BPP 父类，但 slot 不同（`priority(item,bins)` 与 `heuristics(demand,capacity)->n×n`）。
- 实例分布作为第三个独立维度（ASRO 的 OOD 测试正是沿这个维度展开），不要混进问题类。
- 每个 (problem, instance-set) 记录参考值来源（Concorde / PyVRP / HGS / LKH-3 / lower bound），以免 gap 在矩阵中混用。
