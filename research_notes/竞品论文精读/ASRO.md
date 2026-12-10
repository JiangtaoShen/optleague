# ASRO 精读笔记：Game-Theoretic Co-Evolution for LLM-Based Heuristic Discovery

> 阅读来源：arXiv HTML v2（https://arxiv.org/html/2601.22896v2，正文和附录 A–I 全文）、arXiv abs 页、ICML 2026 virtual poster 页。OpenReview 页面被浏览器验证拦截，没有读到。
> 阅读日期：2026-12-09。下文的 § 编号均指论文 v2 的章节编号。"未提及" 表示论文正文和附录都没有写。

---

## 1. 基本信息

| 项 | 内容 |
|---|---|
| 标题 | Game-Theoretic Co-Evolution for LLM-Based Heuristic Discovery |
| 方法名 | ASRO（Algorithm Space Response Oracles），实例化为 ASRO-EoH 和 ASRO-ReEvo |
| 作者 | Xinyi Ke, Kai Li（通讯）, Junliang Xing, Yifan Zhang, Jian Cheng |
| 单位 | 中国科学院自动化研究所 C2DL；中国科学院大学；清华大学；AiRiA（HTML 首页作者信息） |
| 版本 | v1：2026-01-30；v2：2026-02-09（当前版本，两版大小都是 1,222 KB）。v1 与 v2 的差异没有逐项比对 |
| Venue | **ICML 2026 Poster，已核实**：ICML virtual 页 https://icml.cc/virtual/2026/poster/60545，海报场次为 2026-07-07 14:00–15:45 KST。该页链接到 OpenReview `z9x30tqLUV`（OpenReview 本身被验证页拦截，没有读到 reviews）。arXiv 的 comments 字段没有写 venue，HTML 的 keywords 写有 "Machine Learning, ICML" |
| 代码 | **没有找到**。arXiv 页、HTML 全文和 ICML 页都没有代码链接，GitHub 搜索也没有结果（截至 2026-12-09） |

相关前作：§2.2 提到 EALG（solver 与 instance 的 self-play），并批评它没有持久的 strategy set。EALG 也是我们需要精读的竞品。

---

## 2. 问题设定与核心 claim

- **问题**：LLM-based AHD（EoH、FunSearch、ReEvo、AlphaEvolve）大多是 "evaluator-static" 的，即在固定实例分布上评估和进化，因此容易过拟合，泛化也有上限（§1、§2.1）。
- **核心 claim**：把 AHD 建模成 solver program 与 instance-generator program 之间的**两人零和博弈**，用 PSRO 风格的 "solve-and-expand" 循环让双方共同进化。双方各维护**只增不减的 strategy pool**，用 meta-strategy（博弈均衡的混合策略）作为对手，由 LLM 生成 approximate best response（§3、摘要）。这样做的效果是用自适应、自生成的 curriculum 取代静态评估。
- **贡献**（§1）：(i) program-space 两人零和博弈形式化以及 PSRO 循环；(ii) 持久 strategy pool 加 equilibrium meta-strategy；(iii) oracle-agnostic，搜索机制可以替换，例如 EoH 或 ReEvo；(iv) 在 OBP、TSP、CVRP 上验证。

---

## 3. 方法细节

### 3.1 博弈形式化（§3.2）
- **Players**：solver 与 generator。
- **Solver strategy space**：可执行 program，只实现**固定领域求解框架内的启发式决策逻辑**，框架本身不变（§3.2；附录 E–G）。
  - OBP：`score(w, r)`，为每个可行 bin 打分，在固定的 online packing 框架中使用（附录 E）。
  - TSP：`update_edge_distance(...)`，即 Guided Local Search（2-opt + relocate）中的边距离更新规则，禁止原地修改（附录 F）。
  - CVRP：`select(current_node, depot, unvisited_nodes, rest_capacity, demands, distance_matrix)`，在贪心构造路线时返回下一个节点（附录 G）。
- **Generator strategy space**：可执行 program，定义一个随机实例分布，采样得到实例（§3.2）。
  - OBP：`generate_instances(seeds, capacity, num_items)`，item size ∈ [1, capacity−1]（附录 E）。
  - TSP：`generate_instances(seeds, n_cities)`，坐标 ∈ [0,1]²（附录 F）。
  - CVRP：每个实例返回一个 dict，包含 depot、customers（坐标 ∈ [0,100]²，需求为正整数）和 vehicle_capacity（附录 G）。
  - **要点：问题 formulation 固定，generator 只能在同一问题类型、同一接口和同一规模内改变实例分布。**训练规模是固定的（§4.2.2 写的是 "limited to the same problem size"），具体数值未提及。
- **Payoff**（Eq. 2–3）：normalized reference gap 定义为 gap(s,x) = (V(s,x) − v*(x)) / v*(x)，U(s,g) = E_{x∼g}[gap]。solver 最小化 U，generator 最大化 U。是否做 clipping 或其他归一化未提及。
- **Reference solvers**（§4.2）：
  - OBP：OR-Tools CP-SAT 能证明最优时用最优值，否则用 Martello–Toth lower bound。
  - TSP：Concorde。
  - CVRP：固定时间预算下的 PyVRP，属于启发式参考值，不保证全局最优。
  - 注意：TSPLIB 上出现负 gap，例如 TSP225 为 −0.901、U159 为 −0.010（附录 F，Table 5）。说明部分评测用的参考值不是最优值，或者坐标和距离的处理方式与 BKS 不同。

### 3.2 PSRO 循环（§3.5，Algorithm 1；附录 A）
每轮迭代：(1) 对当前两个 pool 的所有 (s,g) 配对评估，更新 restricted payoff matrix（Eq. 4）；(2) 用 meta-solver 计算双方的 mixed meta-strategy σ_s、σ_g；(3) solver oracle 针对 σ_g 生成一个新 solver（ABR），generator oracle 针对 σ_s 生成一个新 generator；(4) 把两个新 program 并入各自的 pool，pool 只增不减。共迭代 T 轮，输出最终的两个 pool。

### 3.3 Meta-strategy solver（§3.3；附录 A）
- 对 restricted zero-sum game 近似求解 minimax，可以用**线性规划**（附录 A 给出了两人零和 LP），也可以用 **no-regret dynamics（如 multiplicative weights）**。
- 正文实验具体用的是 LP 还是 MW，我们没有找到明确说明。复现时需要自己定。

### 3.4 LLM best-response oracle（§3.4；附录 B）
- **实例化方式**：ASRO-EoH 是一个有界的 EoH 式进化搜索。种群大小为 K，第一轮初始化，之后每轮 warm-start。每次 oracle 调用跑 R 轮。算子有 I1（初始化）、E1（多样化探索）、E2（共享思路重组）、M1（语义改进）、M2（调参）、M3（简化剪枝）。选择时兼顾 BR 目标上的表现和种群多样性，最后返回 BR 目标下表现最好的 program（§3.4，附录 B 中的 Algorithm 2）。
- **LLM prompt 的内容**（附录 B 的 Figure 5，以及附录 E–G）分五段：任务描述、算子专属 prompt、期望输出（先写 thought，再写固定签名的 Python 函数）、notes（确定性、不额外 import、格式严格）、parent heuristics（**同一方**父代的 thought 和 code）。
  - solver prompt 有 I/O 规范和 scale-invariance 指引。
  - generator prompt 要求生成 "structured, non-random" 的序列（OBP）、"geometrically deceptive" 的实例（TSP），以及带自检的有界重采样（CVRP，自检内容为需求总和、容量可行性和空间分布）。
  - generator 的任务描述只泛泛提到对手是 "mixed pool of heuristic solvers"。
- **关键结论：LLM 看不到对手的 code、实例、meta-strategy 权重或分数。**对手信息**只通过 fitness 评估进入**：候选在 σ_{−i} 加权下的平均 gap 作为适应度，即对每个对手策略估计 n_I 个实例的 gap，再按 σ 加权（附录 B）。这是我们阅读模板后的判断，论文没有明说 "the LLM does not see the opponent"。
- **Oracle-agnostic**：可以换成 ReEvo 式搜索，即 ASRO-ReEvo（§3.4，§4.4，附录 H 的 Table 8）。

### 3.5 Pool 管理
- pool 只增不减，新策略直接并入（§3.5）。论文没有剪枝、去重或容量上限机制（未提及）。
- 为稳定早期训练，每轮训练实例中固定有一部分（min-ratio）来自 base generator：OBP 0.3、TSP 0.4、CVRP 0.3（§4.1，附录 D）。base generator 分别是 OBP 的 Weibull、TSP 的 uniform，以及 CVRP 的 uniform [0,100]² 坐标加 [1, Q/3] 需求（§4.2）。

### 3.6 Generator 有效性约束（附录 C、G）
- 所有评估任务都有 timeout，失败会被 "isolated and penalized"（附录 C）。solver 会预处理一次（编译或验证）。
- **没有通用的实例 validity checker 或 reviewer**。只有 CVRP 的 generator prompt 要求 LLM 在生成代码里写自检，即需求总和、容量可行性、空间分布，并做有界次数的重采样（附录 G）。其余约束只来自接口（如 item size 范围、坐标范围）。
- generator 本来就以最大化 gap 为目标，退化实例（如不可行或极端病态的实例）怎么防，论文没有讨论（未提及）。

### 3.7 理论
- **没有定理或证明**。附录 A 只是 PSRO 的设定。§3.5 没有收敛保证、复杂度分析，也没有讨论 approximate BR 下 PSRO 的性质是否还成立。
- 实证上用 exploitability 和 Approximate NashConv（ANC = Exp_s + Exp_g）观察收敛，结论是 ANC 总体下降、exploitability 有界（§4.1、§4.3，Fig. 3）。

---

## 4. 实验

### 4.1 设置（§4.1，附录 D）
- **LLM**：DeepSeek-V3.2，temperature 1（solver 和 generator 都用它）。
- **迭代轮数**：**T = 8，已确认**（§4.1）。
- **超参**（附录 D 的 Table 4，列依次为 K、R_s、R_g、n_I、min-ratio）：OBP 20/4/2/2/0.3；TSP 10/2/2/3/0.4；CVRP 10/2/2/5/0.3。n_I 是每个 generator 评估时采样的实例数，**非常少，只有 2–5 个**。
- **预算**：论文没有报告 LLM 调用次数、token、费用、硬件或单次运行的 wall-clock（未提及）。唯一的数字是附录 H.4 中等时间对比用的 **2200 s wall-clock**。
  - 以下是**我们的估算**，非论文数据：附录 D 说每次 BR 调用每个算子生成 R×K 个候选。按 TSP 的 R=2、K=10，每个算子 20 个候选，约 5 个算子，即每方每轮约 100 次 LLM 调用，乘以 2 方再乘以 8 轮，约 1.6k 次调用，加上初始化。量级在小时级，远远不到周级。
- **Seeds**：Fig. 3 的稳定性分析用了 **5 次独立运行**，只在每个任务最难的 benchmark 上做。**主表的运行次数和方差未提及**，看起来是单次运行。
- **测试用的 solver 怎么选**（是 pool 中最后一个、最好的一个，还是 meta-strategy 加权）：未提及。

### 4.2 问题与 benchmark（§4.2）

| 问题 | 求解框架（固定） | 训练分布 | 测试集 | 参考值 | Baselines |
|---|---|---|---|---|---|
| OBP | online packing + priority `score` | Weibull base 加进化出的 generator | Falkenauer U、Falkenauer T、Hard28（random / size-ascending 两种到达顺序）、Weibull | CP-SAT 或 MT lower bound | First Fit、Best Fit、EoH |
| TSP | GLS（2-opt + relocate） + edge update rule | uniform base 加进化出的 generator，规模固定（具体值未提及） | uniform 100 节点，TSPLIB 共 71 个实例，按规模分为 S（≤200）、M（201–500）、L（501–1000）、XL（>1000） | Concorde | NI、FI、EoH |
| CVRP | 贪心构造 + `select` | 坐标 uniform [0,100]²，需求 [1,Q/3] | CVRPLib 的 A、B、E、F、M、P、X 族 | PyVRP（限时） | NN+2-opt、PI、EoH |

训练实例规模（TSP 的 n、OBP 的 item 数、CVRP 的客户数）：**未提及**。

### 4.3 主结果（§4.3，Tables 1–3，gap %，越低越好）
- **OBP**（Table 1）：ASRO-EoH 与 EoH 对比，F-U 4.53 vs 5.00，F-T 7.11 vs 12.11，Hard28-R 8.06 vs 8.40，**Hard28-SA 12.45 vs 40.02**，Weibull 1.20 vs 1.56。
- **TSP**（Table 2）：ASRO-EoH 与 EoH 对比，LIB-S 0.21 vs 0.77，LIB-M 0.49 vs 1.99，LIB-L 1.43 vs 3.40，LIB-XL 3.00 vs 4.20，Uniform 0.05 vs 0.27。
- **CVRP**（Table 3）：ASRO-EoH 与 EoH 对比，A 16.85 vs 20.19，B 10.49 vs 12.22，E 20.21 vs 41.83，F 28.71 vs 59.78，M 22.45 vs 54.22，P 19.45 vs 23.68，X 13.65 vs 25.71。CVRP 的绝对 gap 很大，因为 solver 只是贪心构造，参考值是 PyVRP。
- **Case study**（Fig. 4，OBP）：第 5 轮时 generator 的 meta-strategy 集中在 g4。g4 生成的序列前期容易装、后期留下碎片化容量，solver oracle 随后给出针对它的 s5。

### 4.4 消融（§4.4，附录 H、I）
- **Table 6（TSP）**：EoH 为 0.77/1.99/3.40/4.20/0.27；**EoH+SP（self-play，双方 pool 大小都限制为 1，只用最近一个策略，即 memoryless）为 0.30/1.06/2.22/3.50/0.22**；EoH+DA（五族固定混合分布：uniform 30%、cluster 25%、grid-jitter 15%、annulus 15%、two-scale 15%）为 0.44/1.17/2.03/3.66/0.28；ASRO-EoH 为 0.23/0.67/1.73/2.82/0.06。
  - 注意：**Table 6 中 ASRO-EoH 的数字和 Table 2 不一致**（例如 LIB-M 一处是 0.67，一处是 0.49；LIB-XL 一处是 2.82，一处是 3.00）。Table 6 与 Table 7 的 DeepSeek 行一致，论文没有解释，可能是不同的运行。这能说明单次运行的方差不小，可以作为质疑点。
  - 解读：self-play 本身就能带来大部分提升（以 LIB-S 为例，EoH 0.77、SP 0.30、ASRO 0.23）。pool 加 meta-strategy 的增量主要体现在 M、L 规模上。
- **Table 7（backbone，TSP，在 ASRO 中替换 LLM）**：Gemini 0.23/0.45/0.96/2.45/0.06；GPT-5 mini 0.21/0.47/1.39/2.53/0.10；GPT-5 nano 0.26/0.69/2.38/3.68/0.10；LLaMA-3-8B 0.31/1.01/3.00/4.33/0.20。LLaMA-3-8B 版本在大多数设置上优于用 DeepSeek 的 EoH。
- **Table 8（ReEvo oracle）**：ReEvo 为 0.38/1.35/2.25/3.65/0.38，ASRO-ReEvo 为 0.30/1.19/2.06/3.53/0.07。提升幅度明显小于 EoH 版本。
- **Table 9（等 wall-clock，2200 s，TSP）**：EoH 为 0.769/1.985/3.399/4.201/0.270，ASRO-EoH 为 0.319/0.936/2.417/3.993/0.117。在 XL 上差距很小。
- **附录 I（敏感性）**：solver 性能在 R_s=2 时基本饱和，generator 的深度适中即可。min-ratio 太小会不稳定，太大会削弱 co-evolution 的效果。
- **标准 benchmark 泛化**：TSPLIB 和 CVRPLib X 都在主表中（Tables 2–3），附录 F 的 Table 5 给出 TSPLIB 逐实例结果。注意训练规模固定，所以 TSPLIB 上的结果本身就是跨规模泛化。

---

## 5. 局限

### 5.1 作者自述（§5）
- 最优值往往拿不到，gap 是相对 bound 或限时解计算的，这会给 meta-game 引入估计噪声。
- 未来工作：multi-objective 或 regularized meta-game、teacher–student curriculum，以及组合优化以外的应用。
- §5 还承认用额外计算换取鲁棒性，开销靠并行和批量评估摊销。

### 5.2 我们的评估（弱点）
1. **时间尺度很短**：只有 T=8 轮，pool 最多约 9 个策略，没有长程（几天或几周）的证据，也没有讨论超过 8 轮后是否会 collapse、饱和或循环。
2. **评估噪声大**：n_I 只有 2–5 个实例，参考值是近似的，还出现了负 gap。主表看起来是单次运行（Table 2 与 Table 6 不一致就是证据），没有给出方差。
3. **没有防 reward hacking 和退化实例的机制**：generator 以最大化 gap 为目标，只靠接口范围、timeout 惩罚和 LLM 自己写的自检（仅 CVRP）来约束，没有独立的审查者。
4. **搜索空间很窄**：solver 只是固定框架中的一个打分或更新函数，generator 只是同一问题、同一规模下的实例分布，不生成新的问题 formulation。
5. **只覆盖组合优化**：OBP、TSP、CVRP，没有连续优化。
6. **信息流是纯数值的**：对手只通过 σ 加权的 fitness 影响搜索，LLM 无法理解对手为什么强或弱。
7. **没有知识积累和用户服务**：没有 knowledge base，也没有面向用户的推荐或 benchmark 功能。
8. 没有公开代码，预算（token、费用）也没有完整报告。
9. 测试时用哪个 solver 没有说明（pool 中最后一个、最好的一个，还是混合）。

---

## 6. 逐条对照我们的差异点

| 差异点 | 判定 | 证据与说明 |
|---|---|---|
| **(a) LLM mediator 为双方构造输入，并做信息隔离** | **部分（形式上有，实质上没有）** | ASRO 中双方也**不直接交互**，两个 oracle 互相看不到对方的 code（附录 B 的 Figure 5 模板只含同方 parents）。中介是**非 LLM 的数值组件**：payoff matrix 加上 LP/MW 算出的 meta-strategy σ，σ 决定 fitness 的加权（§3.3–3.4）。**这个 meta-solver 可以被审稿人说成是 "mediator"**：它汇总双方信息（payoff matrix），并决定每方面对的对手分布。不同之处在于：它不是 LLM，不构造 prompt 或输入内容，不做语义层面的信息塑形，也不是有意设计的信息隔离（隔离只是 EoH 模板的副产品）。我们的贡献必须表述为"由 LLM 主动构造双方输入"（例如挑哪些实例或代码、写什么分析、隐藏什么），并且要用 ASRO 式的 σ 加权作为消融来证明增益 |
| **(b) reviewer/audit agent 防 reward hacking 和退化实例** | **否** | 只有 timeout 加失败惩罚（附录 C）和 CVRP generator 的自检提示（附录 G），没有独立审查 agent，也没有讨论 reward hacking |
| **(c) 长程（周级）不崩溃，并在固定外部 benchmark 上持续进步** | **否（只有一半）** | 外部 benchmark 用了（TSPLIB、CVRPLib、Falkenauer、Hard28），但只有 T=8 轮（§4.1），只给 ANC 和 exploitability 曲线（Fig. 3），没有把外部 benchmark 当作随时间变化的曲线来报告，也没有长程实验。我们可以 claim 长程，但"在外部 benchmark 上评估自博弈"本身不新 |
| **(d) 面向用户的决策和 benchmark 服务，性能随库规模增长** | **否** | 完全没有。不过，ASRO 的最终 generator pool 本身就是一个"对抗性测试集"，审稿人可能会说"用 generator pool 来 benchmark 用户算法"只是 trivial extension。我们需要用用户场景实验和"库规模–性能"曲线来体现差异 |
| **(e) 生成新问题 formulation，覆盖组合与连续优化** | **否** | generator 只改变固定问题、固定接口、固定规模下的实例分布（§3.2，附录 E–G），三个任务都是组合优化，§5 把"组合优化以外"列为未来工作 |

**对 "mediator" 问题的直接回答**：在 ASRO 中，每方 LLM 看到的只有任务描述、接口、自己一方的 parent 代码和 thought，再加上一句泛泛的"对手是一组 solver 混合"（generator 侧）。对手的 code、实例、分数和权重都看不到。唯一的信息塑形组件是 **meta-strategy solver（LP/MW）加 σ 加权的 fitness**。它是数值层面的"对手分布选择器"，**会被审稿人拿来和我们的 mediator 比较**，所以我们必须把它作为直接的消融对照。

---

## 7. 威胁等级

**中到高（对我们的"自博弈"框架层面威胁高，对系统层面的差异点威胁中低）。**

理由：ASRO 已经在 ICML 2026 正式发表，内容是"LLM 生成的 solver program 与 LLM 生成的 instance-generator program 做零和自博弈，带持久 pool 和均衡 meta-strategy，用于 AHD，在 TSPLIB 和 CVRPLib 上提升泛化"。这正好占据了我们 idea 的核心骨架。它还和 EALG 一起覆盖了 "self-play AHD" 这个叙事。我们剩下的创新空间在于系统层面：LLM mediator、审查 agent、长程运行、知识库、用户服务、新 formulation 和连续优化。这些 ASRO 都没有做，但审稿人可能认为它们是工程上的扩展，所以必须有消融和实证支撑。

**我们不能再 claim 的：**
- "首个把 LLM-based AHD 建模为 solver 与 generator 对抗或自博弈的工作"（ASRO 和 EALG 都在先）。
- "首个用 generator 自动生成 curriculum 来替代静态评估集的 LLM-AHD 工作"。
- "首个在 AHD 中维护双方持久 strategy pool 或混合对手分布的工作"。
- "首个证明对抗训练能提升 TSPLIB、CVRPLib 泛化的 LLM-AHD 工作"。
- 不能把"双方不直接交互"本身当作新意（ASRO 中双方本来也不直接交互）。

**引用时的写法建议：**
- 正面定位："ASRO (Ke et al., ICML 2026) casts LLM-based heuristic discovery as a two-player zero-sum game between solver and instance-generator programs, solved with PSRO over growing strategy pools."
- 区别表述：强调 ASRO 的对手信息只通过数值 meta-strategy 加权 fitness 传递，双方 LLM 都看不到对手内容；它运行 T=8 轮，没有审查机制，只在固定问题 formulation 下改变实例分布，只覆盖组合优化。
- 避免贬低性的说法，不要说它是 "toy"。可以客观写 "short-horizon (8 iterations)" 和 "instance distributions within fixed formulations"。
- 同时引用 EALG，作为没有持久 strategy set 的 self-play 前作（ASRO §2.2 自己就是这样定位 EALG 的）。

---

## 8. 对我们实验设计的启示

### 8.1 作为 baseline 是否可复现
- **没有官方代码**，必须自己复现。复现难度不高：EoH 有开源实现，ASRO 等于 EoH 加上 payoff matrix、LP meta-solver 和 generator oracle。附录 B–G 给出了接口签名、prompt 结构和超参（Table 4），附录 A 给出了 LP 形式。
- 需要自己决定的部分：训练规模、正文用的是 LP 还是 MW、测试时选哪个 solver、主表的运行次数。这些都要在我们的论文里写明 "our reimplementation"。
- 建议同时报告 ASRO 论文中的原始数字（直接引用 Tables 1–3）和我们复现得到的数字。

### 8.2 为保证可比性应复用的东西
- **任务和框架**：OBP（priority `score`）、TSP（GLS + `update_edge_distance`）、CVRP（贪心构造 + `select`），沿用相同接口，这样我们的 solver 能直接和 Tables 1–3 比较。
- **Benchmark**：Falkenauer U/T、Hard28（random 和 size-ascending 两种顺序）、Weibull；TSPLIB 71 个实例，按 S/M/L/XL 分组；CVRPLib A/B/E/F/M/P/X。
- **指标**：normalized reference gap，参考值用 CP-SAT/MT LB、Concorde 和限时 PyVRP。exploitability 和 ANC 也可以作为博弈收敛指标一并报告。
- **协议**：等 wall-clock 对比（参考 Table 9 的 2200 s 做法），换 backbone 测试（Table 7），换 oracle 测试（ReEvo）。**我们应该加上 ASRO 缺失的内容**：多 seed 加置信区间、token 和费用统计、随运行时间变化的外部 benchmark 曲线、超过 8 轮的长程运行。

### 8.3 用 "ASRO 式 LP meta-strategy" 作为 mediator 的消融
- **变体 M0（ASRO-style）**：去掉 LLM mediator，改为维护双方 pool 的 payoff matrix（每对 (s,g) 用 n_I 个实例的平均 gap），用 LP（附录 A 的 minimax LP，例如 `scipy.optimize.linprog`）或 MW 求 σ_s、σ_g。每方的输入**只包括**自己一方的 parents 加上按 σ_{−i} 加权的 fitness，不给对手内容，与 ASRO 一致。
- **变体 M1（数值加语义）**：σ 仍然用 LP 求，但由 LLM mediator 根据 σ 挑选和解释对手信息（例如 σ 权重最高的 generator 产生的困难实例特征、solver 的失败案例摘要），用来构造 prompt。
- **变体 M2（我们的完整 mediator）**：由 LLM 决定对手分布和输入内容，带信息隔离策略。
- **再加 self-play（pool 大小为 1）和 static（只用 base generator）两个下界**，与 ASRO 的 Table 6 对齐。
- 对比维度：外部 benchmark gap 随时间的变化，以及在相同 token 或 wall-clock 预算下的表现、多 seed 方差、长程是否崩溃或循环、generator 退化实例的比例（需要配合审查 agent 的消融）。

---

## 9. 可引用的关键句（均短于 15 词）

1. 摘要："reframes heuristic discovery as a program level co-evolution between solver and instance generator."
2. §2.2（对 EALG 的评价）："its self-play formulation does not explicitly maintain a persistent strategy set on either side."
3. §5（局限）："Such approximations introduce estimation noise into the meta-game."
