# 优化问题分类体系调研（OR / 数学规划 / 黑箱优化 / LLM 数据集）

> 目的：给"算法 × 问题"性能矩阵设计问题类层级。需要三样东西：(a) 每个类有形式化"签名"（决策变量类型、目标、约束类型、输入数据格式、在线/离线、规模）；(b) 继承/变体关系（如 TSP ⊂ VRP，CVRP → CVRPTW）；(c) 每个类的实例特征。
> 调研日期：2026-12-09。每条事实都附 URL。标【未核实】的条目没能从一手或权威来源确认，来自二手资料或记忆，使用前需要再查。
> 符号：✅ = 已从所列 URL 核实；【未核实】= 见上。

---

## 0. 速览：各方案提供什么

| 方案 | 领域 | 签名式编码？ | 显式继承/归约？ | 实例特征？ | 对本系统的价值 |
|---|---|---|---|---|---|
| Graham α\|β\|γ + Scheduling Zoo | 调度 | ✅ 三字段，每字段取值可组合 | ✅ Zoo 对每个字段的取值做"special case"偏序，再算传递闭包 | ✗ | **最好的"基类+特征标志+归约格"范例** |
| QPLIB 三字母码 OVC | QP/QCQP/MIQP | ✅ 目标/变量/约束各一字母 | 隐式（字母之间有包含关系） | 部分（凸性、规模） | **签名码的最佳范例** |
| MIPLIB 2017 | MILP | 标签 + 17 类约束分类 | ✗ | ✅ 105 个特征，分 11 组 | MILP 类的实例特征模板 |
| TSPLIB95 | TSP 家族 | ✅ TYPE + EDGE_WEIGHT_TYPE/FORMAT 关键字 | 文档里有文字说明 | ✗ | 输入数据格式字段的范例 |
| Eksioglu 2009 / Braekers 2016 | VRP | 多维分面分类（5 大类、几十个子项） | ✗（分面，不是树） | ✗ | VRP 属性维度的清单 |
| Vidal et al. 2013（MAVRP） | VRP | 属性分成 ASSIGN / SEQ / EVAL | ✅ 以"属性组合"定义变体 | ✗ | **属性类别直接对应算法模块，适合做适配器** |
| Wäscher 2007 / Dyckhoff 1990 / Lodi-Martello-Vigo | 切割装箱 | ✅ 维数 / 分配类型 / 物品品类 / 大件品类 / 形状 | 层级（basic → intermediate → refined） | ✗ | C&P 的分面体系 |
| Ausiello / Crescenzi-Kann 紧凑目录 | 一般 NPO | ✗（4 元组定义 + 文字条目） | 文字（Comment 字段） | ✗ | 条目模板（INSTANCE/SOLUTION/MEASURE） |
| OR-Library | 多领域 | ✗（按领域列目录） | ✗ | ✗ | 覆盖面清单 |
| NEOS Guide / NEOS Server / GAMS / MOI | 数学规划 | ✅ 模型类型；MOI 用"函数∈集合" | 隐式（LP ⊂ QP ⊂ NLP…） | ✗ | **求解器声明自己能处理哪些问题的机制** |
| COCO/BBOB | 连续黑箱 | 函数组（5 组） | ✗ | 配套 ELA | 连续问题的子类划分 |
| ELA / flacco | 连续黑箱 | ✗ | ✗ | ✅ 300+ 特征，分 17 组 | 连续类的通用特征 |
| ISA / MATILDA、SATzilla、Hutter 2014 | 多领域 | ✗ | ✗ | ✅ 每个类的专用特征 | 每类实例特征的直接模板 |
| ASlib | 算法选择 | ✗ | ✗ | ✅ 性能矩阵+特征的标准格式 | **性能矩阵的存储格式模板** |
| NL4Opt / MAMO / IndustryOR / OptMATH / OptiBench | LLM 建模 | 粗粒度（LP/MILP/NLP…） | ✗ | ✗ | 标签太粗，只能当领域/难度标签 |

---

## 1. 调度：Graham α|β|γ 三字段记号

### 1.1 记号本身 ✅
- 出处：Graham, Lawler, Lenstra, Rinnooy Kan (1979), "Optimization and Approximation in Deterministic Sequencing and Scheduling: a Survey", *Annals of Discrete Math.* 5, pp. 287–326。[Wikipedia: Notation for theoretic scheduling problems](https://en.wikipedia.org/wiki/Notation_for_theoretic_scheduling_problems)
- **α 机器环境**：`1`（单机）、`P`（同型并行机）、`Q`（均匀机，速度不同，p_j/s_i）、`R`（无关机，p_ij）、`O`（open shop）、`F`（flow shop）、`J`（job shop）。机器数可以写成固定值（`P2`、`Pm`）或作为输入（只写 `P`）。同上 URL。
- **β 作业特征/约束**（可组合列表）：`r_j`（释放时间）、`online-r_j`（在线到达）、`d_j`（交货期）、`d̄_j`（硬截止）、`pmtn`（可抢占）、`p_j=p` / `p_ij=1`、`size_j`（作业同时占用多台机器）、优先约束族 `prec/chains/intree/outtree/sp-graph/...`、时滞、运输延迟、`no-wait`、`no-idle`、`rcrc`（再循环）、`M_j`（多用途机）。同上 URL。
- **γ 目标**：`C_max`、`ΣC_j`/加权、`L_max`、`ΣT_j`、`ΣU_j`、`E_j`、`F_j`，以及 `–`（只判可行性）。同上 URL。
- 例子：`P2||C_max`、`1|prec|L_max`、`R|pmtn|ΣC_j`、`J3|p_ij=1|C_max`。同上 URL。
- 机器环境里的 `FF`/`HF`（柔性/混合 flow shop）在该 Wikipedia 页面没有定义。【未核实】在混合 flow shop 文献中常用。

**对本系统的意义**：α|β|γ 本质上就是"签名 = 若干字段，每个字段取一个值或一个可组合的集合"。β 是一组特征标志（feature flags），这正是"基类 + 标志"的编码方式。在线/离线也被编码成 β 里的一个标志（`online-r_j`），不是另立一个类。

### 1.2 Scheduling Zoo（复杂度结果库）✅
- 站点：[schedulingzoo.lip6.fr](http://schedulingzoo.lip6.fr/)。字段分为机器环境 α、约束 β、目标 γ，另加参数化复杂度字段 δ（treewidth、机器数等）。
- 项目说明：[GitHub wiki – The Scheduling Zoo project](https://github.com/xtof-durr/schedulingzoo/wiki/The-Scheduling-Zoo-project)。它是一个可搜索的文献库，每条结果标为正面（算法）或负面（NP-hard、近似比/竞争比下界）。前身是 Osnabrück 的 Brucker & Knust 复杂度表、1994 年 Plaggenborg 的程序、Lageweg 等 1981–82 年的 MSPCLASS。维护者 Christoph Dürr，2023 年起托管在 GitHub。
- **技术实现（重点）**：[Technical documentation](https://github.com/xtof-durr/schedulingzoo/wiki/Technical-documentation)
  - `notation.xml` 定义每个字段的合法取值，分 `aliases`、`form`、`reductions` 三部分；问题在内部是一个"字段 → 值"的字典。
  - 规定 "A reduces to B" 表示 A 是 B 的特例。**简单归约**是同一字段内两个取值之间的关系；**复合归约**跨多个字段（这组字段叫 support），用等长的分号列表表示。
  - 简单归约按字段求传递闭包，复合归约按相同 support 求闭包。判断 A→B：先逐字段看 A[f] 是否等于 B[f] 或可归约到 B[f]；不满足的字段再找 support 覆盖它们的复合归约。
  - 结果存放在 `results.py`；bibtex 的 `Annote` 字段里每行写一条 "$problem$ result"，按 `NEGATIVE_TAGS` 关键词（NP、hard、>= 等）判定正负。
  - 结果沿偏序传播：B 上的多项式算法对其特例 A 也成立；A 的 NP-hard 结论对其推广 B 也成立。【这一条是根据定义推出的，wiki 没有明说】
- 项目页明确说这套机制"简单，可能漏掉一些归约"（同上 project 页）。

**对本系统的意义**：这是"机器可检查的签名 + 逐字段偏序 + 少量跨字段复合归约 + 传递闭包"的现成工程实现，可以直接照搬到"算法适用性传播"上：在问题 B 上可用的算法，对 B 的特例 A 也可用（需要适配器时另说）。

### 1.3 Brucker & Knust 复杂度表
- 原 Osnabrück 页面（`mathematik.uni-osnabrueck.de/research/OR/class/`）现在重定向后返回 404。【未核实当前位置】Zoo 的项目页说它已并入 Zoo（见 1.2 的 URL）。Pinedo 的课程页提到这份分类：[NYU Stern – complexity classification](https://web-static.stern.nyu.edu/om/faculty/pinedo/scheduling/classification.html)。
- Lageweg、Lawler、Lenstra、Rinnooy Kan 的计算机辅助分类给出 "maximal easy / minimal hard" 列表（经二手搜索结果确认，[CWI 9725](https://ir.cwi.nl/pub/9725/)【未逐页核实】）。"在偏序格上只存边界问题"的思路可以节省存储。

---

## 2. 车辆路径（VRP）

### 2.1 Eksioglu, Vural & Reisman (2009) 分类 ✅（部分）
- Eksioglu, Vural, Reisman, "The vehicle routing problem: A taxonomic review", *Computers & Industrial Engineering* 57(4):1472–1483, DOI [10.1016/j.cie.2009.05.009](https://doi.org/10.1016/j.cie.2009.05.009)（书目信息经 [researchr](https://researchr.org/publication/EksiogluVR09) 确认）。统计了 1959–2008 年间以 VRP 为主题的 1021 篇期刊论文（二手来源：[Braekers 等预印本](https://documentserver.uhasselt.be/bitstream/1942/22526/1/RBE_VRP%2020151123.pdf)）。
- 原文全文没有拿到，以下结构取自 Braekers 等的改编版（2.2 节）。改编时删掉了原版的"geographical location"子项和"time window restriction on roads"子项，并把"time dependent"与"vehicle type dependent"服务时间合并成 "dependent"（见 2.2 的 URL）。

### 2.2 Braekers, Ramaekers & Van Nieuwenhuyse (2016) ✅
- 期刊版：*Computers & Industrial Engineering* 99:300–313，DOI [10.1016/j.cie.2015.12.007](https://doi.org/10.1016/j.cie.2015.12.007)，分类了 2009 年至 2015 年 6 月的 277 篇论文。
- 我读到的是 KU Leuven 工作论文版（De Jaegere, Defraeye, Van Nieuwenhuyse，KBI_1415，覆盖 2009–2013 年、144 篇）：[lirias.kuleuven.be/retrieve/276649](https://lirias.kuleuven.be/retrieve/276649)。两个版本的分类结构基本相同，但期刊版细节【未逐项核对】。
- **五大类分面**（Table 2）：
  1. **Type of study**：Theory / Applied methods（Exact, Classical heuristics, Metaheuristics, Simulation, Real-time）/ Implementation / Survey
  2. **Scenario characteristics**：服务点数（确定 / 部分随机）、是否允许拆分配送（load splitting）、需求量（确定 / 随机 / 未知）、新客户请求时间、现场服务/等待时间、时间窗结构（软 / 硬 / 混合）、时间跨度（单期 / 多期）、回程（同时取送 / 只取或只送）、节点/弧覆盖约束（先后与耦合 / 子集覆盖 / 允许补货回场）
  3. **Problem physical characteristics**：网络有向/无向、客户在节点上还是弧上（arc routing）、起点数、仓库数、时间窗作用对象（客户 / 仓库 / 司机）、车辆数（恰好 k / 至多 k / 不限）、是否有容量、车辆同质性（同型 / 按货物专用 / 异构 / 按客户专用）、行驶时间（确定 / 随时间变化 / 随机 / 未知）、目标（时间 / 距离 / 车辆数 / 延误 / 风险 / 其他）
  4. **Information characteristics**：信息演化（静态 / 部分动态）、信息质量（确定 / 随机 / 预测 / 未知实时）、信息可得性（局部 / 全局）、信息处理（集中 / 分散）
  5. **Data characteristics**：真实 / 合成 / 两者兼有 / 不用数据
- **变体频率**（预印本 Table 3，144 篇）：CVRP 128、VRPTW 57、HVRP 27、MDVRP 18、VRPPB 17、SDVRP 16、DVRP 15、PVRP 14、VRPSD 13、VRPSPD 12、OVRP 9、TDVRP 7、MCVRP 5、CCVRP 3。论文强调这些类别**不互斥**，一篇论文通常同时具备多个属性。
- 术语（预印本第 3 节）：CVRP 就是经典 VRP；HFVRP（异构车队，也叫 Mixed Fleet）；VRPTW 分硬窗与软窗；VRPPD 的取货点与送货点必须在同一条路线上；VRPB 分 linehaul 与 backhaul；MDVRP；PVRP。
- Rich VRP 分类：Lahyani, Khemakhem & Semet (2015, EJOR)，Braekers 引用过。【未核实内容】

### 2.3 Vidal, Crainic, Gendreau, Prins (2013) 多属性 VRP（MAVRP）✅ ← 强烈推荐
- "Heuristics for multi-attribute vehicle routing problems: A survey and synthesis", *EJOR* 231(1):1–21, DOI [10.1016/j.ejor.2013.02.053](https://doi.org/10.1016/j.ejor.2013.02.053)。预印本：[CIRRELT-2012-05](https://www.cirrelt.ca/DocumentsTravail/CIRRELT-2012-05.pdf)。
- 核心做法：VRP 变体 = 基础 CVRP + 一组**属性**。属性按它影响求解器的哪一部分分为三类（预印本 §3.1）：
  - **ASSIGN**：把有限资源（车辆、车型、仓库、服务时段）分配给客户或路线。例：多仓库、异构车队、周期、拆分配送、站点依赖、库存、选址、收益收集。又分两个子族："资源→路线"（整条路线可以改派，如 MDVRP、HFVRP）和"资源→客户"（如 PVRP、库存路径）。
  - **SEQ**：影响路线本身的结构。例：回程（linehaul 段 + backhaul 段）、多趟/中间设施、广义 VRP（每组客户只访问一个）、truck-and-trailer、树/网格/海岸线上的路由。
  - **EVAL**：路线内容和顺序确定之后的评估与可行性检查。例：时间窗、随时间变化的行驶时间、装载约束、开放路线、工时法规。又分"路线内"（各路线独立评估）和 **linking EVAL**（同步、转运、一致性，评估跨路线耦合，最难）。
- 论文原话的意思是：EVAL 属性可以通过给现有算法补上相应的序列评估方法来处理，资源分配和序列构造部分保持不动；ASSIGN 属性同理，换掉分配过程即可（§3.1）。
- 论文 Table 2 列出常见属性，研究了 15 个经典 MAVRP 上的 64 个元启发式。
- **对本系统的意义**：这正是"适配器"粒度的依据。算法如果按 ASSIGN / SEQ / EVAL 三个模块组织，加一个 EVAL 属性只需替换评估器。签名里记录"属性集 + 每个属性属于哪一类"，就能自动判断某算法能否通过替换模块适配到新变体。
- 后续综述：Vidal, Laporte, Matl, "A concise guide to existing and emerging vehicle routing problem variants"（EJOR 2020），[arXiv:1906.06750](https://arxiv.org/abs/1906.06750)。按三个方向组织：更贴切的目标、与其他战术决策集成、供应链细节。✅（仅摘要）

### 2.4 变体关系（整理）
- TSP = 1 车、无容量的 VRP；CVRP 加容量；CVRPTW / VRPTW 加 EVAL 属性"时间窗"；MDVRP、HFVRP 加 ASSIGN 属性；VRPB、VRPPD 加 SEQ/EVAL 属性；SDVRP 放松"每个客户只服务一次"；DVRP/VRPSD 改的是信息维度（Braekers 第 4 类）。依据：2.2 与 2.3 的 URL。
- TSPLIB 把 SOP 定义为带优先约束、从节点 1 到节点 n 的 ATSP 最短 Hamiltonian 路径；HCP 是唯一不定义在完全图上的类型（[TSPLIB95 主页](http://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/)）✅

### 2.5 CVRPLIB ✅
- [galgos.inf.puc-rio.br/cvrplib](https://galgos.inf.puc-rio.br/cvrplib/)。有 **CVRP** 和 **VRPTW** 两个板块（含 BKS Challenge）。CVRP 实例集：X（Uchoa 等 2017，n101–n1001）、XL（Queiroga 等 2026，最大到 n5406 以上）、A/B/P（Augerat 1995）、E/M/CMT（Christofides）、F（Fisher）、tai（Rochat）、Golden（1998）、Li（2005）、AGS（Arnold 2019，超大规模，如 Flanders2）、DIMACS 2021、XML。
- 每个实例给出：客户数、车辆数、容量、UB、是否已证最优；可下载实例与解。
- VRPTW 板块里具体有哪些实例集（Solomon、Gehring–Homberger），页面没有列出。【未核实】

---

## 3. 切割与装箱（C&P）

### 3.1 Dyckhoff (1990) 四字段 ✅（通过二手来源）
- 形式为 维数/分配类型/大件品类/小件品类，例如 2D-BPP = `2/V/I/M`，2D-CSP = `2/V/I/R`，2D-KP = `2/B/O/`。来源：[Iori 等 2020, arXiv:2004.12619 §2.2](https://arxiv.org/pdf/2004.12619)。

### 3.2 Wäscher, Haußner & Schumann (2007) ✅（部分）
- "An improved typology of cutting and packing problems", *EJOR* 183(3):1109–1130，DOI 10.1016/j.ejor.2005.12.047（[RePEc](https://econpapers.repec.org/RePEc:eee:ejores:v:183:y:2007:i:3:p:1109-1130)）。部分沿用 Dyckhoff 的思路，引入新的分类准则和一套一致的命名，并用它给 1995–2004 年的文献分类（同上）。
- **准则**：kind of assignment（output value maximisation 与 input minimisation 两种）、小件品类、大件品类；这三项组合出 14 个 intermediate 类型，再用 dimensionality 和 shape of small items 细化。来源：[SciELO, Pesquisa Operacional 文章](https://scielo.br/j/pope/a/hVysxjXFFRmLbgy9bRcY4yj/?lang=en)。
  - input minimisation：大件总量足以装下全部小件，目标是用量最少；output maximisation：大件装不下全部小件，目标是选出价值最大的子集（同上搜索摘要）。
  - 小件品类分 homogeneous（只有一种）、weakly heterogeneous（种类少、每种拷贝多）、strongly heterogeneous（种类多、每种拷贝少）。来源：[Bortfeldt & Winter 2008, FernUni Hagen DP 425](https://www.fernuni-hagen.de/wirtschaftswissenschaft/forschung/download/beitraege/db425.pdf)。
- **已核实的命名**：ODP（Open Dimension Problem，如 2D strip packing）、SBSBPP（Single Bin Size Bin Packing）、SSSCSP（Single Stock Size Cutting Stock）、SKP（Single Knapsack）、SLOPP（Single Large Object Placement，物品有多份拷贝的背包）、MILOPP（Multiple Identical Large Object Placement）。来源：[arXiv:2004.12619](https://arxiv.org/pdf/2004.12619)、[SciELO](https://scielo.br/j/pope/a/hVysxjXFFRmLbgy9bRcY4yj/?lang=en)。
- 6 个 basic types（Identical Item Packing、Placement、Knapsack、Open Dimension、Cutting Stock、Bin Packing），以及 MHLOPP、MIKP、MHKP、MSSCSP、RCSP、MBSBPP、RBPP 等细化类型。【未核实，来自记忆，须查原文 Fig./Table】
- **结构特点**：这是一个**分面组合 + 命名**的体系：basic（由分配类型和小件品类决定）→ intermediate（再加大件品类）→ refined（再加维数和形状）。它是 "flags → 规范名" 映射的好例子。

### 3.3 Lodi–Martello–Vigo 三字段（2D）✅
- `2BP|O|F`、`2SP|O|F`、`2KP|O|F`：第二字段 O 表示方向固定、R 表示可 90° 旋转；第三字段 F 表示自由切割、G 表示 guillotine。来源：[2DPackLib](https://site.unibo.it/operations-research/en/research/2dpacklib)、[arXiv:2004.12619](https://arxiv.org/pdf/2004.12619)。
- 2DPackLib 统一实例格式：m；W H；每个物品 i 给出 w_i h_i d_i（需求）b_i（最大拷贝数）p_i（收益）。各问题只用其中部分字段（同上）。**"一个统一格式覆盖多个问题、问题决定使用哪些字段"**，这对适配器设计很有参考价值。

### 3.4 在线与离线装箱 ✅
- 在线：物品依次到达，放置决定不可撤销；离线：可以先看到全部物品。来源：[Wikipedia: Bin packing problem](https://en.wikipedia.org/wiki/Bin_packing_problem)。
- 在线算法：Next-Fit 渐近比 2；First-Fit/Best-Fit ≤ ⌊1.7·OPT⌋；Harmonic-k 随 k 增大趋近约 1.691（bounded space）；Refined-Harmonic 的界 ≤ 373/228。离线：FFD ≤ 11/9·OPT + 6/9（Dósa 2007，紧）。同上。
- 变体：vector BP、bin covering、cardinality-constrained、fragmentable items、conflicts、2D/3D 等。同上。
- **对本系统的意义**：在线/离线改变的是**算法与实例之间的接口**（流式输入，决策不可撤销），而不只是一个参数。签名里应该单独设一个 `information_mode` 维度（static / online / dynamic / stochastic），与 Braekers 的 "Information characteristics" 和 Graham 的 `online-r_j` 对应。

---

## 4. 一般组合优化目录与库

### 4.1 Garey & Johnson (1979) 附录 ✅（部分）
- 附录是一份 NP 完全问题目录，Book 的书评称收录 "over 300" 个问题（[Wikipedia: Computers and Intractability](https://en.wikipedia.org/wiki/Computers_and_Intractability)）。
- 问题编号带领域前缀，如 [GT19] Clique、[ND22] TSP 变体、[SP3] Set packing、[MP1] Integer programming、[LO1] SAT（[Wikipedia: List of NP-complete problems](https://en.wikipedia.org/wiki/List_of_NP-complete_problems)）。前缀含义是 GT 图论、ND 网络设计、SP 集合与划分、SR 存储与检索、SS 排序与调度、MP 数学规划、AN 代数与数论、GP 游戏与谜题、LO 逻辑、AL 自动机与语言、PO 程序优化、MS 杂项。【前缀含义未在一手来源核实；与 4.2 的 Compendium 分类一一对应，可以互相印证】

### 4.2 Crescenzi & Kann, *A compendium of NP optimization problems*（Ausiello 等 *Complexity and Approximation* 的附录）✅
- 入口：[csc.kth.se/~viggo/problemlist/compendium.html](https://www.csc.kth.se/~viggo/problemlist/compendium.html)。最后更新于 2000 年；子编辑为 Halldórsson、Karpinski、Woeginger（调度部分）。
- 顶层分类：Graph Theory（Covering & Partitioning、Subgraphs & Supergraphs、Vertex Ordering、Iso-/Other Morphisms、Misc）、Network Design（Spanning Trees、Cuts & Connectivity、Routing、Flow、Misc）、Sets & Partitions、Storage & Retrieval、Sequencing & Scheduling（单处理器、多处理器、Shop、Misc）、Mathematical Programming、Algebra & Number Theory、Games & Puzzles、Logic、Automata & Language Theory、Program Optimization、Miscellaneous。同上。
- NPO 问题的形式定义是**四元组 (I, sol, m, goal)**：实例集、可行解集、度量（目标）、max/min。来源：[Introduction](https://www.csc.kth.se/~viggo/wwwcompendium/node2.html)。
- **每个条目的字段**：INSTANCE、SOLUTION、MEASURE、Good News（近似算法结果）、Bad News（难近似结果）、Comment（相关变体与特例）、Garey and Johnson（交叉编号）。来源：[示例条目](https://www.csc.kth.se/~viggo/wwwcompendium/node12.html)。
- **对本系统的意义**：(I, sol, m, goal) 可以直接作为签名的最小骨架：I 对应输入 schema，sol 对应解 schema 与可行性检查器，m 对应目标函数，goal 对应方向。变体关系只写在自由文本 Comment 里，不能机读，这一点需要改进。

### 4.3 OR-Library（Beasley）✅
- [people.brunel.ac.uk/~mastjjb/jeb/info.html](https://people.brunel.ac.uk/~mastjjb/jeb/info.html)。按领域平铺列目录，共 32 个主题，例如：Assignment、Bin packing（1D/2D）、Capacitated MST、Crew scheduling、GAP、Graph colouring、Knapsack（多需求多维、多维）、LP、Location（容量/无容量仓库选址、p-hub、p-median）、Lot sizing、Network flow、Portfolio、Scheduling（飞机降落、公共交货期、flow shop、混合再入、job shop、lot streaming、open shop、人员任务、加权拖期）、Set covering/partitioning、Resource-constrained shortest path、Steiner、3D/2D cutting/packing（含 guillotine/non-guillotine、strip、圆）、Timetabling、TSP、UBQP、Unit commitment、Vehicle routing（周期、two-echelon 等）。他人维护的外链还包括 QAP、RCPSP、MaxCut、SAT、SDP、随机规划等。
- 特点：只有领域目录，没有签名，也没有关系。可以当作"覆盖面检查清单"。

### 4.4 TSPLIB95 ✅
- 主页：[comopt.ifi.uni-heidelberg.de/software/TSPLIB95](http://comopt.ifi.uni-heidelberg.de/software/TSPLIB95/)。问题类型有 TSP、HCP、ATSP、SOP、CVRP；主页还链到 Close-Enough TSP、TSP with Neighborhoods、Orienteering 等外部变体。
- 格式文档 tsp95.pdf（Reinelt）（镜像：[uni-bonn](https://www.or.uni-bonn.de/lectures/ws17/co_exercises/programming/tsp/tsp95.pdf)）。文件分为 specification 部分和 data 部分：
  - `TYPE`：TSP | ATSP | SOP | HCP | CVRP | TOUR
  - `DIMENSION`、`CAPACITY`（CVRP）
  - `EDGE_WEIGHT_TYPE`：EXPLICIT | EUC_2D | EUC_3D | MAX_2D/3D | MAN_2D/3D | CEIL_2D | GEO | ATT | XRAY1/2 | SPECIAL
  - `EDGE_WEIGHT_FORMAT`：FUNCTION | FULL_MATRIX | UPPER_ROW | LOWER_ROW | UPPER_DIAG_ROW | …（共 10 种）
  - `EDGE_DATA_FORMAT`：EDGE_LIST | ADJ_LIST（非完全图）
  - `NODE_COORD_TYPE`：TWOD / THREED / NO_COORDS；`DISPLAY_DATA_TYPE`
  - data 部分包括 NODE_COORD / DEPOT / DEMAND / EDGE_DATA / FIXED_EDGES / TOUR / EDGE_WEIGHT 等 SECTION。【SECTION 全名只是部分核对过】
- **对本系统的意义**：`TYPE` 是问题类，`EDGE_WEIGHT_TYPE`/`FORMAT` 是输入表示，两者正交。这说明签名里"问题语义"和"数据表示"应当分开（例如对称 vs 非对称是语义属性，EUC_2D vs EXPLICIT 是表示属性；同一语义可能有多种表示，适配器在表示之间转换）。

### 4.5 MIPLIB 2017 ✅
- [miplib.zib.de](https://miplib.zib.de/)；论文 Gleixner 等 (2021), *Math. Prog. Comp.*, DOI [10.1007/s12532-020-00194-3](https://link.springer.com/doi/10.1007/s12532-020-00194-3)，预印本 [optimization-online 7285](https://optimization-online.org/wp-content/uploads/2019/07/7285.pdf)。
- 从 5721 个提交实例中选出 Collection 1065 个、Benchmark 240 个；状态分为 easy（≤1h、≤16 线程、开箱求解器）/ hard / open。
- **标签**（[tag 页](https://miplib.zib.de/tag_collection.html)，页面截断，可能不全）：benchmark、benchmark_suitable、binary、mixed_binary、general_linear、decomposition、feasibility（无目标）、infeasible、numerics、aggregations、precedence、variable_bound、set_partitioning、set_packing、set_covering、cardinality、invariant_knapsack、equation_knapsack、knapsack、integer_knapsack、binpacking 等。论文 §7 还提到 indicator 约束、已知好分解等标签。
- **17 类线性约束分类**（论文 Table 5，从最特殊到最一般排列，取第一个匹配的类型）：Empty、Free、Singleton、Aggregation、Precedence、Variable Bound、Set Partitioning、Set Packing、Set Covering、Cardinality、Invariant Knapsack、Equation Knapsack、Binpacking、Knapsack、Integer Knapsack、Mixed Binary、General Linear。
- **105 个特征，分 11 组**（论文 Table 4）：Size、Variable types、Objective nonzero density、Objective coefficients、Variable bounds、Matrix nonzeros、Matrix coefficients、Row dynamism、Sides、Constraint classification（17 类各自的比例，外加 indicator 比例）、Decomposition（GCG 给出的分解）。
- **对本系统的意义**：(1)"从特殊到一般排序、取首个匹配"是一种**自动识别结构子类**的可执行规则，可以直接用来从 MILP 实例反推它含有哪些组合结构（set cover、knapsack 等）。(2) 它是 MILP 类实例特征的现成模板。

### 4.6 QPLIB ✅ ← 签名码的最佳范例
- [qplib.zib.de](https://qplib.zib.de/)；Furini 等 (2018), *Math. Prog. Comp.*, DOI 10.1007/s12532-018-0147-4。从 8164 个提交中选出 319 个离散实例和 134 个连续实例；格式为 .qplib 与 AMPL .mod。
- **三字母码 OVC**（[doc](https://qplib.zib.de/doc.html)）：
  - **O 目标**：L 线性 / D 凸（min）或凹（max）且 Q 对称 / C 凸或凹（不要求对称）/ Q 一般二次
  - **V 变量**：C 全连续 / B 全二元 / M 二元+连续 / I 全整数 / G 一般混合（含非二元整数）
  - **C 约束**：N 无约束（非二元变量也无界）/ B 只有界 / L 线性 / D 凸二次（对称）/ C 凸二次（不要求对称）/ Q 一般二次
  - 例：`QBL` 表示带线性约束的非凸二次目标 0-1 规划；`LMQ` 表示线性目标、二元+连续变量、非凸二次约束。
- **为什么好**：(1) 每个字母位置是一个**全序或偏序维度**（如约束 N ⊂ B ⊂ L ⊂ D ⊂ C ⊂ Q；变量 B ⊂ M ⊂ G、C ⊂ M ⊂ G…），所以"A 是 B 的特例"可以**逐位比较**；(2) 码短，人和机器都能读；(3) 凸性被当作一等维度（对算法适用性至关重要）。这里的偏序是我从定义推出来的，QPLIB 没有明说。

---

## 5. 数学规划分类与"求解器如何声明支持的问题类"

### 5.1 NEOS Guide 分类 ✅
- [neos-guide.org/guide/types](https://neos-guide.org/guide/types/)：顶层划分为 convex vs nonconvex、continuous vs discrete、unconstrained vs constrained、deterministic vs stochastic（不确定性）。continuous 下面再按约束类型（线性 / 非线性 / 凸）和光滑性细分；discrete 下面有 integer programming 和 combinatorial optimization；不确定性下面有 stochastic programming 和 robust optimization。页面上的 LP/QP/SOCP/SDP/MINLP 等叶子节点我没有逐一核对。
- NEOS Server 求解器分类（[solvers](https://neos-server.org/neos/solvers/index.html)）：Bound Constrained、Combinatorial Opt & IP、Complementarity、Extended Math Programming、Global、Linear Network、LP、MPEC、MILP、Mixed Integer Nonlinearly Constrained、Mixed-Integer Optimal Control、Nonlinearly Constrained、SOCP、Stochastic LP 等 15 类。输入格式有 AMPL、GAMS、MPS、LP、NL，以及专用格式 TSP（concorde）、DIMACS、CBF（MOSEK）、SMPS 等。✅

### 5.2 GAMS 模型类型 ✅
- [GAMS UG: Model and Solve](https://www.gams.com/latest/docs/UG_ModelSolve.html)：LP、MIP、RMIP、NLP、MCP、MPEC、RMPEC、CNS（方程组）、DNLP（非光滑）、RMINLP、MINLP、QCP、MIQCP、RMIQCP、EMP。
- 特点：用户在 `solve ... using <type>` 里声明模型类型，GAMS 据此选择求解器；**松弛类型（R*）**显式存在，相当于一条"放松整数性"的归约边。

### 5.3 MathOptInterface（JuMP）"function-in-set" ✅ ← 求解器声明能力的最佳机制
- 标准形式：min f₀(x)，约束写成 fᵢ(x) ∈ Sᵢ（[MOI standard form](https://jump.dev/MathOptInterface.jl/stable/manual/standard_form/)）。
  - 函数类型：VariableIndex、VectorOfVariables、ScalarAffine、ScalarQuadratic、ScalarNonlinear、Vector{Affine,Quadratic,Nonlinear}
  - 集合类型：LessThan/GreaterThan/EqualTo/Interval/Integer/ZeroOne/Semicontinuous/Semiinteger；锥（Zeros、Nonnegatives、SecondOrderCone、ExponentialCone、PowerCone、PSD 等）；组合约束（SOS1/2、Indicator、Complements、AllDifferent、Circuit 等）
- 求解器通过 `supports_constraint(model, F, S)::Bool` 声明自己支持哪些 F-in-S 约束（[MOI reference: constraints](https://jump.dev/MathOptInterface.jl/stable/reference/constraints/)）。不支持的约束由 **bridges** 自动改写（例如把 Interval 拆成两个不等式）。bridges 机制是我凭记忆写的，【未在本次抓取中核实】，但它是 MOI 的核心特性。
- **对本系统的意义**：这是"能力声明 + 自动归约（bridge）"的工业级实现。问题签名可以表示成 {(F, S) 对的集合 + 目标函数类型}，算法声明自己支持的 (F, S) 集合，匹配时允许经过 bridge 链。问题类之间的"适配器"就相当于 bridges。

---

## 6. 连续黑箱：COCO/BBOB 与 ELA

### 6.1 bbob 24 个函数，分 5 组 ✅
- [COCO bbob](https://numbbo.github.io/coco/testsuites/bbob)：
  1. **Separable**：f1 Sphere、f2 Ellipsoidal、f3 Rastrigin、f4 Büche-Rastrigin、f5 Linear Slope
  2. **Low or moderate conditioning**：f6 Attractive Sector、f7 Step Ellipsoidal、f8 Rosenbrock、f9 Rosenbrock rotated
  3. **High conditioning, unimodal**：f10 Ellipsoidal、f11 Discus、f12 Bent Cigar、f13 Sharp Ridge、f14 Different Powers
  4. **Multimodal, adequate global structure**：f15 Rastrigin、f16 Weierstrass、f17 Schaffer F7、f18 Schaffer F7 ill-cond.、f19 Griewank-Rosenbrock
  5. **Multimodal, weak global structure**：f20 Schwefel、f21 Gallagher 101、f22 Gallagher 21、f23 Katsuura、f24 Lunacek bi-Rastrigin
- 维度 2/3/5/10/20/40，每个函数 15 个实例（实例之间只差旋转、缩放、平移），也可以生成任意维度和实例数。
- 全部套件（[testsuites](https://numbbo.github.io/coco/testsuites)）：bbob、bbob-noisy、bbob-biobj、bbob-largescale、bbob-mixint、bbob-biobj-mixint、bbob-constrained。

### 6.2 bbob-constrained ✅（部分）
- 54 个非线性约束函数，约束个数不等，有 active 也有 inactive（[COCO](https://numbbo.github.io/coco/testsuites/bbob-constrained)）；维度 2–40（[Optuna hub](https://hub.optuna.org/benchmarks/bbob_constrained/)）。
- 构造方式（若干目标函数 × 若干种约束数）【未核实具体数字】：一篇早期综述说初版用了 8 个目标函数（[arXiv:1806.04563](https://arxiv.org/pdf/1806.04563)），与常见说法"9 × 6 = 54"矛盾，须查 Dufossé 等的原文。

### 6.3 bbob-mixint ✅
- 由 bbob/bbob-largescale 离散化而来，80% 的变量被离散化（[COCO](https://numbbo.github.io/coco/testsuites/bbob-mixint)）。单目标 24 个函数，双目标 bbob-biobj-mixint 92 个；维度 5/10/20/40/80/160，每个函数 15 个实例。来源：Tušar, Brockhoff, Hansen, GECCO 2019（[core.ac.uk PDF](https://core.ac.uk/download/195831574.pdf)）。整数变量的取值个数（2/4/8/16）【未核实】。

### 6.4 ELA（Exploratory Landscape Analysis）✅
- Mersmann 等 (2011) GECCO, DOI 10.1145/2001576.2001690（[dblp](https://dblp.uni-trier.de/rec/conf/gecco/MersmannBTPWR11.html)）：50 个低层特征，分 6 类——y-Distribution、Meta-Model、Convexity、Local Search、Levelset、Curvature。它们与专家定义的高层属性相对应，例如多峰程度、可分性、吸引盆大小均匀性、平台数量。来源：[Kerschke & Trautmann 2019, arXiv:1711.08921](https://arxiv.org/abs/1711.08921)。
- 高层属性的完整清单（8 项：multimodality、global structure、separability、variable scaling、search space homogeneity、basin size homogeneity、global-to-local optima contrast、plateaus）【部分核实：多峰、可分、吸引盆均匀、平台已确认，其余来自记忆】。
- flacco（R）有 300+ 特征，分 17 个特征集（同上 arXiv）；Python 接口 pflacco 包含 classical ELA、cell mapping（angle / convexity / gradient homogeneity）、dispersion、information content、nearest better clustering、PCA、local optima network 等（[pflacco docs](https://pflacco.readthedocs.io/en/latest/)）。
- Kerschke & Trautmann 的实验用 50·d 个 LHS 样本计算 102 个特征。convexity、curvature、local search 三组需要额外的函数评估（同上 arXiv）。**特征有计算成本**，签名或特征元数据里应当记录成本（参见 ASlib 的 feature_costs）。

---

## 7. 每个问题类的实例特征

### 7.1 Instance Space Analysis（ISA）/ MATILDA ✅
- 方法论：Smith-Miles & Muñoz, "Instance Space Analysis for Algorithm Testing: Methodology and Software Tools", *ACM Computing Surveys* (2023), DOI 10.1145/3572895（[作者 PDF](https://andremun.github.io/files/Smith-MilesXX.pdf)）。框架基于 Rice 的 P（问题空间）、I（实例）、F（特征）、A（算法）、Y（性能）。
- [MATILDA](https://matilda.unimelb.edu.au/matilda/) 的优化领域库：TSP、Graph Coloring、MaxCut、Knapsack、Container Loading、Bin Packing、LP、MIP、Black-Box、多目标连续黑箱、Job Shop、Timetabling、Max Flow、QAP（共 14 个）。
- **Graph coloring**（Smith-Miles, Baatar, Wreford, Lewis 2014, *COR* 45:12–24，[预印本](https://www.rhydLewis.eu/papers/COR_RhydFINAL.pdf)）：18 个特征。
  - 节点/边：顶点数、边数、密度、平均度、度的标准差
  - 路径/环：平均最短路长、直径、girth、平均与标准差 betweenness、聚类系数、Szeged index、Beta（偶闭合游走比例，衡量二部性）
  - 谱：energy、邻接矩阵特征值标准差、algebraic connectivity（Laplacian 第二小特征值）、eigenvector centrality 的均值与标准差
- **Knapsack**（Smith-Miles, Christiansen, Muñoz 2021, *COR* 128:105184，[PDF](https://andremun.github.io/files/Smith-Miles21.pdf)）：23 个特征概念，对原实例和约简后实例各算一遍，共 44 个特征。包括 Dominant Pairs、Smaller Better Pairs、Capacity Fraction、权重与收益相关系数、LP 上界与贪心下界之差（Approximation Gap）、权重/收益/效率的变异系数、可固定变量比例、Subset-Sum likeness、Even-Odd likeness、改进的 Balas-Zemel 度量、最大/最小基数与基数差、polyfit 系数、贪心剩余容量等。只有 Dominant Pairs 和 Smaller Better Pairs 是 O(n²)，其余都是 O(n) 级别。
- **综述**：Smith-Miles & Lopes (2012) "Measuring instance difficulty for combinatorial optimization problems", *COR* 39(5)（[PDF](https://www.cs.ubc.ca/labs/beta/EARG/stack/2012_ComputersAndOperationResearch_SmithMiles_MeasuringInstanceDifficulty.pdf)），覆盖 assignment、TSP、knapsack、bin packing、graph、timetabling、CSP。
  - TSP：是否非对称、是否满足三角不等式、成本矩阵方差、城市聚类分布（聚类数与城市数之比在 0.1–0.11 时 LK 最难）、离群点分布
  - Knapsack：权重与收益的相关结构（Pisinger 的 uncorrelated / weakly / strongly correlated）、数据范围 R、约束松紧比、Hall & Posner 特征集
  - Bin packing：权重范围 [v_L, v_U] 相对容量的位置（"triplets"，v_L=1/4、v_U=1/2 时难）、平均权重接近 1/n（n≥3）时难、和恰为容量的物品对比例（Gent）
  - 通用景观指标：自相关/崎岖度、fitness-distance correlation
  - 文中还讨论了把一个问题的特征迁移到结构相似的问题上，这对共享特征的类层级有用。

### 7.2 SATzilla / Hutter 等 (2014) 经验性能模型特征 ✅
- Hutter, Xu, Hoos, Leyton-Brown, "Algorithm runtime prediction: Methods & evaluation", *AIJ* 206:79–111（[ar5iv 1211.0906](https://ar5iv.arxiv.org/html/1211.0906)）。三套特征：
  - **SAT（138）**：Problem size 7、Variable-clause graph 10、Variable graph 9、Clause graph 10、Balance 13、Proximity to Horn 6、DPLL probing 7、LP-based 6、Local search probing 22、Clause learning 18、Survey propagation 18、Timing 12
  - **MIP（121）**：Problem type & size 25、Variable-constraint graph 24、Linear constraint matrix 24、Objective 18、LP-based 4、RHS 6、Presolving 6、Probing cut usage 5、Probing result 4、Timing 5
  - **TSP（64）**：Problem size 1、Cost matrix 3、MST 7、Cluster distance 3、Local search probing 18、Branch & cut probing 11、Ruggedness 1、Timing 6、Node distribution 14
- SATzilla（Xu 等 2008 JAIR）用了其中 48 个较便宜的特征，排除了 CG、VG、LP 等昂贵特征组。来源：[SATzilla arXiv:1111.2249](https://arxiv.org/pdf/1111.2249) 和二手综述【48 这个数字来自二手资料】。
- **模式**：特征分为"静态结构特征"和"probing 特征"（跑一小段算法再统计，如 DPLL/LS/B&C probing），并单独记录 **Timing**（特征的计算成本）。

### 7.3 ASlib（算法选择基准格式）✅ ← 性能矩阵存储模板
- Bischl 等 (2016) *AIJ* 237:41–58（[coseal.net/aslib](https://www.coseal.net/aslib/)）。规范见 [aslib-spec/format.md](https://raw.githubusercontent.com/coseal/aslib-spec/master/format.md)。
- 一个场景包含：`description.txt`（YAML：scenario_id、performance_measures、maximize、performance_type、algorithm_cutoff_time/memory、features_cutoff_time/memory、feature_steps、default_steps、features_deterministic/stochastic、metainfo_algorithms…）、`algorithm_runs.arff`（性能和 runstatus）、`feature_values.arff`、`feature_runstatus.arff`、`feature_costs.arff`、`cv.arff`、`ground_truth.arff`、`algorithm_feature_*.arff`、`citation.bib`。
- 现有场景覆盖 SAT、MAXSAT、CSP、QBF、ASP、TSP、MIP、TTP、BNSL、CPMP、IPC 等（[aslib_data](https://github.com/coseal/aslib_data)）。
- **对本系统的意义**：ASlib 的"scenario"大致等于一个问题类。性能矩阵（instance × algorithm × measure + runstatus）、特征（按 feature_step 分组、带成本和运行状态）、截止时间都有标准字段，可以直接作为公共库性能矩阵的存储层。缺的是**跨 scenario 的类关系**，这一层要我们自己设计。

---

## 8. LLM 时代的自然语言优化数据集

| 数据集 | 规模 | 问题类型标签 | 其他标签 | 来源 |
|---|---|---|---|---|
| NL4Opt（NeurIPS 2022） | 1101 道 LP 文字题（train 713 / dev 99 / test 289） | 只有 LP | 6 个领域：sales、advertising、investment（源域）；production、transportation、sciences（目标域，只在 dev/test 出现） | [arXiv:2303.08233](https://arxiv.org/html/2303.08233) ✅ |
| MAMO | 1209 题 | ODE 346（一阶/二阶/方程组）、Easy_LP 652（高中水平，按 MILP 描述）、Complex_LP 211（本科水平，LP+MILP） | 没有逐题的 LP/MILP 标签 | [arXiv:2405.13144](https://arxiv.org/html/2405.13144) ✅ |
| IndustryOR（ORLM 论文） | 100 道真实 OR 题 | LP、IP、MIP、NLP、Others 五类 | 三个难度等级；论文中行业数一处写 8 个、一处写 13 个，前后矛盾 | [arXiv:2405.17743](https://arxiv.org/html/2405.17743) ✅ |
| OptMATH | Bench 166/193 两个版本（二手说法） | LP、MILP、IP、NLP、SOCP、other | 45 个种子问题类（Knapsack、Set Cover、Bin Packing、Facility Location、MCF、Job/Flow Shop、TSP、CVRPTW…），归为 9 个大类：Assignment & Resource Allocation、Combinatorial、Cutting & Packing、Domain-Specific、Facility Location、Financial & Revenue、Network Flow、Production Planning & Scheduling、Transportation & Routing；每类配一个实例生成器；按 LP 文件长度分 5 个难度级 | [arXiv:2502.11102](https://arxiv.org/html/2502.11102) ✅ |
| OptiBench（ICLR 2025） | 605 题 | 线性/非线性 × 有表格/无表格，共 4 类；变量含整数和混合整数 | 是否有表格数据 | [arXiv:2407.09887](https://arxiv.org/html/2407.09887v2) ✅（各类占比未核实） |

- 结论：这些数据集的问题类型标签基本停留在数学规划层（LP/MILP/NLP/SOCP），粒度太粗，判断不了算法适用性。OptMATH 的"种子问题类 + 实例生成器 + 9 个大类"最接近我们的需求：问题类 ↔ 生成器 ↔ 规范形式。不同论文给同一数据集的标签互不一致（[二手比较](https://arxiv.org/pdf/2505.11792)），所以**不能依赖外部标签，签名要由系统自己计算**。

---

## 9. 综合：适合本系统的问题签名与继承编码

### 9.1 哪些维度适合做机器可检查的签名
按"可从实例或模型**自动判定**"和"影响**算法适用性**"两条标准筛选：

| 维度 | 取值（建议） | 来源依据 | 可自动检查？ |
|---|---|---|---|
| `decision_structure` 解的组合结构 | permutation / sequence-set（多路线）/ subset / assignment(map) / partition / graph-subset（树、路径、割）/ continuous vector / mixed | Compendium 的 SOLUTION 字段、Vidal 的 ASSIGN/SEQ | 由解 schema 判定 ✅ |
| `var_domain` | B / I / C / M / G（直接用 QPLIB 的 V 码） | QPLIB | ✅ |
| `objective_form` | L / convex-Q / Q / nonlinear-smooth / nonsmooth / black-box；加上 `sense` 和 `n_objectives` | QPLIB O 码、GAMS、NEOS、COCO biobj | 部分（凸性检测较难，可标 unknown） |
| `objective_aggregator`（组合问题） | sum / max(bottleneck) / weighted-sum / count；例如 Graham γ 的 ΣC_j 和 C_max | Graham γ | ✅ |
| `constraint_set` | 一组 (F, S) 对（MOI 风格）+ 领域约束标志（capacity、time-window、precedence…） | MOI、MIPLIB 17 类、Graham β、VRP 属性 | ✅ |
| `attribute_flags`（领域内） | 例如 VRP：{capacity, TW-hard, TW-soft, multi-depot, hetero-fleet, backhaul, PD, split, open, periodic, TD}，每个标注 ASSIGN/SEQ/EVAL 类别 | Vidal 2013、Braekers 2016 | ✅（由输入字段存在性推断） |
| `information_mode` | static / online（不可撤销）/ dynamic（可重规划）/ stochastic（已知分布）/ robust | Braekers 第 4 类、Graham `online-r_j`、在线装箱 | 声明 + 接口检查 |
| `input_schema` | 规范化的数据 schema（如 `coords_2d`、`dist_matrix`、`items[w,h,d,b,p]`）；表示属性（EUC_2D/EXPLICIT、对称/非对称、是否满足三角不等式）单独列出 | TSPLIB 的 TYPE 与 EDGE_WEIGHT_TYPE 分离、2DPackLib 统一格式 | ✅ |
| `size` | 主规模参数（n、m、d）及区间；与 BBOB 维度、CVRPLIB 规模对应 | 各库 | ✅ |
| `evaluation_cost` | 廉价可解析 / 昂贵黑箱（评估预算） | COCO | 声明 |

- 建议把**语义签名**（上表前 7 行）和**表示签名**（input_schema、size）分开。语义签名决定"算法理论上是否适用"，表示签名决定"需要哪个适配器"。依据：TSPLIB 把 TYPE 和 EDGE_WEIGHT_TYPE 分开；MOI 把"支持的约束类型"和"经 bridge 改写"分开。

### 9.2 继承/变体的推荐编码：**基类 + 分面标志 + 偏序，显式树只用于导航**
1. **基类（base problem）**：用小而稳定的规范类作锚点，如 TSP、CVRP、BPP-1D、KP-01、SetCover、GraphColoring、1|·|·、MILP、BBOB-continuous。每个基类配一个 Compendium 式卡片：I / sol / m / goal + 可行性检查器 + 规范输入 schema。
2. **分面标志（feature flags）**：变体 = 基类 + 一组属性标志，照 Graham β、QPLIB 字母位、Vidal 属性的做法。**规范名**（如 "CVRPTW"）只是某个标志组合的别名，类似 Zoo 的 `aliases` 和 Wäscher 的命名规则。
3. **偏序关系**：在每个分面内定义取值的偏序（例如 QPLIB 约束 N ⊂ B ⊂ L ⊂ D ⊂ Q；时间窗 none ⊂ hard；车队 homogeneous ⊂ heterogeneous），问题之间的"特例"关系就**按分面逐个比较**。跨分面的特殊关系（例如"单机是两机的特例"这种需要构造的情形）用 Zoo 式的**复合归约**单独登记，然后求传递闭包。
4. **跨基类的归约/适配器**：显式建一张有向边表，每条边写明 (源类, 目标类, 映射函数, 解回译函数, 保最优/保近似比/只是启发式, 规模膨胀)。例如 TSP → CVRP（1 车、容量 ∞）、HCP → TSP、KP → MILP、BPP → MILP、任意问题 → black-box（用罚函数）。这相当于 MOI 的 bridges 和 GAMS 的 R* 松弛。
5. **算法适用性推导**：算法声明它"原生支持"的签名区域（MOI 的 supports_constraint 风格），适用集合 = 原生区域 ∪ 经适配器可达的区域。性能矩阵里要区分"原生"和"经适配器"两种成绩。
6. **显式树**（领域 → 族 → 基类）只用于浏览和统计，例如 Compendium 的顶层分类或 OptMATH 的 9 大类。**不要用树表达继承**，因为变体天然是多重继承（CVRPTW 既是 CVRP 的变体，也是 VRPTW 的特例）。

### 9.3 坑点
- **分类维度不互斥、变体是组合爆炸**：Braekers 明确指出类别不互斥，单棵树表达不了；Vidal 的 15 种属性组合起来就有大量变体。→ 用分面加偏序，不用树。
- **"特例"关系不一定意味着算法可迁移**：CVRP 的算法在 TSP 上合法，但往往远逊于专用 TSP 算法；反过来，TSP 算法要上 CVRP 必须加适配器。→ 性能矩阵里要分开记录"适用"和"擅长"，归约边上要标注质量损失。
- **同一语义有多种表示**：坐标与距离矩阵、对称与非对称存储（TSPLIB 有 10 种 EDGE_WEIGHT_FORMAT）。→ 签名里把表示分开，适配器负责转换，否则会把一个类拆成很多假类。
- **"近似属性"难以自动判定**：凸性（QPLIB 2017 和 2025 两次修正凸性信息，见 [qplib.zib.de](https://qplib.zib.de/)）、三角不等式、可分性。→ 允许取值 unknown，并记录判定方法和置信度。
- **在线/动态不是参数，而是接口**：在线算法要处理流式输入并做不可撤销决策，不能与离线算法共用同一个评测器。→ `information_mode` 不同则评测协议不同。
- **外部标签不可靠**：各 LLM 数据集的标签互相矛盾（MAMO 被标成 LP/IP/MILP 不等）；MIPLIB 的 tag 页面也可能不全。→ 签名由系统从模型或实例自动计算，外部标签只作参考。
- **结构是隐藏的**：MILP 实例里常含 set cover、knapsack 等子结构。→ 用 MIPLIB 17 类"从特殊到一般、取首个匹配"的规则自动识别，作为签名的补充特征。
- **特征有成本、可能失败**：ELA 有些特征组需要额外评估；SAT/MIP 的 probing 特征可能超时。→ 照 ASlib 记录 feature_costs 和 feature_runstatus。
- **实例分布偏差**：ISA 指出经典库在实例空间里覆盖不全（例如 knapsack 的 Pisinger 类）。→ 每个类都要配实例生成器（参照 OptMATH 和 ISA），并在实例空间里检查覆盖度。
- **命名冲突**：同名不同义，例如 "VRPPD" 与 "PDP"，"Mixed Fleet" 与 "HFVRP"，"SOP" 在 TSPLIB 里指 sequential ordering problem，别处可能另有所指。→ 一律以签名为主键，名字只是别名表。

---

## 附：本次未能核实、使用前需查原文的条目
1. Wäscher 2007 的 6 个 basic types 全名和所有 refined 类型缩写（MHLOPP、MIKP、RBPP 等）。
2. Eksioglu 2009 原版分类的完整条目（目前用的是 Braekers 改编版）。
3. Garey & Johnson 编号前缀与类别的一一对应。
4. bbob-constrained 的构造方式（几个目标函数 × 几种约束数）；bbob-mixint 整数变量的取值个数。
5. ELA 8 个高层属性的完整名单。
6. MOI bridges 机制的细节（本次只核实了 supports_constraint）。
7. CVRPLIB VRPTW 板块的实例集；Braekers 期刊版与预印本的差异；SATzilla 2008 用的特征数（48）。
