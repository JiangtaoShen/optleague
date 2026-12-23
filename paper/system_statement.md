# Formal statement of the system

> First draft, 2026-12-19, for the code at main `cd1cb32`. Symbols map one to one to objects in the code; see "In the code" at the end of each section. The framework has since moved to v6 (`reports/framework_v6.md`): one table of raw results, a metric per side and round, and a fixed number of evaluations replace the reference multiple and the sampled matches described here. This text is still to be brought up to date.

**In one sentence:** OptLeague is a two-player zero-sum game over an open, growing space of combinatorial optimization problems and algorithms. One LLM with frozen weights serves as the best-response oracle of both players and as the meta-solver, and all learning happens in the persistent external memory of each side. The object of study is not the equilibrium of the game but how the level of the expert "model + role + memory" on fixed held-out tasks changes over time.

> **OptLeague** is a two-player zero-sum game over an open, growing space of combinatorial-optimisation problems and algorithms, in which a frozen LLM acts as the best-response oracle for both players and as the meta-solver, and all learning occurs in the players' persistent external memory $S_t$; the object of study is the expertise of $(\pi_\theta,\rho,S_t)$ on fixed held-out tasks as a function of $t$.

In structure it is isomorphic to PSRO / double oracle, with three differences:
- best responses are code written by an LLM;
- learning happens only in memory;
- the strategy space (the problem types) itself expands.

---

## 1. Basic objects of the game

- **Problem type** $\tau \in \mathcal{T}_t$: each type has an objective $f_\tau$, rules of validity and a reference solver $r_\tau$. Initially $\mathcal{T}_0=\{\text{OBPP},\text{TSP},\text{CVRP}\}$. The problem side can define new types, so $\mathcal{T}_t \subseteq \mathcal{T}_{t+1}$.
- **Problem** (a strategy of the problem side) $p=(\tau, g_p)$: the generator $g_p$ makes instances from seeds, i.e. an instance distribution $x\sim\mathcal{D}_p$.
- **Algorithm** (a strategy of the algorithm side) $a$: maps an instance to a solution $a(x)$ within the time budget $b_\tau$.
- **Payoff on one instance (gap):**
$$
\mathrm{gap}(a,x)=\operatorname{clip}_{[-1,1]}\!\left(\frac{f_\tau(a(x))-f_\tau(r_\tau(x))}{|f_\tau(r_\tau(x))|}\right),\qquad 1 \text{ if the run fails or the solution is invalid.}
$$
- **Payoff matrix** (only entries of the same type meet):
$$
G(p,a)=\mathbb{E}_{x\sim\mathcal{D}_p,\;s}\big[\mathrm{gap}(a,x)\big].
$$
  The problem side maximizes $G$ and the algorithm side minimizes it: a zero-sum game.
- **Normalized gap**, on the scale of the first algorithm $a^{0}_\tau$ of the type (a simple method):
$$
\mathrm{ngap}(a,x)=\mathrm{gap}(a,x)/\mathrm{gap}(a^{0}_\tau,x).
$$
  0 means as good as the reference solution, 1 as good as the first algorithm.

**Reference solver $r_\tau$:**
- OBPP uses a lower bound;
- TSP uses one run of LKH;
- CVRP uses PyVRP;
- a type defined by the problem side uses its own `solver.py`.

For CVRP and self-defined types the reference solver has reference_time times the time of an algorithm; the Meta sets this multiple within [0.5, 10].

*In the code:* `seos/classes/` (initial types), `seos/catalogue.py` (self-defined types), `seos/worker/host.py: gaps`, `seos/views.py` (ngap).

## 2. Agents: fixed policy, changing memory

The three agents $i\in\{M,P,A\}$ (Meta, problem side, algorithm side) share one model $\pi_\theta$ with **frozen weights**. They differ only in the role prompt $\rho_i$ and in their **memory state**:
$$
S^i_t=\big(K^i_t,\;\Sigma^i_t,\;L^i_t,\;H^i_t,\;C^i_t\big)
$$

| Symbol | Meaning | Files | How it is updated |
|---|---|---|---|
| $K$ | notes, code modules, handover note | `kb/`, `kb/tools/`, `kb/handover.md` | rewritten freely |
| $\Sigma$ | skills: what to do in a kind of situation, surfacing when relevant | `kb/skills/<name>/SKILL.md` | rewritten freely, within a format |
| $L$ | admitted entries (code + README) and their results | `library/` | only grows; entries can retire |
| $H$ | reflections by problem type | `archive/<type>.md` | append only |
| $C$ | conversation context | Claude Code session | temporary |

The Meta has no $L$ or $H$. The history and yardstick tables it reads every round are computed by code and belong to the league, not to the memory of the Meta.

**Bounded context:** when $|C^i_t|>B$ (for all three agents $B=500\text{k}$ tokens, with a model window of 1M), the agent first writes what it wants to keep into $K$ (`handover.md`) and then starts a new conversation, $C\leftarrow\varnothing$.

**Learning is the evolution of memory:** since $\theta$ is never updated,
$$
S^i_{t+1}=U_{\pi_\theta}\big(S^i_t,\;O^i_t\big),
$$
where the update operator $U$ is carried out by **the agent itself** (reflecting, editing notes, writing skills) and $O^i_t$ is what it observes in round $t$: match results, the opponent's code, feedback from the Meta.

An **expert** is the triple
$$
\mathcal{E}^i_t=\big(\pi_\theta,\;\rho_i,\;S^i_t\setminus C^i_t\big).
$$
Apart from the temporary context $C$, everything is files. It can be exported from any snapshot (`seos/export.py`) and handed to another model.

*In the code:* `seos/agents.py` (calls, long conversations, handover), `seos/kb.py`, `seos/skills.py`, `seos/library.py`, `seos/export.py`; prompts in `system/prompts/`.

## 3. Dynamics of a round

Round $t$ passes through five stages:

1. **Plan** (the Meta as meta-solver):
$$
u_t=\pi_\theta\big(\rho_M,\,S^M_t,\,\text{statistics}_t\big).
$$
   $u_t$ contains: the types of the round; the opponent distributions $\sigma^P_t,\sigma^A_t$, i.e. which old entries are recalled; writing time, number of trial runs, number of places in the match, instances per problem; verdicts on new entries (admit or rule a violation); and what is made public. All numbers stay within bounds given in the configuration.
2. **Approximate best responses** (both sides write entries at the same time):
$$
p_{t}\approx\arg\max_{p\,:\,V(p)=1}\ \mathbb{E}_{a\sim\sigma^A_t}G(p,a),\qquad
a_{t}\approx\arg\min_{a}\ \mathbb{E}_{p\sim\sigma^P_t}G(p,a).
$$
   $\arg\max$ and $\arg\min$ are solved approximately by $\pi_\theta(\rho_i,S^i_t,\cdot)$, which can run a limited number of experiments with trial and the local bench.

   $V(p)$ is the **validity constraint**:
   - the entry passes the contract test and lint;
   - the reference solution is feasible;
   - the difficulty comes from structure, not from cheating; the Meta rules on this.
3. **Admission**: entries that pass the checks enter the libraries, $L^P_{t+1}=L^P_t\cup\{p_t\}$, $L^A_{t+1}=L^A_t\cup\{a_t\}$. An entry that fails can be repaired once.
4. **Matches**: $G$ is estimated on the pairs chosen by the plan: new problems against old algorithms, new algorithms against old problems, new against new, recall matches, look-back matches, matches against the first algorithm, and a random yardstick sample.
5. **Reflection**: $S^i_{t+1}=U(S^i_t,O^i_t)$. Each side appends lessons on a problem type to $H$, writes lessons across types into $K$, and turns what works in a kind of situation into a skill in $\Sigma$.

The whole system iterates approximate best responses over the two populations $(L^P_t,L^A_t)$, with the Meta choosing the opponent distribution: the form of PSRO.

**Time:** a round has a hard limit of 40 minutes (only finished work counts, not pauses or downtime). By stage:

| Stage | Time |
|---|---|
| Plan | 7 min (14 min in a review round, at most one in 10 rounds) |
| Writing | set by the Meta within 4–18 min, 15 min by default |
| Repair | at most 4 min |
| Matches | at least 8 min reserved, at most 12 min |
| Reflection | 4 min |

Generated code runs on a Slurm cluster, 16 cores per job, isolated in a bwrap sandbox.

*In the code:* `seos/loop.py` (the five stages), `seos/governance.py` (bounds of the plan, review rounds), `seos/lint.py` (checks), `seos/trial.py`, `seos/transport.py`; parameters in `system/config/default.yaml`.

## 4. Research objective

The game is only the training environment. The research objective is how the level of the expert $\mathcal{E}^i_t$ changes with $t$. It is evaluated on **fixed tasks** outside the league:

- **E2 (algorithm expert)**: on a fixed problem set $\mathcal{Q}$,
$$
\mathrm{E2}(t)=\mathbb{E}_{q\in\mathcal{Q}}\;\mathbb{E}_{x\sim\mathcal{D}_q}\Big[\mathrm{ngap}\big(a^{(t)}_q,x\big)\Big],\qquad a^{(t)}_q=\pi_\theta(\rho_A,S^A_t,q).
$$
  Hypothesis: $\mathrm{E2}(t)$ falls with $t$, does not get worse on early problems (no forgetting), and starts better on unseen types (faster learning).
- **E1 (problem expert)**: on fixed problem-writing tasks, the difficulty and discrimination, for a fixed panel of solvers, of the problems written by snapshot $S^P_t$. Hypothesis: both rise with $t$ while the validity rate $V$ does not fall.

Because $\theta$ and the tasks are fixed, any change in $\mathrm{E}(t)$ can only come from $S_t$. This leads directly to:
- **ablation of memory components**: remove one of $\Sigma$, $K$, $H$, $L$ and evaluate again;
- **transfer**: hand $S_t$ to another model $\pi_{\theta'}$.

The claims and their experiments are in `claims_and_experiments.md`.

## 5. Position relative to existing work

| Dimension | Existing work | This system |
|---|---|---|
| Where learning is stored | weight updates (AlphaZero; reinforcement learning in PSRO) | only the external memory $S$ is updated |
| Representation of a strategy | neural network | executable code plus documents (like FunSearch, AlphaEvolve) |
| Environment | fixed | generated by the problem side, with an expanding set of types (open-endedness, like POET) |
| Meta-solver | Nash equilibrium or uniform distribution | an LLM agent that adapts |
| Product | a policy | an expert that can be exported and transferred (memory plus skills) |

Existing work that pits algorithms against problems: ASRO (ICML 2026), EALG. Before writing "the first to let agents define entirely new problem types", recent literature has to be checked in full.

## Open points and points to verify

- "The difficulty comes from structure" in $V(p)$ rests only on the judgement of the Meta for now. The paper needs an operational definition, tested with E4 (human review, cheating samples).
- Which "best known solution" serves as the reference for difficulty in E1, especially for self-defined types.
- Whether the variance of the estimate of $G$ (4 instances per problem, seeds) is small enough to support the decisions of the Meta; it can be estimated from run data.
- Every reference cited in the table is to be checked against the original before it goes into the paper.
