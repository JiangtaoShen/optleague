# ACEvo（v1 名 EALG）精读笔记

> 来源：arXiv 2506.02594 v2 HTML 全文（含附录 A–D）、v1 HTML、abs 页。读取日期 2026-12-09。
> 说明：全文通过 WebFetch 分段读取（正文 + 附录 offset 100000 之后部分）。若有数字需写进论文，请再对照 PDF 核一遍（尤其 Table 1/2/6）。"未提及"指 v2 全文中未找到。

---

## 1. 基本信息

| 项 | 内容 |
|---|---|
| v1 标题 | EALG: Evolutionary Adversarial Generation of Language Model–Guided Generators for Combinatorial Optimization（2025-06-03，19.5 MB） |
| v2 标题 | ACEvo: Adversarial Co-Evolution of Problem Distributions and Solvers for Combinatorial Optimization（2026-08-09，3.4 MB） |
| 作者 (v2) | Ruibo Duan, Yuxin Liu, Haoran Ye, Xinyao Dong, Zhiqiang Xu, Chenglin Fan |
| 作者 (v1) | Ruibo Duan, Yuxin Liu, Xinyao Dong, Chenglin Fan（v2 新增 Haoran Ye、Zhiqiang Xu） |
| 单位 | Seoul National University（Duan, Liu, Dong, Fan）；Peking University（Haoran Ye，ReEvo 一作）；MBZUAI（Zhiqiang Xu） |
| 资助 | 韩国 IITP/MSIT 基金（RS-2025-02214654）+ SNU 新教师启动经费（Acknowledgments） |
| Venue | 未提及；arXiv cs.AI，abs 页无 comments/journal-ref。v2 有 Acknowledgments，像是投稿或录用后的版本，但未写明 |
| 代码 | 未提及；abs 页和正文都没有仓库链接，网络检索也没找到官方 repo |

**v1 → v2 主要变化**
- 改名 EALG → ACEvo；正文结构从 3–7 节平铺改为标准的 Method（3.1–3.3）/ Experiments（4.1–4.4）结构，并新增附录 A–D。
- 问题：v1 只有 TSP_GLS、TSP_ACO、OP_ACO；v2 加了 **CVRP_ACO**（附录 D.5）。
- 基线：v1 用 FunSearch、EoH、KGLS、ReEvo；v2 加了 **LLM-LNS**。
- 实验细节：v1 写着实验细节"provided in the future"，没给 backbone 和超参；v2 补上了 Claude 3.7 Sonnet、pop=10、20 iterations、AMD EPYC 7742、约 $0.05/call（附录 C.1/C.2）。
- 消融与统计：v1 没有消融；v2 有 Sec 4.3 / D.6 消融和 D.3 的 10 次独立运行。
- 新增可视化（Sec 4.4 / D.1 t-SNE/UMAP）、演化过程快照（D.2）、Algorithm 1（D.7）、minimax 形式化（Eq. 4）。
- 结论变化：v1 Table 3 称 EALG 在 9 个 TSPLIB 实例上全部最优（如 pcb442 0.533% vs ReEvo 1.060%）；v2 Table 2 扩到约 60 个 TSPLIB 实例（最大 fl3795），其中**有若干实例不是最优**（见 §4）。

## 2. 问题设定与核心主张

- 设定：LLM 驱动的自动启发式设计（AHD，ReEvo 系的"heuristic function 填空"范式），针对路由类组合优化。现有方法在固定基准分布上演化，可能掩盖求解器弱点（Abstract, Sec 1）。
- 核心主张：让 LLM 同时演化两类可执行程序，即 **heuristic solver** 和 **instance generator**。generator 产出更难的实例，solver 针对它们改进，形成一种自动的 adversarial curriculum（Abstract, Sec 3.2）。形式化为 minimax：min over solver，max over generator，目标是期望 relative hardness（Eq. 4）。
- 声称的贡献（Sec 1）：(1) 用 LLM 全自动协同演化实例和求解器；(2) 基于变异的对抗机制，改写 generator 以产出更难实例；(3) 无人工干预的启发式生成流程；(4) 在多个 CO 任务和 TSPLIB 上做实证。
- 附录 B 自称是"general mechanism"，适用于实例和求解器都能写成可执行程序、且有相对性能反馈的场景；但实验只覆盖路由问题。

## 3. 方法细节

### 3.1 角色
- **Heuristic generator LLM**（system prompt P1）：生成 Python 函数 `heuristics(distance_matrix) -> 同形状边先验矩阵`。base 版本：TSP_ACO 用 `1/distance`，TSP_GLS 直接返回距离矩阵（Sec 3.1, P7–P9）。solver 是 GLS/ACO 框架里的"打分函数"，不是完整算法。
- **Hard-instance generator LLM**（P2）：生成 Python 程序 `hard_instance_generator(...)`，按 12 个规模（n = 20, 50, 100, …, 1000）各返回 shape (64, n, n) 的距离/邻接矩阵批次（P10, Sec 3.1）。
- 两者都当 black-box symbolic programs 处理，选择只看表现反馈（Sec 3.1, App. B）。

### 3.2 双方能看到对方什么
- Solver prompt（P5 mutation）：problem statement、base function、`{reflection}`、`{result}`、func signature，以及当前代码。**没看到 generator 代码**，只在 generator 产出的困难批次上评估（Sec 3.3, App. A.9）。
- Generator prompt（P5/P6）：problem statement、base function、`{mutation}`、`{diagnostic anchor}`，以及 reflection。**`{diagnostic anchor}` 没有定义**。A.10 任务描述说 generator "takes as input a solver"，但 P10 的函数签名只接收 `distance_matrix`，两处说法不一致，论文没解释。
- 结论：两侧之间**没有显式的中介 agent**。信息靠 reflection 文本和标量结果在同一个演化循环里直接传递；有没有刻意的信息隔离，论文**未提及**。

### 3.3 对抗目标与 fitness
- Generator fitness = relative hardness：采样实例上 solver h 的平均代价除以平均参考代价 f*，再减 1（Eq. 2）。期望用 n 个 seed 的 Monte Carlo 平均近似（App. A.2, Eq. 10）。
- **f* 是"optimal or best-known reference cost"（Sec 3.1），但没写参考求解器是什么**。全文没出现 Concorde/LKH/HGS/OR-Tools/Gurobi。对 LLM 自己生成的新分布，"best-known"从哪里来，未说明。这是一个明显的漏洞。
- Solver fitness：在当前 hard batch 上的目标值，并与父代比较；TSP/CVRP 越低越好，OP 越高越好（App. A.8）。
- Generator 选择还有"structural diversity constraints"（Sec 3.3），但**没给公式**。

### 3.4 实例合法性约束
- 显式约束只有输出格式和形状：12 个固定规模，每个规模 64 个实例，规模上限 n=1000（P10）。
- prompt 写"Euclidean distances or generated structural complexity"，暗示可以是非欧距离矩阵。
- D.2 提到演化出的 generator 有"normalization and projection"来保持 metric feasibility。这是 LLM 自发写出来的，不是框架强制的检查。
- 坐标范围、对称性、三角不等式校验、CVRP 需求/容量范围、非法实例惩罚、退化实例检测：**均未提及**。

### 3.5 演化循环（Algorithm 1, App. D.7；Sec 3.2–3.3）
- 维护 solver 种群 H 和 generator 种群 G，**pop size = 10，20 次 co-evolution iteration**（App. C.2）。
- 每轮四个阶段：(1) cross-evaluation：所有 solver 在所有 generator 的批次上评估，选出最难的 generator 和最强的 solver；(2) solver evolution：用 hard batch 和 reflection memory 变异，父子比较，保留高性能且多样的个体；(3) generator evolution：针对一个 "anchor set of solvers" 变异，保留更难且结构多样的个体；(4) 重新算 cross-play，保留更强的 solver 和更难的 generator。先更新 solver，再更新 generator。
- 输出：hard-instance gap 最低的 solver，加 hardness 最高的 generator。
- 变异类型：重写、策略切换、超参调整（Sec 3.3）。crossover 未提及。
- 记忆：只有 **reflection memory**。LLM 对比父子程序写诊断，作为"implicit memory"放进后续 prompt（Sec 3.3）。没有独立的 archive、hall-of-fame 或知识库（D.7）。

### 3.6 理论
- 只有 minimax 形式化（Eq. 4），以及"symbolic co-evolutionary game / emergent curriculum"的叙述。没有收敛性、均衡或博弈论证明。

## 4. 实验

| 项 | 内容 |
|---|---|
| 问题 | TSP_GLS、TSP_ACO、OP_ACO、CVRP_ACO（全是路由问题）；TSPLIB 用于泛化测试 |
| 规模 | 生成实例 n = 20–1000；Table 1 是 TSP400–TSP1000（7 个规模）；TSPLIB 最大 fl3795（Sec 4.2 正文写"up to 2000 nodes"，与表不一致） |
| Train/Test | 没有明确划分；"held-out"或"test set"未提及。Table 1 的 Hard set 是 ACEvo 自己生成的分布 |
| Std 实例 | 正文未给生成方式；D.1 把对照分布称为 isotropic Gaussian，Sec 4.4 称为 conventional Euclidean |
| 基线 | FunSearch、EoH、LLM-LNS、KGLS、ReEvo（Table 1）；TSPLIB 表不含 KGLS；OP/CVRP 只和 ReEvo 比 |
| Backbone | Claude 3.7 Sonnet（App. C.1） |
| 预算 | 约 $0.05/call，pop 10 × 20 iterations；总调用数、总 wall-clock、总花费未给；AMD EPYC 7742 CPU |
| 种子 | 10 次独立运行（随机初始化 + LLM 采样）（App. D.3） |

**主要结果**
- Table 1（TSP，gap %，越低越好）：
  - TSP400 Hard：ACEvo 5.484，KGLS 7.293，ReEvo 7.305，FunSearch 9.997，EoH 10.497。
  - TSP1000 Hard：ACEvo 7.672，KGLS 7.791，ReEvo 7.851。
  - Std 集上 ACEvo 不是最好：TSP400 Std 上 FunSearch 0.738 和 ReEvo 0.806 都低于 ACEvo 0.859；TSP1000 Std 上 KGLS 1.649 低于 ACEvo 1.656。
  - 这一节的结论是"生成分布让基线 gap 从约 1% 涨到 7–13%"（Sec 4.1，"largest gap difference reaching 9%"）。
- Table 2（TSPLIB，GLS）：大实例上有优势，如 rl1889 ACEvo 1.20 vs ReEvo 1.50，fl3795 2.40 vs 2.69。但也有输的，如 a280 0.66 vs ReEvo 0.30，pr264 1.01 vs EoH/LLM-LNS 0.00。正文"consistently lowest"的说法与表格不符。
- Fig 3：固定 ReEvo heuristic 时，ACEvo 实例在 TSP_ACO/OP_ACO/CVRP_ACO 上目标值都更差。只有图，没有数字。
- OP_ACO（Table 4, D.4）：ACEvo heuristic 在 ACEvo 实例上，n=100–1000 都优于 ReEvo。CVRP_ACO（Table 5, D.5）：成本更低，但差距只有约 0.2–1.2。

**消融**（Sec 4.3 / Table 6，10 次运行 mean±std）

| 变体 | hard-instance gap | solver gap |
|---|---|---|
| Full | 10.43±0.19 | 8.10±0.16 |
| w/o adversarial feedback | 7.76±0.44 | 11.43±0.57 |
| w/o reflection | 7.74±0.26 | 10.21±0.34 |
| w/o mutation | 8.62±0.31 | 9.33±0.23 |

结论是 adversarial feedback 贡献最大，其次是 reflection，再次是 mutation。Table 6 caption 写"lower is better"，但对 hardness 列应该是越高越难，口径不清。

**迁移到标准基准**：只有 TSPLIB（TSP_GLS）。OP/CVRP 没有在标准基准（如 CVRPLIB）上测。

## 5. 局限

**作者自述**：无 Limitations 小节，结论里也没写 future work（Sec 5）。

**我们的评估**
1. 参考解 f* 的来源没说清。在 LLM 生成的新分布上，"optimal or best-known"怎么得到、是否可信，未交代，而 hardness 信号依赖它。
2. 没有防 reward hacking 和退化实例的机制。实例合法性只靠形状约束和 LLM 自发的归一化；generator 可以靠非度量、病态距离矩阵来抬高 gap。
3. 评估有自我偏向：Table 1 的 Hard set 是 ACEvo 自己生成的，ACEvo 在上面最好近乎同义反复；没有 train/test 分离，也没有交叉 generator 评估（例如用 ReEvo 或其他方法的分布测 ACEvo solver）。
4. 运行规模小：pop 10 × 20 iterations，没有长时程实验，也没有关于平台期或塌缩的分析。
5. solver 只是 GLS/ACO 里的边先验函数，空间很窄；问题只有路由，没有连续优化，也不生成新的问题形式。
6. 正文和表格多处不一致（"up to 2000" vs fl3795；"consistently lowest" vs a280/pr264；Table 6 口径），没有代码，复现难。
7. OP/CVRP 只和 ReEvo 比，且改进幅度小。

## 6. 逐条对照我们的差异点

| 差异点 | 判定 | 依据 |
|---|---|---|
| (a) LLM mediator 构造双方输入，且信息隔离 | **否** | 只有 generator LLM 和 heuristic LLM 两个角色，通过 reflection、result 和 cross-evaluation 在同一循环中直接耦合（Sec 3.3, D.7）；没有 meta-agent；A.10 甚至称 generator 以 solver 为输入，没有信息隔离设计 |
| (b) reviewer/audit agent 防 reward hacking 和退化实例 | **否** | 没有审计角色；实例合法性只有形状约束（P10），metric feasibility 是 LLM 自发写的归一化（D.2）；未提及 hacking |
| (c) 长时程（数周）在固定外部基准上不塌缩地持续进步 | **否** | 20 iterations × pop 10（C.2）；没有随迭代在 TSPLIB 上的进步曲线；D.2 只有程序快照 |
| (d) 面向用户的决策/benchmark 服务，性能随库规模增长 | **否** | 没有用户侧服务，没有持久知识库；B 节只泛泛谈可推广性 |
| (e) 生成新问题形式；覆盖组合 + 连续优化 | **否 / 部分** | 只在固定问题（TSP/OP/CVRP）内生成实例分布，不生成新的 formulation；没有连续优化。"部分"仅指它确实生成新的实例分布（但这是我们方案的基础，不是差异点） |

**ACEvo 已经占住的点**：LLM 同时演化 solver 程序和 instance-generator 程序、两者对抗、minimax 叙述、生成分布让现有 AHD 方法 gap 变大、对抗训练出的 solver 在 TSPLIB 上更好。

## 7. 威胁等级

**中等（Medium）**；对"对抗式 generator–solver 协同演化"这一核心概念来说是**高**。

理由：ACEvo 是"LLM 协同演化 instance generator 程序 + heuristic 程序"在 AHD 领域的直接先例（v1 2025-06，早于我们）。作者里有 ReEvo 一作，审稿人很可能知道这篇。但它是双角色、短时程（20 iterations）、无中介、无审计、无知识库、无用户服务、只做路由问题，我们的 (a)–(e) 都没被覆盖。另外检索到同方向的 ASRO（arXiv 2601.22896，博弈论 co-evolution，solver vs instance generator）和 MOSAIC（arXiv 2608.07544，specialist heuristics 与实例对抗协同演化）。这两篇进一步压缩了"对抗协同演化"本身的新意，需要单独精读。

**不能再说的话**
- "首次用 LLM 让问题生成器与算法设计器对抗/协同演化"
- "首次提出 LLM 驱动的 adversarial curriculum 用于启发式设计"
- "首次证明 LLM 生成的困难分布能暴露现有 AHD 方法（FunSearch/EoH/ReEvo）的弱点"

**建议引用措辞**
- Related work："ACEvo (Duan et al., 2025) co-evolves LLM-written instance generators and heuristic functions for routing problems via an adversarial minimax objective, over 20 generations with reflection-based memory. It has no mediating agent, no auditing of generated instances, and no persistent knowledge base, and it does not study long-horizon progress."
- 差异化表述的重点：从"对抗本身"转到"可持续的长时程开放式系统"，即中介 + 信息隔离 + 审计 + 累积知识库 + 外部固定基准上的单调进步 + 用户服务。

## 8. 对我们实验设计的启示

- **作为 baseline 是否可复现**：难。没有代码，`{diagnostic anchor}` 和 anchor set 没定义，f* 来源不明。如需比较，只能基于 ReEvo 代码库按 Algorithm 1（D.7）自己复刻（pop 10、20 iter、先 solver 后 generator 交替），并标注为 "ACEvo-style re-implementation"。
- **可复用的基准和指标**
  - TSPLIB 子集（Table 2 约 60 个实例，n 从 51 到 3795）上的 optimality gap，参考 best-known（TSPLIB 官方最优值）。
  - TSP_GLS/TSP_ACO/OP_ACO/CVRP_ACO 这套 ReEvo 任务设置，规模 20–1000。
  - 交叉评估矩阵：所有 solver × 所有 generator 的 gap 矩阵（D.7 phase 1），可以直接拿来展示我们的系统不靠自我偏向。
- **我们要比它做得更好的点**（审稿人会拿来对比）
  1. 明确参考求解器（Concorde/LKH-3/HGS），并报告参考解质量。
  2. 严格分开 train/test generator，并做跨方法分布评估（用 ACEvo 风格的生成分布评估我们的 solver，反过来也做）。
  3. 报告随 wall-clock 和迭代在固定外部基准上的曲线，证明不塌缩。
  4. 审计 agent 拦截了多少非法或退化实例，作为 (b) 的定量证据。
  5. 报告总 LLM 调用数和花费（ACEvo 只给了单价）。
- 消融可以借鉴：w/o adversarial feedback、w/o reflection；我们再加 w/o mediator（直接互看）、w/o reviewer、w/o knowledge base。

## 9. 可引用的关键句

1. "the largest gap difference reaching 9%"（Sec 4.1，基线在生成分布上的退化）
2. Heuristics are "treated as black-box symbolic programs"（Sec 3.1 / App. B）
3. Generator "takes as input a solver, and returns a distance matrix"（App. A.10）

---
相关待读：ASRO（arXiv 2601.22896）、MOSAIC（arXiv 2608.07544）。
