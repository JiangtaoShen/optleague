# HMACE 精读笔记（ICML 2027 新颖性分析用）

> 论文：HMACE: Heterogeneous Multi-Agent Collaborative Evolution for Combinatorial Optimization，arXiv 2605.07214v1
> PDF：arXiv 2605.07214v1（22 页，含附录，已全读）
> 页码均指 PDF 页码。"推断"标记的内容是我们的判断，不是论文原文。

---

## 1. 基本信息

| 项 | 内容 |
|---|---|
| 标题 | HMACE: Heterogeneous Multi-Agent Collaborative Evolution for Combinatorial Optimization |
| 作者 | Yuping Yan, Jirui Han, Fei Ming, Yuanshuai Li, Yaochu Jin（p1；p1 有 "Corresponding author" 脚注，标记位于作者行末，应为 Yaochu Jin） |
| 单位 | School of Engineering, Westlake University（西湖大学）（p1） |
| 日期 | arXiv 2026-05-08（p1 页边 arXiv 戳） |
| Venue | 仅标注 "Preprint"（p1），未提及投稿/录用会议 |
| 代码 | **未提及**（全文无 GitHub/代码链接；C.3 只说记录了日志，p22） |
| 骨干 LLM | GPT-5.4（带 * 的行，p7 Table 1 caption；p22 C.1） |

---

## 2. 问题设定与核心主张

问题设定是标准的 LLM-based Automatic Heuristic Design (AHD)：给定某个 COP 的固定训练实例集 T，搜索一个可执行 Python heuristic h（给定实例状态，返回构造或修复决策），使平均 per-instance loss（相对下界的 gap 或 optimality gap）最小（Eq.1，p4）。核心主张：现有方法（FunSearch/EoH/ReEvo 等）把一代进化塞进"单个过载的 LLM call"，属于 monolithic workflow，容易 premature convergence 且存在 role interference（p1–2, p4）；HMACE 把每一代拆成 Proposer / Generator / Evaluator / Reflector 四个"角色专精"的阶段，通过一个 CVT-MAP-Elites 行为档案（archive）做 behavior-aware retrieval，加上轻量的确定性预过滤，从而以更少的 token 获得更好或相当的 heuristic，即"favorable quality-efficiency trade-off"（p1, p6, p8）。作者把 heuristic search 重新表述为 "organizational design problem"（p1, p2）。作者在 p18 自己收窄了主张范围：只主张 matched-budget 下的 quality-efficiency，不主张跨问题迁移。

---

## 3. 方法细节

### 3.1 角色：各自看到什么、输出什么

| 角色 | 是否 LLM | 输入（看到什么） | 输出 | 证据 |
|---|---|---|---|---|
| **Proposer P** | 是（每代 1 次调用） | 当前种群中的 parent heuristics，加上 Reflector 检索出的 r=2 个 exemplar（来自不同行为 cell，附简短 summary），以及 Table 7 列出的任务 metadata（问题类型/优化方向、action signature、问题数据字段、behavior-descriptor schema、archive-cell metadata） | k=4 条自然语言策略，JSON 格式 `{"idea","target_behavior"}` | p5–6, p7, p20–21 |
| **Generator G** | 是（每代最多 k 次调用） | 一条策略加上任务 IO contract（函数签名，例如 TSP 的 `select_next_node(current_node, destination_node, unvisited_nodes, distance_matrix)`） | 只输出代码；被要求"不引入新的算法内容"、保持确定性 | p6, p20–21 |
| **FILTER**（作者明确说"不是第五个 agent"） | 否，确定性 | 生成的代码 | 去掉 malformed、infeasible、near-duplicate 的程序（contract check、语法/签名检查、batch 内去重）；实验中保留前 50% | p6, p7 |
| **Evaluator E** | **否**："external to the LLM loop" | 存活的 heuristic，加上训练集 T | 标量 fitness f_h，以及 11 维 behavior vector φ_h（5 个任务相关运行时统计量 + 6 个任务无关的静态代码结构特征） | p6, p21–22 |
| **Reflector R** | 论文未明确说是否调用 LLM。成本描述中每代只有"one proposer call and up to k generator calls"（p6），**推断**它基本是规则化模块 | 种群、archive、评估结果 Q | R_sel：按"先最大化行为空间覆盖，再在 cell 内取高 fitness"的规则选 r 个 exemplar 和 summary；R_upd：Top-n 更新种群，每个 cell 保留最优，维护容量 C，并持久化 M 以便恢复 | p5–6, p21 |

**关键观察**：所谓"四个 heterogeneous agents"中，真正调用 LLM 的只有 Proposer 和 Generator，Evaluator 和 Reflector 都是程序化模块（p6 成本描述；p21 "Evaluator is external to the LLM loop"）。这实际上相当于把 EoH 的"thought + code"拆成两次调用，再加上 MAP-Elites archive。

### 3.2 交互方式（direct vs. mediated）
- 没有自由对话。各阶段之间是 **typed handoffs**，按固定顺序走 pipeline：Proposer 输出策略文本，Generator 输出代码，Evaluator 输出 (f_h, φ_h)，Reflector 输出 exemplars 和更新后的 (P, M)（p6, p21）。
- 所有角色通过 archive-based shared memory 通信（p3："all of which communicate through an archive-based memory"）。
- Reflector 决定 Proposer 能看到哪些历史 exemplar，起到某种"上下文策展（context curation）"的作用，但规则固定（覆盖优先、fitness 次之），是合作式单线流程，**不存在对立双方，也不存在信息隔离设计**。
- 作者自认这是 "predefined, staged pipeline"，列为局限（p9）。

### 3.3 搜索/进化循环（Alg.1 p5；Alg.2 p19）
```
P0 ← LLM(seed prompt π0); M0 ← ∅
for t = 1..G (=30):
    X ← R_sel(P, M, r=2)                      # 从不同行为 cell 检索 exemplar
    S ← Proposer(P, X)  → k=4 条策略           # 1 次 LLM 调用
    H ← Generator(S)                           # ≤k 次 LLM 调用
    H ← FILTER(H, M)                           # 确定性过滤，保留约 50%
    for h in H: f_h, φ_h ← Evaluate(h, T)      # 12 个 worker 并行
    (P, M) ← R_upd(P, M, {(h, φ_h, f_h)})      # Top-n 种群 + 每 cell 留最优
    if 连续 3 代改进 < 1e-4: break             # patience-3 早停
return argmin_{h∈P_G∪M_G} f(h, T)
```
- 种群 n=10，G=30，archive 为 CVT-MAP-Elites，25 个 centroid，descriptor 11 维（p7, p22）。
- 另有全局 1 小时 wall-clock 上限（p7, p22）。

### 3.4 Memory / 知识库
- M 存储评估元组 (h, φ_h, f_h)，按行为 cell 组织，每个 cell 只保留最优 incumbent，容量为 C（p5–6）。作者强调它"不是 dialogue history，而是 persistent search state"（p18）。
- 示例 archive record 含 task、fitness、cell、behavior 字典、一句话 summary（p21）。
- **没有**笔记、数据、跨任务或跨 run 的知识积累；容量受限，只在单次 run 内有效。作者在局限中承认长期 memory 扩展会导致 information overload（p9–10）。

### 3.5 实例生成
- **没有**由 agent 生成实例或问题。TSP 用 TSPLIB（存在疑点，见 §5），BPP 用 FunSearch/EoH 的 Weibull-5k，PFSP 用 Taillard，MKP 由作者按均匀分布静态生成 10 个合成实例（p6）。训练集固定。

### 3.6 Prompts（p20–21）
- Proposer：给定 parent heuristics 和不同 cell 的 exemplar，生成 k 条自然语言策略；要求保持 IO contract、"每次只改一个具体算法 idea"、偏好多样性、只输出 JSON。
- Generator：把策略翻译成严格符合 contract 的代码；只返回代码；不改签名；不注入新算法内容；保持确定性。
- Reflector Retrieval Contract：输入种群 elite、已占 cell、检索预算 r；输出 r 个来自不同 cell 的 exemplar 及简短 summary；规则是先覆盖再 fitness。
- 未给出 Evaluator prompt（它不是 LLM）。

### 3.7 理论
- **无**理论分析。只有 Eq.1（目标）和 Eq.2（状态转移 (P_t, M_t) = R(E(G(P(P_{t-1}, M_{t-1}))), ...)），p4。

---

## 4. 实验

### 4.1 问题与实例
| 问题 | 设定 | 证据 |
|---|---|---|
| TSP（构造式） | 正文称使用 77 个 TSPLIB EUC_2D 实例，规模 50–20k；Table 1 列的规模为 20/50/100/200（Train）和 500/1000（Generalization） | p6, p7 |
| Online BPP | Weibull-5k（FunSearch/EoH 设定），用 L2 下界；Table 2 包含容量 100–500 × item 数 1k/5k/10k，共 15 个设置 | p6, p8 |
| MKP | 10 个合成实例，容量 ~U(100,500)，背包数 10–100，价值和重量 ~U(1,100)，oracle 取精确 solver 的最优或上界 | p6 |
| PFSP | Taillard 标准实例，oracle 为 best-known makespan | p6 |
| CVRP | **只出现在附录 Fig 9/10**（p17），正文没有描述实验设定 | p17 |

- **Train/test split**：只有 TSP 在 Table 1 中划分了 Train（20–200）和 Generalization（500, 1000）列（p7）；其他问题未明确划分。
- **跨问题泛化**：作者明确不主张（p18）。

### 4.2 Baselines
- 经典方法：Concorde、OR-Tools、Nearest Neighbor（TSP），Best Fit、First Fit（BPP），NEH、Gupta（PFSP）（p6）。
- 单 agent LLM-AHD：FunSearch、EoH。Search-controller 类：ReEvo、HSEvo、MCTS-AHD、MoH。Multi-agent：CORAL（TSP/BPP/PFSP/MKP 都有）、DRAGON（只在 TSP/BPP 的 Table 3 中）（p6–7）。
- **只有带 * 的行（EoH\*、CORAL\*、DRAGON\*、HMACE\*）是作者用 GPT-5.4 自己跑的**；不带 * 的行未注明来源和骨干模型（p7 caption）。**推断**：这些数值来自 MoH 论文 [42] 的表格。

### 4.3 预算与设置
- 所有方法：pop=10，G=30，patience-3 早停（δ_min=1e-4），1 小时时间上限，12 个 evaluator worker（p7, p22）。
- HMACE：k=4，r=2，screening keep ratio 0.5，25 个 centroid，descriptor 11 维（p7）。
- Seeds：{0,1,2}，报告均值 ± 标准差（p7）。但 Table 1/2/3 没有给出标准差，只有 Table 5 给了；消融为**单 seed**（p9）。
- 硬件：NVIDIA L40 和 Intel Gold 6330（p22）。
- LLM 调用：每代 1 次 Proposer 调用加最多 4 次 Generator 调用（p6）。美元成本未提及。

### 4.4 主要结果数字

**Table 1 TSP（gap，p7）**
| 方法 | 20 | 50 | 100 | 200 | 500 | 1000 | Avg |
|---|---|---|---|---|---|---|---|
| OR-Tools | 0.000 | 0.001 | 0.089 | 2.478 | 4.479 | 5.011 | 2.010 |
| MoH（非*） | 6.837 | 9.893 | 11.444 | 13.307 | 14.224 | 15.049 | 11.792 |
| EoH\* | 0 | 0 | 0.028 | 0.301 | 0.956 | 1.515 | 0.467 |
| CORAL\* | 0 | 0 | 0.039 | 0.243 | 0.882 | 1.420 | 0.431 |
| **HMACE\*** | 0 | 0 | **0.014** | **0.177** | **0.809** | **1.319** | **0.387** |

（非*行与*行之间相差一个数量级，说明两组的设定或骨干模型很可能不同，不能直接比较。）

**Table 2 Online BPP 平均 gap（p8）**：Best Fit 1.607，First Fit 1.729，FunSearch 0.825，EoH 0.680，ReEvo 1.240，HSEvo 1.125，MCTS-AHD 1.006，MoH 0.453，EoH\* 0.664，CORAL\* 0.755，**HMACE\* 0.441**。作者称 HMACE 在 15 个设置中有 12 个胜过 MoH（p7）。

**Table 3 TSP / BPP 匹配比较（p8）**
| 方法 | TSP Obj% | TSP Time(s) | TSP Tokens | BPP Obj% | BPP Time(s) | BPP Tokens |
|---|---|---|---|---|---|---|
| EoH\* | 0.560 | 3543 | 0.24M | 0.343 | 12462 | 1.29M |
| CORAL\* | 0.517 | **1111** | 0.94M | 0.453 | **1191** | 5.48M |
| DRAGON\* | 0.572 | 2493 | 0.26M | 0.337 | 12108 | 1.24M |
| **HMACE\*** | **0.464** | 1186 | **0.13M** | **0.223** | 4024 | **0.42M** |

注意：Table 3 的 "Gap (%)" 是相对于该块最好的 * 行计算的，所以 HMACE 的 Gap 按定义为 0（p8 caption）。

**Table 5 PFSP / MKP（p13）**
| 方法 | PFSP Obj%↓ | Time | Tokens | MKP Obj↑ | Time | Tokens |
|---|---|---|---|---|---|---|
| EoH\* | **4.64±.40** | 2132 | 1.74M | 46.57±.10 | 1452 | 1.20M |
| CORAL\* | 5.04±1.00 | 3744 | 1.67M | 46.58±.10 | 1191 | 0.48M |
| HMACE\* | 5.73±.70 | **1472** | **0.72M** | **46.66±.20** | **1091** | **0.47M** |

PFSP 上 HMACE 的目标值**最差**，作者承认 "EoH remains strongest in raw objective value"（p13）。

### 4.5 消融（Table 4，p9；单 seed）
| 变体 | BP Obj | BP Token | BP Score | TSP Obj | TSP Token | TSP Score |
|---|---|---|---|---|---|---|
| Random retrieval | 3.86 | 1.26 | 5.53 | 8.74 | 0.33 | 7.85 |
| No screening | 3.05 | 2.31 | 8.91 | 11.88 | 0.35 | 8.73 |
| Rubric screening（额外的 LLM 评审） | 3.12 | 2.24 | 7.72 | 5.81 | 0.36 | 8.96 |
| Surrogate screening（学习打分器） | **2.79** | 1.61 | 6.04 | **4.79** | 0.78 | 10.38 |
| Single-call EoH | 3.01 | 3.58 | 12.73 | 6.22 | 0.63 | 8.03 |
| HMACE | 2.94 | 1.26 | **5.05** | 5.96 | 0.33 | **6.38** |

- Score = 归一化 Obj + 3 × 归一化 Token + 归一化 Time（p9）。权重 3 由作者主观设定，HMACE 的"胜出"主要靠这个综合分。
- 能看出的结论：behavior-aware retrieval 比 random retrieval 好（BP 3.86→2.94，TSP 8.74→5.96）；去掉 screening 后 token 和时间明显增加；**用更重的 surrogate screening 时原始目标值更好**；单调用 EoH 与 HMACE 的目标值差距很小（BP 3.01 vs 2.94，TSP 6.22 vs 5.96），说明"多 agent 拆分"本身对质量的贡献有限，主要优势在 token。
- **对我们 (b) 有参考价值**：作者试过 "Rubric screening"（评估前加 LLM 评审），结论是贵且无益（p9）。不过它的用途是预筛候选质量，不是防 reward hacking。
- 消融的绝对数值（BP 约 3%，TSP 约 6%）与主表（0.44%、0.39%）相差一个数量级，作者没有解释设定差异。

### 4.6 其他诊断（附录）
- Fig 3（p8）：TSP 上 HMACE 用约 1.4×10^4 累计 token 就降到最优 tour 长度。这与 Table 3 的 0.13M token 口径不一致（**推断**：可能是单 run 或只统计到收敛点）。
- Fig 4–5（p14–15）：best-so-far 曲线和累计 token 下的 anytime 曲线。PFSP 上 HMACE 后期仍在改进，TSP 和 MKP 后期变平。
- Fig 6–7（p15–16）：行为空间 PCA 和 archive 覆盖率。BP 和 TSP 较早停在较低覆盖率，PFSP 和 MKP 覆盖更广。
- Fig 9–10（p17）：PFSP/MKP/CVRP 的 cost-quality 散点，以及在相同 evaluator 预算下的 token 用量，HMACE 均更省 token。
- A.6（p18）：定性描述了发现的 heuristic 模式（BPP 偏好关箱、避免碎片；TSP 是局部边代价加轻量几何前瞻等）。

---

## 5. 局限

### 5.1 作者自述（p9–10, p18）
1. 依赖预定义的 staged pipeline，未来需要 dynamic agent orchestration 或自适应 workflow。
2. 长期 memory 需要动态策展，否则历史数据累积会造成 information overload 和 context fragmentation，削弱推理。
3. 只覆盖经典 COP，continuous optimization 留作 future work（p9）。
4. 不主张跨问题迁移，也不主张同一 prompt 配置适用于所有骨干模型（p18）。

### 5.2 我们的评估（弱点）
- **"四 agent"名不副实**：只有 2 个 LLM 角色，Evaluator 是外部执行器（p21），Reflector 是 MAP-Elites 规则模块（p5–6, p21）。本质上是 EoH 的"idea + code"两步拆分，加上 CVT-MAP-Elites，再加确定性过滤。
- **horizon 极短**：30 代、1 小时、patience-3 早停（p7）。与"长期、不塌缩"的问题完全不在一个量级；作者自己也承认 memory 扩展有困难（p9–10）。
- **TSP 数据描述自相矛盾**：正文说用 77 个 TSPLIB 实例、规模 50–20k（p6），但 Table 1 包含规模 20，且 Concorde 目标值为 3.840/5.715/7.766/10.679/16.519/23.104（p7）。**推断**：这些数值与单位正方形均匀随机实例的平均 tour 长度一致，即 MoH/ReEvo 类基准，并非 TSPLIB。Table 6 的 TSPLIB 单实例 gap 为 5–20%（p14），与 Table 1 中小于 1.4% 的 gap 不一致；而且作者自称 Table 6 经过 "sanitized"，lower bound 被扰动、成本列被下调（p13–14），这种做法在学术论文中很少见，削弱了可信度。
- **baseline 混杂**：非*行来源和骨干模型都未注明，与 GPT-5.4 *行相差一个数量级（p7）。真正的同条件对比只有 EoH\*、CORAL\*、DRAGON\* 三个 baseline。
- **统计薄弱**：主表没有标准差；消融为单 seed（p9）；部分优势很小（例如 TSP avg 0.387 vs CORAL 0.431）。
- **PFSP 上输给 EoH**（p13）；HMACE 的 TSP 时间也不是最短（1186 vs CORAL 1111，p8），而正文称 "outperforming all baseline methods by a significant margin"（p7），表述过度。
- CVRP 只出现在附录图中，没有设定说明（p17）；MKP 只有 10 个合成实例，"Obj (%)↑ 46.66" 的含义不清（p13）。
- 没有代码，没有成本（美元），没有理论。

---

## 6. 逐条对照我们的差异点

| 差异点 | HMACE 是否已做 | 证据与说明 |
|---|---|---|
| **(a)** LLM mediator 为对立双方构造输入，并做信息隔离 | **否** | 没有对立双方，也没有 problem generator；所有角色通过同一个共享 archive 通信（p3）。Reflector 为 Proposer 挑选 exemplar（p5, p21），属于**规则化**的上下文策展，不是 LLM mediator，也不涉及信息隔离。注意不要声称"首次让某个模块为生成 agent 策展上下文"，应限定为"由 LLM mediator 在对抗双方之间做信息隔离式输入构造"。 |
| **(b)** reviewer/audit agents 防 reward hacking 和退化实例 | **否（最多算擦边）** | 只有确定性 FILTER，检查 malformed、infeasible、near-duplicate 和 IO contract（p6）。"Rubric screening"（LLM 评审）只作为消融变体出现，而且被判定为得不偿失（p9）。没有 reward hacking 审计；因为不生成实例，也就没有退化实例问题。Evaluator 是外部执行器，作者强调"grounded in measured fitness rather than verbal self-assessment"（p4, p6），这一点与我们的审计动机相关，但机制不同。 |
| **(c)** 长期（数周）不塌缩，在固定外部基准上持续进步 | **否** | G=30、1 小时上限、patience-3 早停（p7, p22）。用固定外部基准是共同点，但没有任何长期运行。作者自述长期 memory 会 overload（p9–10），这可以直接用来佐证我们问题的动机。 |
| **(d)** 面向用户的决策/基准服务，性能随库规模增长 | **否** | 只有 Fig 2 画了一个 "User" 框（p4），正文没有任何用户服务、算法推荐、或对用户算法做 benchmark 的内容；也没有跨 run 的库。 |
| **(e)** 生成新问题形式，覆盖组合与连续优化 | **否** | 问题和实例都固定（p6）；只做 COP；continuous optimization 明确列为 future work（p9）。 |

---

## 7. 威胁等级：**中低（Low–Medium）**

**理由**：HMACE 与我们的核心卖点（self-play 的问题生成与算法设计对抗、LLM mediator 信息隔离、审计 agent、数周级运行、用户服务、新问题生成）**没有任何重叠**。它的贡献是单次 run 内的流程拆分加 QD archive，以及省 token。威胁主要来自"叙事层面"：它已经占用了"heterogeneous / role-specialized multi-agent LLM framework for automatic heuristic design"这个说法，并且是西湖大学 Yaochu Jin 组的工作，审稿人很可能知道它。

**我们不能再声称的**：
- "首个用于自动启发式设计（AHD）或 COP 的 heterogeneous/role-specialized multi-agent LLM 框架"。
- "首个在 LLM-AHD 中使用 behavior-descriptor / MAP-Elites 档案做多样性检索的多 agent 系统"（HMACE 已做；**推断**：更早的单 agent QD 类 LLM-EC 工作可能也有，需另行核查）。
- "multi-agent 拆分可以减少 token 消耗"作为我们的新发现。
- 泛泛地说"现有 LLM-AHD 都是 monolithic 单 agent"，这样写不准确，必须引用 HMACE、CORAL、DRAGON 作为反例。

**引用时建议措辞**（英文）：
> HMACE (Yan et al., 2026) decomposes each generation of LLM-driven heuristic evolution into role-specialized Proposer/Generator stages, with an external evaluator and a CVT-MAP-Elites archive-based reflector, and reports token-efficient gains on fixed COP benchmarks within a 30-generation, one-hour budget. Its agents cooperate in a fixed pipeline over a shared archive; it neither generates problems, nor isolates information between adversarial parties, nor audits for reward hacking, nor targets long-horizon operation.

注意：可以如实指出其中只有 Proposer 和 Generator 调用 LLM（p6, p21），但措辞要中性，避免攻击性表述。

---

## 8. 对我们实验设计的启示

- **是否作为 baseline**：**可选，非必需**。没有代码（未提及），要复现只能按论文描述自己重写。好在流程简单（2 个 LLM 角色 + CVT-MAP-Elites + 过滤，Alg.2 p19，prompt 见 p20–21），复现成本不高，但会被质疑实现保真度。优先级低于 EoH、ReEvo、MCTS-AHD、MoH（有代码的主流 baseline）以及 CORAL（multi-agent，需单独精读）。如果做，应在文中注明是 "our re-implementation"。
- **可复用的基准与协议（便于对比）**：
  - TSP 构造式（`select_next_node` 签名，p20），规模 20/50/100/200 训练、500/1000 泛化，沿用 MoH 表格的格式（p7）。
  - Online BPP Weibull，容量 100–500 × item 数 1k/5k/10k，15 个设置（p8）。
  - PFSP 用 Taillard；MKP 的设定不够清晰，不建议沿用。
- **可复用的指标**：relative gap、wall-clock、input/output tokens、API 查询数（p7）；**累计 token 与 best-so-far 的 anytime 曲线**（Fig 3/5）。因为我们的系统要跑数周，审稿人一定会问成本，建议我们同时报告"在相同 token 预算下的 anytime 对比"和"长期曲线"，正面回应 HMACE 这类"效率型"叙事。
- **反向启示**：
  1. HMACE 的 30 代、1 小时设定可以作为"短期 regime"的代表，我们要展示长期运行下 HMACE/EoH 类方法的停滞（它们自己用 patience-3 早停，在 p14–15 也承认 TSP/MKP 后期变平），并以此作为对照。
  2. 它的消融表明 LLM rubric 预筛"贵且无益"（p9），我们的 reviewer/audit agent 必须用实证说明审计的价值（例如截获 reward hacking 或退化实例的案例数，以及去掉审计后指标是否失真），而不能只靠成本论证。
  3. 主表要报告 3 seeds 的均值和标准差，baseline 要在同一骨干模型下重跑，避免 HMACE 那种混合比较的问题。

---

## 9. 可引用的关键句

1. "reconceptualizes heuristic search as an organizational design problem"（p1，Abstract）
2. "The archive is therefore not a dialogue history; it is a persistent search state."（p18，B.1）
3. "We do not claim that a heuristic evolved for one problem transfers unchanged"（p18，A.6）
