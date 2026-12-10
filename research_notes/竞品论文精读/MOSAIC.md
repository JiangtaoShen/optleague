# MOSAIC 精读笔记（ICML 2027 新颖性分析用）

> 来源：arXiv HTML v1 全文，含附录 A–K（https://arxiv.org/html/2608.07544v1），以及 abs 页和 HuggingFace Papers 页。阅读日期 2026-12-09。
> 文中 §x 指论文章节，App. X 指附录。原文未写的内容一律标"未提及"。

---

## 1. 基本信息

| 项 | 内容 |
|---|---|
| 标题 | MOSAIC: Adversarial Co-evolution of Specialist Heuristics and Problem Instances for LLM-based Automated Heuristic Design |
| 作者 | Oguzhan Gungordu, Siheng Xiong, Faramarz Fekri |
| 单位 | Georgia Institute of Technology（三位作者同属） |
| 日期/版本 | 只有 v1：2026-07-31（arXiv:2608.07544，cs.NE + cs.AI） |
| Venue | 未提及（abs 页无 Comments 和 Journal-ref，HF 页也没有） |
| 代码 | 未提及。正文和附录都没有代码发布声明，abs 页和 HF 页也没有仓库链接，网页搜索也没找到 GitHub 仓库 |

## 2. 问题设定与核心主张

- **设定**（§2.1）：标准的 LLM-based AHD。heuristic 是一个可执行程序，把 instance 映射为可行解；性能是数据集上的期望负 cost。传统 AHD 在固定训练集上只求一个平均最优的 heuristic。
- **作者指出的缺陷**（§1）：
  1. 由 No Free Lunch，不存在单一占优的 heuristic，LLM 进化出的 heuristic 泛化差；
  2. 标量 better/worse 反馈没有方向信息，而且 reflection 只用一轮就丢弃；
  3. ISA 和进化式 instance 生成都是在冻结的 solver 上做事后分析。
- **核心主张**：在一个按结构化 instance feature 索引的 QD grid 上，让 instances 和 specialist heuristics 对抗式 co-evolve。instance 负责暴露弱点，heuristic 负责专精新暴露出的区域。最后用贪心法抽出一个紧凑互补的 portfolio。作者称它在不同问题、规模和 backbone 上都优于 SOTA LLM-AHD；co-evolved instances 的 coverage 和 discrimination 也高于进化式 instance 生成 baseline（Abstract，§1 contributions）。
- **自称贡献**（§1）：
  - "first grid-based AHD framework"，co-evolve instances 与 heuristics；
  - contrastive multi-directional reflection，用 decision tree 锚定每个 parent 胜出的区域；
  - archive 作为 persistent memory（specialists + 代表 instances + localized insights）；
  - 实验。

## 3. 方法细节

### 3.1 QD archive（§2.3，App. C 表 5）
- **维度**：d = 2（App. C）。
  - TSP：fraction of distinct distances × 3-NN 图的 strongly connected components 数（n = 50 时 470 个 cell）。
  - KP：value–weight correlation × capacity tightness（100 cells）。
  - CVRP：capacity tightness × demand–depot correlation（100 cells）。
  - 特征敏感性：TSP 换成另一组特征对（distance span × weak-component size），结果在统计上无差异（App. E）。
- **离散化**：integer 特征一个取值一个 cell；continuous 特征分 R = 10 个等宽 bin，超出范围的 clamp（§2.3）。特征范围按定义和 instance size 解析推出（§2.2）。
- **每个 cell 存什么**：
  - 一个 specialist heuristic（代码）；
  - 一组 localized natural-language insights；
  - 最多 M = 3 个代表 instance；
  - 一个 update counter。
  - 至少有一个代表 instance 的 cell 才算"filled"（§2.3）。
- **替换规则**：候选在该 cell 的 instances 上平均性能更高，就替换 incumbent（§2.3，Alg. 9 要求严格更优）。
- **Cube**：沿每个轴取约 ρ = 40% 分辨率的轴对齐邻域，不够时扩张，直到包含 ≥ T = 64 个 filled cell。cube 用作局部评估范围，也用作 mutation 时 insight 检索的范围（§2.3，App. H）。

### 3.2 Instance generator（§3.3，App. K）
- **形式**：LLM instance-evolver 针对每个 pair、每个方向写一个可执行 operator，函数签名为 `generate_and_transform_instances(instances, n_cities, n_instances)`。
  - generate mode：种子数少于目标数时，从种子生成新 instance（最多 50 个）；
  - transform mode：其余情况，做小幅增量结构变换。示例回答用了 rotation、mild warp 和 jitter（App. K）。
- **有效性约束**（App. K prompt）：
  - 只能用 numpy 和 math；
  - 形状必须正好是 (n_cities, 2)；
  - 返回数量必须正好是 n_instances；
  - 坐标 clip 到 [0, 1]；
  - 避免脆弱或已废弃的 numpy 操作。
  - 除此之外，未提及针对退化或无效 instance 的检查。唯一的"过滤"是 decision-tree leaf 验证：保留 leaf winner 确实胜出的 instance。这检验的是区分度，不是有效性。
  - 附录 K 给出的模板是 TSP 形式；KP/CVRP 的 evolver 模板未提及。
- **进化循环**（§3.3，Alg. 4）：
  - 最多 G = 10 代，保留 margin 最高的 top-50，做 (μ+λ) 选择；
  - margin 连续 S = 5 代停滞时早停，margin 达到 2 时也停止。

### 3.3 Hardness / discrimination 目标（§2.4，§3.3，App. G）
- **形式化目标**：
  - heuristic 侧最大化所有 filled cell 的性能之和（Eq. 4）；
  - instance 侧追求 coverage（filled cell 比例）和 discrimination（同一 instance 上最好与最差 heuristic 的差距，Eq. 5）；
  - 两者合成 minimax（Eq. 6），coverage 项权重为 λ。
- **实际操作化**：用 heuristic pair 之间的 cost-ratio margin（Eq. 8）。先朝"让 A 难、让 B 易"的方向进化 instance，再朝反方向进化。
  - 某个方向上没有任何 instance 的 margin ≥ 1：判为 **dominated**，另一方是明确赢家；
  - 否则判为 **discriminated**。
- App. G 指出：均匀地难的 instance 也能最小化总和，所以改用 pairwise margin。这一点与我们的"degenerate instance"问题相关。

### 3.4 交替流程（§3，Alg. 1）
每轮迭代 5 个阶段：
1. **SelectPairs**：计算每个 heuristic 在归一化 grid 坐标下的 centroid，保留最远的 20 对未分析 pair，按 inverse rank 采样 N_pair = 10 对（§3.2）。
2. **InstanceSpaceAnalysis**：做双向 instance 进化。discriminated 的 pair 在合并后的 instances 上按 winner 标签拟合浅层 decision tree（D_max = 3），得到"区域→赢家"规则（§3.3，Alg. 3）。
3. **Grid update + reflection**：
   - dominated：赢家直接接管输家的 cells，不重新评估；进化出的 instance 用来扩展 grid。
   - discriminated：逐 leaf 验证 instance，放入 cell，在赢家更优的 cell 替换 specialist（§3.4，Alg. 5）。
4. **Crossover**（每个 pair 一次）。
5. **N_pair 次 region-aware mutation**。
- 初始化：从初始数据集（64 个训练 instance）播种 grid；用 LLM 生成 N_init = 20 个初始 heuristic，每个 cell 取最优者（§3.1）。
- 总预算 E_max = 300 次 heuristic 评估（表 5）。

### 3.5 每次 LLM 调用看到什么（App. K）
- **Init**：problem description、function description、signature；要求设计一个独特的 selection rule，并保证决策合法、边界情况稳健、有效率保护。只输出 Python 代码。
- **Instance evolver**：problem context、两个 heuristic 的代码、方向（对谁更难、对谁更易）。
- **Reflection**：两个 parent heuristic；要求说明各自机制并提出改进。输出严格 JSON，含 3 条 insight（H1、H2、crossover），每条 35–55 词，自包含，不能出现变量名和特征名；crossover insight 是加性 blend。dominated pair 只输出 1 条 global reflection。
- **Crossover**：两个 parent 代码 + crossover insight；输出一个加性 scoring formula，函数名带 `_v2` 后缀。
- **Mutation**：最多 L = 2 条检索到的 insight + 待变异代码；要求真正修改，不能是近似拷贝或只改常数。
- LLM **看不到**：feature 数值、grid 状态、cell 坐标。prompt 明确禁止写特征名，所以区域信息只通过 insight 文本间接传递。（这是根据 App. K 的输入列表推断的，原文没有单独说明。）

### 3.6 Insights 的写入与复用（§3.4–3.5，Alg. 8）
- **写入**：存到所有收到已验证 instance 的 cell，带 iteration 标签。specialist 被替换后 insight 仍然保留（"persist beyond the current specialist"）。
- **复用**：
  - crossover 用 hybridization insight（Eq. 11），offspring 在两个 parent 中点处的 cube 上评估；
  - mutation 按 coverage rank 采 parent，在 10 个候选 cube 中按 staleness（1/(更新次数+1)）选 target cube，从中检索 ≤ 2 条 insight：先取本轮的（最稀有优先），再取更早的（最近优先，再最稀有优先）（Alg. 8）。
  - mutant 因此可以迁移到它原本不在的区域。
  - 每个算子每轮产生 10 个 offspring（§3.5）。
- **理论解释**（App. I，非定理）：
  - 用 Bayesian 视角：每个 cell 求后验最大的 heuristic，insight 是 region-aware prior，局部性能是 likelihood；
  - cost-ratio margin 类比 Bayes factor，discriminative instance 类比 active experimental design；
  - 先前方法的标量反馈等价于每轮重置的 flat prior。
  - 全文**没有形式化定理或收敛保证**。

### 3.7 Portfolio 抽取与测试时选择（§3.6，Alg. 10，App. D）
- 在 held-out validation instances（D_val）上贪心：每一步加入使 mean best-of-set cost 下降最多的 heuristic（Eq. 13），一次运行得到嵌套的 Top-k。D_val 的构造、规模和来源未提及。
- **测试时**：
  - Top-k = 每个测试 instance 上 k 个 heuristic 中最好的结果，实际上就是"k 个全跑、取最优"。因为 cost 可计算，部署时可行，但计算量是单 heuristic 的 k 倍。
  - Oracle = 整个 pool 上的逐 instance 最优。
  - **没有 learned per-instance selector**，也没有基于 feature 的 dispatch（§3.6，App. D）。

## 4. 实验

- **问题**：
  - TSP：unit square，测试分布为 Uniform/Grid/Ring/Mixture；最优解用 LKH-3。
  - KP：5 种 correlation regime + weight scale 扰动；最优解用 OR-Tools。
  - CVRP（App. E.1）：Uniform/Clustered/Depot-correlated/Inverse；最优解用 LKH-3。
  - 全部是 **constructive heuristics**（§4，App. B）。
  - instance 生成实验只做 TSP。
- **规模与 train/test**（App. C 表 4）：
  - TSP：64 个 n = 50 训练；测试 200×{50, 100, 200}。
  - KP：64 个 n = 100 训练；测试 500×{50, 100, 200, 500}。
  - CVRP：64 个 n = 50 训练；测试 200×{50, 100}。
- **Baselines**：
  - heuristic：ReEvo、MCTS-AHD、PathWise、EoH-S、手工 Greedy Construct；
  - instance：(μ,λ)-EA、(μ+1)-CM-EA、QD-EA（Python 重实现，11 个 operator，同预算），另有 3 个内部变体。
- **LLM**：gpt-4o-mini-2024-07-18、gpt-5-nano-2025-08-07（OpenAI API，T = 1.0）。
- **预算与成本**：
  - 每种方法 300 个生成的 heuristic，9 runs（3 个训练集 seed × 3 次），排除失败后至少保留 6 个；
  - TSP + GPT-4o-mini：MOSAIC 每 run 21.9 min、$0.320；MCTS-AHD 每 run 40.6 min、$0.145（App. E 表 10）。
  - 单 heuristic 评估时限 60 s；硬件为 64 核 Threadripper（App. C）。
  - **一次运行约 20 分钟量级**，不是长时运行系统。
- **主结果**（表 1，mean optimality gap %，MOSAIC vs 最佳 baseline）：
  - TSP，GPT-5-nano：
    - Top-3：6.01/9.06/12.18 vs 6.37/9.99/15.21；
    - Oracle：3.15/5.74/8.81 vs 4.82/7.82/12.64。
  - TSP，GPT-4o-mini：Top-3 8.62/12.05/14.78 vs EoH-S 8.99/13.01/16.04。
  - KP，GPT-5-nano：Top-3 0.183/0.119/0.115/0.177 vs 0.441/0.292/0.347/0.414。
  - 作者口径：Oracle 在 TSP 上最多低 35%、在 KP 上最多低 70%（§4）。
  - CVRP，GPT-5-nano：Top-3 13.87/13.32 vs EoH-S 19.42/18.19（App. E 表 6）。
  - 显著性：Mann–Whitney 检验，10 项中 9 项 p < 0.05，例外是 KP Top-3 vs ReEvo（p = .057）（表 7）。
- **泛化**：
  - 测试规模最大到训练规模的 4 倍（TSP 50→200）和 5 倍（KP 100→500）；
  - TSPLIB 20 个 instance（GPT-5-nano）：MOSAIC 9.50%，EoH-S 10.84%，Christofides 11.85%（表 9）。
  - 只覆盖 constructive 对比，没有 local search 类 heuristic。
- **Instance 生成**（表 2/11，TSP n = 50，预算 5×10³）：
  - CR：33.45% vs QD-EA 25.12%；
  - Gap：182.1 vs 147.6（相对 5 个传统 constructive heuristic，越高越难）；
  - Discrim：744 vs 554。
  - n = 100 时优势更大；预算 10³ 时排名不变。
- **Archive 动态**（Fig. 2/3）：
  - coverage 和不同 specialist 数随迭代增长，per-cell cost 下降，偶尔有回升；
  - 最终 TSP 140–198 个 filled cell，由 65–82 个 specialist 覆盖；
  - KP 71–80 个 cell，44–50 个 specialist；
  - 单个 specialist 最多占 16 个 cell。
- **消融**（App. F 表 14，AVG，越低越好，default 9.57）：
  - w/o mutation 15.28（坍缩到单一 heuristic）；
  - w/o QD grid（扁平 20 种群）13.12；
  - random mutation targeting 12.45；
  - crossover 不带 insight 12.29；
  - R = 3 12.35；
  - mutation 不带 insight 11.91；
  - w/o insight persistence 11.22；
  - uni-directional 10.46；
  - random pairs 10.51；
  - global eval 10.73；
  - w/o DT filter 10.35；
  - w/o crossover 10.01。
  - 作者解读：persistence 比反馈内容更重要（性能变差 17% vs 9%）。
- **作为 benchmark 使用**：论文把 co-evolved instances 当作更有区分度的测试集，用 coverage/Gap/Discrim 评价（§4.2），但**没有对外提供 benchmark 服务**，也没有发布数据集（未提及）。

## 5. 局限

### 作者自述
- 正文和结论**没有 limitations 或 future work 段落**。
- 唯一相关的说法：部分 feature 组合不存在对应 instance，所以 grid 不可能全覆盖（§2/App. G：feature 不可逆，coverage 只能靠搜索得到）。

### 我们的评估
1. **短程**：E_max = 300 次评估，每 run 约 22 分钟、$0.32。没有任何长程（天/周级）运行，也没有长期不坍缩的证据。去掉 mutation 就坍缩到单一 heuristic，说明多样性要靠精心设计的机制维持。
2. **问题形式固定**：只进化同一问题族内的 instance 参数/坐标，不生成新的 problem formulation。grid 只有 2 维，而且特征由人工指定。
3. **只做组合优化 + constructive heuristic**，没有连续优化，没有 local search 或 metaheuristic 框架。
4. **有效性保障弱**：只有形状、数量和 clip 约束，没有 reviewer/checker，也没有对 reward hacking（例如 heuristic 针对 instance 生成器的特性过拟合）或退化 instance 的审计。dominated 分支不重新评估就直接接管 cell，存在误判风险。
5. **测试时选择是 best-of-k 全跑**，没有 learned selector。Oracle 指标本质上不可部署（要跑全部 65–82 个 specialist）。
6. **Archive 按 run 构建**，没有说明跨 run 或跨问题复用，因此不是持续增长的知识库。
7. **Baseline 偏弱**：只对比 constructive，backbone 也是两个小模型。没有与 EALG/ACEvo、ASRO 等对抗 co-evolution 工作直接比较（App. A.2 只在相关工作中讨论了 EALG 和 InstSpecHH）。
8. 没有代码，复现成本高。

## 6. 逐条对照我们的差异点

| 差异点 | 判定 | 依据 |
|---|---|---|
| **(a)** LLM mediator 为双方构造输入并做信息隔离 | **否** | MOSAIC 的 pair 选择、cube 构造、insight 检索都是**规则化程序**（centroid 距离 + inverse rank、staleness、rarest/recent，§3.2、§3.5、Alg. 2/7/8），不是 LLM mediator。instance evolver **直接看到两个 heuristic 的完整代码**（App. K），与我们"双方不直接交互、由 mediator 构造输入"的信息隔离正好相反。可作为我们的对照组：直接暴露对手代码 vs 经 mediator 隔离。 |
| **(b)** reviewer/audit agents 防 reward hacking 和退化 instance | **否** | 只有 prompt 层面的格式约束（numpy/math、形状、[0,1] clip）和 decision-tree leaf 验证（检验胜负，不检验有效性）（App. K，§3.4）。App. G 意识到"uniformly hard instances"的问题，但解决办法是改用 pairwise margin 这个目标设计，不是审计。没有任何 checker 或 reviewer agent。 |
| **(c)** 周级长程、在固定外部 benchmark 上不坍缩地进步 | **否** | 每 run 约 22 min、E_max = 300（表 5、表 10）。Fig. 2 只显示单 run 内 coverage 增长、cost 下降。有外部测试集（固定分布测试集 + TSPLIB），但没有长程曲线。 |
| **(d)** 面向用户的决策和 benchmark 服务，性能随库规模增长 | **部分**（较弱） | 见下文详述。 |
| **(e)** 生成新问题 formulation；覆盖组合与连续优化 | **否** | 只在固定问题族内进化 instance（TSP 坐标变换等，App. K）；问题只有 TSP/KP/CVRP，全部是组合优化，没有连续优化（§4，App. B）。 |

**关于 (d) 的详细判断**：
- **Portfolio 不是 decision agent**。它是离线贪心选出的 Top-k 集合，测试时 k 个全跑取最优（§3.6、App. D）。
  - 没有 learned selector，也没有基于 feature 的路由；
  - 不做针对用户问题的"推荐/改写算法"；
  - 不接收用户提交的算法来做 benchmark。
- **"Persistent memory"仅限单 run 内**。contribution 3 所说的 persistent，是指 insight 跨迭代保留、在 specialist 被替换后仍然存在（§3.4）。跨 run 或跨问题复用未提及；每个 run 都从初始数据集重新播种（§3.1）。所以它**不是持续增长的知识库**。
- 每个 cell 只存 heuristic + ≤ 3 个 instance + 短 insight 文本，没有我们设想的 data/notes/代码库那样的累积形态。
- "性能随库规模增长"：只间接体现为单 run 内 specialist 数增长、Oracle 优于 Top-k（Fig. 2，表 1），没有专门的 scaling 实验。
- **可主张部分**：grid 上"区域 → specialist"的映射，在概念上可以当作 feature-based algorithm selection 的雏形。审稿人可能据此质疑 (d) 的新颖性。我们需要强调三点：跨问题和跨 run 的持久库、LLM 驱动的推荐与改写、对外部用户算法的 benchmark 服务，以及库规模与性能的 scaling 证据。

## 7. 威胁等级

**中等（Medium）**。核心机制重叠明显，但我们的主要差异点 (a)(b)(c)(e) 都不受影响，(d) 只是被部分触及。

**理由**：
- 重叠之处：MOSAIC 已经做了"LLM 生成 instance ↔ LLM 生成 heuristic 的对抗 co-evolution"，并且有"持久 archive 存 heuristic + instances + insights"，还对比了 instance 生成 baseline。这正好覆盖了我们 self-play 主干的最基础形态。再加上 EALG/ACEvo（arXiv 2506.02594）和 ASRO（arXiv 2601.22896），"LLM 对抗式 instance-heuristic co-evolution"这个点本身已经不新。
- 不受影响之处：MOSAIC 是单 pipeline 的进化算法，不是 multi-agent 系统；没有 mediator 和信息隔离，没有审计，是短程运行，没有用户服务，没有新 formulation，也没有连续优化。

**我们不能再声称的**：
- "首个让 LLM 同时生成问题实例和启发式算法并对抗共演化的框架"；
- "首个用 instance-space / QD archive 组织 specialist heuristics 的 LLM-AHD"；
- "首个用 discriminative / 对抗实例暴露 LLM 启发式弱点"；
- "首个把跨迭代持久 insight 记忆用于 AHD"（至少单 run 内已有）；
- "co-evolved instances 比 EA 生成的 instance 更具区分度"不能作为我们的新发现。

**建议引用措辞**：
> "MOSAIC (Gungordu et al., 2026) co-evolves problem instances and specialist heuristics within a feature-indexed quality-diversity archive and extracts a complementary portfolio, but it is a single-run evolutionary pipeline (≈20 min per run) in which the instance evolver directly observes both heuristics' code, without auditing of generated instances, cross-run knowledge accumulation, or a user-facing selection/benchmarking service; it is also limited to fixed combinatorial problem families with constructive heuristics."

放在 related work 中与 EALG/ACEvo、ASRO 归为"adversarial instance–heuristic co-evolution"一类。

## 8. 对我们实验设计的启示

- **能否作 baseline**：没有代码（未提及发布），但附录给了完整超参（表 5）、伪代码（Alg. 1–10）和 prompt 模板（App. K），**原则上可以重实现**，成本中等。主要难点：
  - D_val 构造未说明；
  - KP/CVRP 的 instance evolver 模板未给出；
  - 特征计算细节需要自己定。
- 建议做法：
  - 至少按论文 TSP/KP 设置复现一个精简版，或直接报告与其表 1 相同的设置，便于引用对比；
  - 把"MOSAIC 式规则化 pair 选择 + 直接暴露代码"作为 ablation，对照我们的 LLM mediator + 信息隔离。
- **可复用的 benchmark 和指标**：
  - TSP：unit square，Uniform/Grid/Ring/Mixture，n ∈ {50, 100, 200}，LKH-3 最优解；TSPLIB 20 个 instance。
  - KP：5 种 correlation regime，n ∈ {50, …, 500}，OR-Tools。
  - CVRP：4 种 depot/clustering 分布，n ∈ {50, 100}。
  - 指标：Top-k / Oracle optimality gap；instance 侧的 CR、Gap、Discrim。
  - 显著性检验：Mann–Whitney。
  - 成本报告：每 run 的分钟数和美元成本。我们需要报告周级的总成本，并给出"每单位改进的成本"。
- **建议额外指标**（体现我们的差异点）：
  - 长程固定外部 benchmark 曲线：周级 gap 与时间的关系，以及不坍缩的证据；
  - 审计拦截率：被 reviewer 拒绝的退化或 hacking 样本比例；
  - 决策 agent 指标：per-instance 选 1 个 heuristic 的 gap，与 MOSAIC Top-k 全跑相比，并在相同计算预算下比较；
  - 库规模 → 性能的 scaling 曲线。
- **Archive 设计能否复用到我们的知识库**：
  - **可借鉴**：
    - 按 instance feature 索引的 cell（heuristic + 代表 instance + insight）；
    - insight 跨 specialist 替换后仍保留；
    - 检索策略（同区域 cube，按 rarest/recent 排序）；
    - staleness 驱动的探索；
    - cube 局部评估。
    - 消融显示 persistence 和 QD grid 贡献显著（表 14），这是支持我们知识库设计的旁证。
  - **不足**：
    - 2 维人工特征、规模小；
    - 不跨 run 或跨问题；
    - 不存数据或代码版本历史；
    - 对连续优化和新 formulation 没有特征定义。
    - 我们可以把它当作知识库中"按问题实例空间组织"的一个索引层，再加上跨问题的检索和元数据。
- **风险提醒**：MOSAIC 的消融显示，去掉 mutation 就坍缩到单一 heuristic。我们的长程 self-play 也需要明确的多样性机制，并报告相应的消融。

## 9. 可引用关键句（每句 < 15 词）

1. "Instances evolve to expose weaknesses of the current heuristics." — Abstract
2. Insights "persist beyond the current specialist" — §3.4
3. 未找到第三句可以确认为逐字原文的短句，所以不列。

---
参考链接：
- arXiv abs：https://arxiv.org/abs/2608.07544
- arXiv HTML：https://arxiv.org/html/2608.07544v1
- HF Papers：https://huggingface.co/papers/2608.07544
- 相关竞品（搜索结果中出现）：EALG/ACEvo https://arxiv.org/abs/2506.02594 ，ASRO（Game-Theoretic Co-Evolution）https://arxiv.org/abs/2601.22896
