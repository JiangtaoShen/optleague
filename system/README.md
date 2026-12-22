# Self-evolving optimization software

Two sides compete in rounds on combinatorial problems: one poses problems, the other writes algorithms, and a Meta-Agent
steers the contest. The league starts with TSP and CVRP; from then on the problem side defines problem types of its own.
The three LLM agents run on this machine; all generated code runs in sandboxes on the NBI HPC. Everything in a running
system is in English: prompts, tasks, tables, entries and notes. Code refuses entries, plans and skills in other scripts.

## The table

Everything the league knows of its results is one table (`seos/table.py`): one page per problem type, a row per problem, a
column per algorithm. Every algorithm runs once on the ten fixed score instances of every problem of its type. A match
fills the blank cells on the pages of the round's types, and what has run is never run again.

| Term | Meaning |
|---|---|
| regret | How far a run stays from the best known objective of its instance: `(f - best) / abs(best)`, cut to 0..1; a failed run has 1. The fixed yardstick, by which growth over the whole league is measured |
| metric | How the runs on one problem are scored, set by the Meta-Agent for that problem: `time` (1, 0.5 or 0.1: the share of the time limit at which the solution counts), `scale` (the regret that scores 1, from 0.001) and `over` (`mean` of all instances, or `worst`: the mean of the worst three) |
| score | `min(1, regret at time / scale)`: 0 is best, 1 is worst |
| cell | The score of an algorithm on a problem; blank until all its instances have run |
| score of an algorithm | The mean of its column |
| score of a problem | The lowest cell of the first algorithms written after it, under the metric of that round |

The Meta-Agent decides how to set a metric. A good one keeps the best algorithm of a problem well away from both 0 and 1. Once algorithms get close to the best
known, the Meta-Agent makes the scale smaller, or counts the worst instances or an earlier time, so there is always something left to
win. This stays fair by construction: a metric holds for the whole row, so it favours no algorithm; it is read from stored runs,
so nothing is run again; it is announced to both sides with its reason; the problem side earns nothing by a later
tightening; and the regret beside every score does not move. At most 30 % of a type's problems may be scored before the end
of the time limit: less time is one means of making a problem hard, never the only one.

`runs/<name>/table.xlsx` is the table for people, written after every round; the agents read it as CSV files.

## One round: five stages, at most 60 minutes

| Stage | What happens |
|---|---|
| plan | The **Meta-Agent** reads the table and chooses the two types of the round (one of them may be `new`, once every open type has had three rounds with a new algorithm), sets metrics, asks each side for up to three results, and judges new entries. A plan that breaks a rule is sent back once; what is still wrong is then left out |
| write | The **Problem** and the **Algorithm Generator** work in parallel, one entry per type each. They know the Meta-Agent only as "the league": code replaces any name of it in what reaches them. Each sees the table and the other side's strongest and newest entries with code (never `solver.py`). Each may test drafts (`trial`; a draft problem is also solved by its own `solver.py` for 4 minutes with 3 seeds, so that its side sees nearly the gap the long reference will show) and run scripts of its own in the sandbox (`bench`) |
| admit | Format and static scan locally; reproducibility, feasibility and a contract test on the cluster. One chance to repair. What `outbox/report.json` names and passes enters the library; the same file answers the league's requests |
| play | The match fills the blank cells of the round's types, the newest entries first. What does not fit in the time stays blank until the type is played again |
| reflect | Each side sees what its entries did and keeps its `kb/`: one card per type, modules, and skills with what it knows of methods |

Round 0 has only the match: the first problems and the simple methods of their types.
Each agent is one Claude Code conversation over many rounds: the whole task comes once, then only what is new. Once an
agent's context reaches its `agents.<role>.handover_tokens` (500k of a 1M window), it writes `kb/handover.md` in its next
plan or reflection, and its next round starts a new conversation from that and its other files. Claude Code's own
compaction is off. Each commit keeps a copy of the three conversations in the run's `sessions/`, so a restore brings them
back with `world/`.

Each agent may keep skills, `kb/skills/<name>/SKILL.md`: their descriptions are before it in every call, and it calls one up
with the Skill tool when it applies. Before each call code checks them (`seos/skills.py`) and loads them as a plugin built
afresh. Claude Code runs with hooks off, commands in skills off, and its built-in skills and plugins off, so an agent
sees its own skills and nothing else, and nothing in a skill runs on this machine.

## Problem types

A type says what an instance and a solution look like, which solutions are valid and what they cost. All types have the
same form, the two in `seeds/types/` as well as those the problem side defines. The first problem of a type brings it:

| File | Content |
|---|---|
| `card.yaml` with `type:` | title, structure in one line, minimise or maximise, time limit (5 to 20 s, the same for every problem of the type) |
| `statement.md` | all the algorithm side needs |
| `rules.py` | `check_instance(instance)`, `evaluate(instance, solution)` |
| `generator.py` | `generate(seed)` |
| `simple.py` | the obvious method; becomes the first algorithm of the type |
| `solver.py` | the problem side's own best solver, never shown to the other side; the only file that may import LKH (`elkai`) and PyVRP |

A later problem of the type brings `card.yaml`, `generator.py` and, if it likes, a `solver.py` of its own; without one the type's is used.

Before a type is accepted, the cluster checks that instances are reproducible, rules are quick, repeatable and refuse
nonsense, the solver solves its own instances, and it beats `simple.py` by at least 1 %. The Meta-Agent then judges
whether rules and statement agree and whether the type is really new; it can close a faulty type for good. An accepted
type never changes. `new_types: false` in the settings gives a closed league with the types of `seeds/types/` only.

**References.** When a problem is admitted, its instances are fixed: 10 for scores, 5 for trials. One job then runs its
`solver.py` on each with 4 seeds of 20 minutes, in the background (`seos/references.py`). The best known of an instance is
the best of these runs and of every legitimate algorithm since, so an algorithm that beats the reference raises the bar
for all. The column `solver_short` shows what the same solver reaches in the algorithms' own time.

CO-Bench and ALE-Bench are for the evaluation only; they lie outside git in `../shelf/`, and no agent may read them.

## Interruptions

Every stage ends with a commit of `world/`. Whatever interrupts a stage, the run returns to the last commit and repeats
that stage only. Entries, notes, verdicts and scores of the interrupted attempt are gone; its costs and transcripts stay.

| What happens | Reaction |
|---|---|
| Process killed, power cut, crash | Start the same command again. Agents die with the process; the lock frees itself |
| Cluster away, or a job does not start | Wait 1, then 10 minutes at a time, and repeat the stage. Checked before any agent is paid |
| Model service away, usage limit | Two more tries, 30 s apart. If the service does not even answer a one-word question, wait in the same way until it does. |
| One agent's call keeps failing although the service answers | It counts as cut short, and the round goes on |
| Going back to the last commit fails (git, a full disk) | Wait in the same way |
| A job dies without a result | Run again once, in the time that is left. Then entries in a check count as not accepted, and the cells of a match stay blank until the type is played again |
| An agent reaches its time or spending limit | What it saved counts |
| Three crashes in a row in one stage, or three rounds without any score | The run stops, because something is broken |
| An agent writes something malformed | That entry or action is refused and its author is told why |
| `STOP` file, or `--hours` or `--max-usd` reached | The run ends after the current stage |

Waiting and undone work do not count as running time.

## What a run leaves behind: `runs/<name>/`

| Path | Content | Undone with a stage? |
|---|---|---|
| `table.xlsx` | the table after the last round | written anew every round |
| `world/meta`, `world/problem_side`, `world/algorithm_side` | the agents' directories: inbox, outbox, `kb/`, and each side's library | yes |
| `world/system/` | `state.json`; one file per round in `results/` (every scored run) and `rounds/` (plan, verdicts, entries, failures, times, overview); the fixed instances, best known values and metrics of every problem; `setup/` (the settings, prompts and code of this run) | yes |
| `history.git` | every version of `world/`, one commit per stage and a tag per round, such as `round-00012` | - |
| `ledger.jsonl` | cost of every agent call (USD, tokens, model, context) and cluster job (core hours); a call stopped from outside is priced from its tokens at `agents.prices` | no |
| `archive/round_*.tar.gz` | per agent call: prompts, transcript, settings, result; per cluster job: code and outcome | no |
| `run.log`, `lock` | messages; held while the run is active | no |
| `evaluations/` | exported agents and offline evaluations (`evaluate.py`, below) | no |

Look into any version with

    git --git-dir runs/NAME/history.git show round-00012:system/state.json

Transcripts may contain personal details of the account: check them before any release.

## Use

Once, on this machine (macOS; `uv` and `claude` on PATH):

    uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r hpc/requirements.txt pyyaml
    claude auth login                                          # the agents use the command-line login
    ssh-add --apple-use-keychain ~/.ssh/id_ed25519_nbi         # the runs use ssh without prompts (BatchMode)

Then:

    .venv/bin/python run.py NAME --rounds 1                    # create or continue a run
    .venv/bin/python run.py NAME --rounds 0                    # until runs/NAME/STOP exists
    .venv/bin/python run.py NAME --rounds 0 --hours 168 --max-usd 1500    # or until it has run or cost that much
    .venv/bin/python run.py NEW --from NAME round-00024          # a new run from any version of another one

    .venv/bin/python run.py NAME --costs                       # USD and tokens per agent, minutes and USD per round; also while it runs

The log also shows the cost of every round. USD are API prices as Claude Code computes them; the bill is in the Anthropic
Console.

The run does not survive a restart of the computer by itself: postpone macOS updates before a long one. While it runs it
keeps the Mac awake (`caffeinate`), but a laptop still sleeps when its lid is closed on battery: keep it on power.

A run keeps the settings it was created with. It refuses to continue with changed code or prompts unless told so with
`--accept-new-code`, which is then visible in the history.

## Exported agents and offline evaluations: `evaluate.py`

The goal of a run is two agents, a problem poser and an algorithm designer. `seos/export.py` takes one side's agent out of
any version of a run into a folder of its own: its role from the run's frozen `setup/prompts/`, its library and `kb/` at that
version, the statements and rules of the types, and `agent.yaml` (run, version, commit, model, effort, prices). A call
of it is one `claude -p` outside the league: it works in a workspace with a copy of `kb/`, an inbox with the task's material and
an empty outbox, so every task starts from the same agent. It has no trial or bench tool.

    .venv/bin/python evaluate.py NAME export round-00050 problem       # into runs/NAME/evaluations/exports/round-00050-problem/
    .venv/bin/python evaluate.py ask FOLDER task.md WORK               # one call; the answer is in WORK/outbox/

An agent is a version, the memory it keeps and the model it runs on, named `VERSION[+MEMORY][@MODEL]`. Its memory has three
parts: the library, the skills in `kb/skills/`, and the notes (the rest of `kb/`). `--memory` exports it without some of
them, as a variant of `config/evaluation.yaml`; `--models` runs it on others than the run's own.

    .venv/bin/python evaluate.py NAME e1 --versions round-00000 round-00050 round-00100     # default: every tenth round
    .venv/bin/python evaluate.py NAME e2 --versions round-00000 round-00050 round-00100
    .venv/bin/python evaluate.py NAME e2 --name e7 --versions round-00100 --memory full no-library no-skills no-notes none
    .venv/bin/python evaluate.py NAME e2 --name e8 --versions round-00100 --memory full none --models claude-haiku-5-5
    .venv/bin/python evaluate.py NAME pose --versions round-00100 --name T --config config/evaluation_demo.yaml
    .venv/bin/python evaluate.py NAME lib --testset T --versions round-00000 round-00100

| | What happens | Results in `runs/NAME/evaluations/<name>/` |
|---|---|---|
| E1 | The problem agents answer the same posing tasks: open ones ("pose a hard problem") and targeted ones ("break this algorithm"). Each problem gets the contract test, then plays the type's first algorithm, its newest one at the `panel` version and the target | `problems.csv`, `results.csv` |
| E2 | The algorithm agents design an algorithm for each problem of a fixed set, in several attempts of one conversation; after each they see their results on fresh instances | `attempts.csv`, `results.csv`, `problem_set.csv` |
| pose, lib | The problem agent of one version poses a test set, which is frozen; every version's library plays it as it stands, without any agent | `T/`, `results.csv` |

Evaluations score with the raw regret, never with a metric of the league, so versions compare on one yardstick. The best
known of an instance is the best of one long run of the problem's `solver.py` (made once, kept in `evaluations/references/`)
and of every algorithm that played it. Results never go back into a run. What is done is on disk and not done again, so a
stopped evaluation is continued by the same command. The defaults are hundreds of real agent calls: try a small config with one or two
versions first.

## Guaranteed by code, not by prompts

- Agents write only in their own directory and read only it and the folders named for them. They cannot run code: `trial` and
  `bench` only pass names to `seos/trial.py`, which checks them and decides what runs, in the same sandbox as an entry.
- Instance seeds and reference solutions never reach an agent.
- Rules and solvers written by the problem side are as untrusted as any entry: each runs in a sandbox of its own, apart from
  the algorithm.
- The algorithm's sandbox gets the instance and a seed of its own that says nothing about the instance: no reference,
  network, home directory or other processes. LKH and PyVRP are there for a `solver.py` only. A run is one process on one
  core; a second process or a change of core is refused by the kernel.
- The time limit is measured outside, when a message arrives. Frequent reports neither extend a run nor end it.
- The Meta-Agent can choose types, metrics and requests and judge entries, within the limits of `seos/governance.py`. It cannot
  touch a stored run, the best known values, the sandbox or the spending limits.
- A side can change only its own library, never code or a verdict. An entry judged illegitimate leaves the table, and no longer
  counts as best known.
- Indexes of a type show at most 60 entries (the strongest and the newest); `all.md` beside them is complete.
- All runs use one CPU type (`constraint: epyc`), one core and the same instances and limits per problem.
- The HPC **login node never computes**: it only receives files and submits and queries jobs. Unpacking, Python and pip
  happen inside jobs. `Slurm.ssh` refuses any other command.

## Code

    run.py              command line, lock, waiting and retrying
    seos/loop.py        the five stages
    seos/table.py       the table, metrics and scores     seos/references.py   fixed instances, long references, best known
    seos/governance.py  limits of a plan                  seos/tasks.py        what each agent is asked
    seos/store.py       the run folder: versions, records seos/views.py        results and costs as text
    seos/library.py     entries and indexes               seos/catalogue.py    the problem types
    seos/outbox.py      what the agents hand in           seos/lint.py         local checks
    seos/kb.py          kb/ and its health report         seos/modules.py      kb/ modules an entry imports, frozen into it
    seos/skills.py      the agents' skills: checked, then loaded as a plugin
    seos/trial.py       what trials and benches may run   seos/lab_tool.py     the tools the agents see
    seos/agents.py      Claude Code calls                 seos/transport.py    Slurm jobs
    seos/children.py    agents and local jobs die with the run, however it ends
    seos/files.py       file helpers                      seos/ids.py          entry IDs
    seos/worker/        on the compute node: main.py, host.py (trusted), child.py (inside the sandbox)
    seos/export.py      one side's agent at a version     seos/evaluation.py, seos/testset.py    behind evaluate.py
    config/             default.yaml (a run), evaluation.yaml and evaluation_demo.yaml
    prompts/            the fixed roles of the three agents
    seeds/types/        the first two problem types
    hpc/                environment build and sandbox tests

## Tests

| Command | Covers |
|---|---|
| `python -m pytest tests` | rounds, table, metrics, records, forks; kills, crashes and outages at every stage; export and evaluations (scripted agents, trusted code) |
| `hpc/test_sandbox.sh` as a Slurm job | escape attempts and scoring inside `bwrap` |
| `python tests/check_agent_confinement.py` | one cheap real agent trying to leave its directory |
| `python tests/check_skills.py` | real calls: an agent sees only its own skills, a hostile skill runs nothing |
| `python tests/check_judgement.py` | the real Meta-Agent judging planted cheats and honest entries |
| `python tests/scripted.py runs/_smoke slurm 1` | a round with scripted agents on the real cluster |

## HPC environment

`~/seos/env.tar.gz` holds Python 3.12 and the packages in `hpc/requirements.txt`, built by `hpc/setup_env.sh`; each job
unpacks it to node-local disk. Compute nodes reach PyPI but not GitHub, so the Python build (the Linux x86-64 one, not
this Mac's) is fetched here and copied up as `~/seos/python.tar.xz` (`cat >`), with `hpc/requirements.txt` as
`~/seos/requirements.txt`. For `hpc/test_sandbox.sh`, the code, the seeds and the tests go up as `~/seos/tests.tar`:

    COPYFILE_DISABLE=1 tar --no-xattrs -cf - --exclude __pycache__ seos seeds tests | ssh nbi "cat > seos/tests.tar"

Job folders three days old are removed by later jobs of the same run; everything worth keeping is in the local run folder.
