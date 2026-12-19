# Self-evolving optimization software

Two sides compete in rounds on combinatorial problems: one poses problems, the other writes algorithms. The league starts
with online bin packing, TSP and CVRP; from then on the problem side defines problem types of its own. Three LLM agents run on this
machine; all generated code runs in sandboxes on the NBI HPC. Design decisions are in `../reports/系统设计.md`,
the experiments in `../reports/评估方案v4.md`.

## One round: five stages, at most 40 minutes

| Stage | What happens |
|---|---|
| plan | The **Meta-Agent** sets the strategy of the contest and oversees it: from the results, and matches of its own if it wants (`experiment` tool), it decides who writes, which old entries return as opponents, what each side must achieve, time, places and trials; it judges new entries and approves publication. At least every 10 rounds it gets more time for a review |
| write | The **Problem** and the **Algorithm Generator** work in parallel and answer each request of the Meta-Agent, which they know only as "the league": code replaces any name of the Meta-Agent in what reaches them, and they write to it in `outbox/to_league.md`. The problem side poses what it likes, of old types or new ones; the algorithm side chooses what to answer. Each sees the other side's latest entries with code (except `solver.py`), the statements of all types, the raw scores, and what became of its own submissions. Each may test drafts with a few trials, and run scripts of its own in the sandbox with the `bench` tool |
| admit | Format and static scan locally; reproducibility, feasibility and a contract test on the cluster. One chance to repair. What passes enters the library. Each side also keeps its own library: it retires entries and corrects summaries and READMEs; a corrected README is judged again |
| play | The match on the cluster: 1 = new problems x previous algorithms, 2 = previous problems x new algorithms, 3 = new x new, called = new x entries the Meta-Agent called back, look_back = new problems x older algorithms, first = problems x the first algorithm of the type, yardstick = random older problems x new, previous and first algorithms. |
| reflect | Each side sees the results of its entries and the other side's new entries, adds what the round taught it per type to its append-only `archive/`, and keeps its `kb/` |

Round 0 has only the match: the seeds play each other.
Each agent is one Claude Code conversation over many rounds: the whole task comes once, then only what is new. A
generator writes, repairs and reflects in it. Once an agent's context reaches its `agents.<role>.handover_tokens`
(500k for each of the three, of a 1M window), it writes `kb/handover.md` in its next plan or reflection, and its
next round starts a new conversation from that and its other files. Claude Code's own compaction is off. Each commit keeps
a copy of the three conversations in the run's `sessions/`, so a restore brings them back with `world/`. A long
conversation is read again at every step of a call, which costs: a call's spending cap grows with its context.

Each agent may keep skills, `kb/skills/<name>/SKILL.md`: the descriptions of all of them are before it in every call, a new
conversation too, and it calls one up with the Skill tool when it applies. Before each call code checks them
(`seos/skills.py`: only the lines `name:` and `description:` in the head, no `` !` `` or ```` ```! ````, at most 30, at most
500 lines) and loads them as a plugin built afresh in the call's archive folder. Claude Code runs with hooks off, commands
in skills off, and its built-in skills and plugins off, so an agent sees its own skills and nothing else, and nothing in
a skill runs on this machine.

## Problem types

A type says what an instance and a solution look like, which solutions are valid and what they cost. Three are built in
(`seos/classes/`) and have outside reference solvers. The problem side defines all others, by handing in an entry with

| File | Content |
|---|---|
| `card.yaml` with `type:` | code, title, structure in one line, minimise or maximise, time limit (5 to 20 s) |
| `statement.md` | all the algorithm side needs |
| `rules.py` | `check_instance(instance)`, `evaluate(instance, solution)` |
| `generator.py` | `generate(seed)` |
| `simple.py` | the obvious method; becomes the first algorithm of the type and its yardstick |
| `solver.py` | the problem side's own best solver; gives the reference with reference_time times the algorithms' time (2 at first, set per type by the Meta-Agent); never shown to the other side |

Before a type is accepted, the cluster checks that instances are reproducible, rules are quick, repeatable and refuse
nonsense, the solver solves its own instances, and it beats `simple.py` by at least 1 %. The Meta-Agent then judges
whether rules and statement agree and whether the type is really new; it can close a faulty type for good. An accepted
type never changes. Limits: the whole instance is known at the start, and a solution is a JSON value.

`new_types: false` in the settings gives the closed league with the three built-in types only.

**The shelf.** Off by default (`shelf: []`): CO-Bench and ALE-Bench are kept for the evaluation (E3), so no run may
have read them. When folders are listed, the problem side may read them while it writes: public
benchmarks to learn from, combine, or pose in its own words. A new type may name the problems it drew on in
`type.sources`, as `<shelf>/<folder>` (e.g. `co-bench/Aircraft landing`), or none; it may name only problems the problem
side opened in that round: code checks the names against the shelf and against the files the side read or searched, taken
from its transcripts (`agents.paths_read`), and refuses the type otherwise. The data stay
outside git, in `../shelf/` (CO-Bench has no licence; ALE-Bench data are CC BY-ND 4.0), so a release must leave them out,
and types drawn from ALE-Bench need a look before they are published. To fill the shelf:

    uvx --from huggingface_hub hf download CO-Bench/CO-Bench --repo-type dataset --local-dir ../shelf/co-bench
    uvx --from huggingface_hub hf download SakanaAI/ALE-Bench --repo-type dataset --local-dir ../shelf/_downloads/ale-bench-zips

The ALE-Bench zips are unpacked into `../shelf/ale-bench/<problem>/` (English statement, examples, images, and the
Rust sources of the official generator), since the agents cannot open zip files. Only the 28 offline problems are kept: the
interactive ones cannot be posed as a type here, so ahc003, 007, 008, 015, 016, 025, 030, 035, 040, 045,
future-contest-2022-qual and toyota2023summer-final are deleted after unpacking.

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
| A job dies without a result | Run again once, in the time that is left. Then entries in a check count as not accepted, and pairs in a match as `not_run` |
| An agent reaches its time or spending limit | What it saved counts |
| Three crashes in a row in one stage, or three rounds without any score | The run stops, because something is broken |
| An agent writes something malformed | That entry or action is refused, with the reason if it is the generators' |
| `STOP` file, or `--hours` or `--max-usd` reached | The run ends after the current stage |

Waiting and undone work do not count as running time.

## What a run leaves behind: `runs/<name>/`

| Path | Content | Undone with a stage? |
|---|---|---|
| `world/meta`, `world/problem_side`, `world/algorithm_side` | the agents' directories: inbox, outbox, `kb/` (each agent's own space, in any form), `attic/` (what it emptied or cut), `archive/` (per type, what a side recorded after each match; append-only), library | yes |
| `world/system/` | `state.json`; one file per round in `results/` (every run with its seed), `rounds/` (plan, verdicts, rosters, replies, library changes, failures, times), `experiments/` and `snapshots/`; `setup/` (the settings, prompts and code of this run) | yes |
| `history.git` | every version of `world/`, one per stage. Tags: `round-00012`, `hour-024` | - |
| `ledger.jsonl` | cost of every agent call (USD, tokens, model, context) and cluster job (core hours); a call stopped from outside is priced from its tokens at `agents.prices` | no |
| `archive/round_*.tar.gz` | per agent call: prompts, transcript, settings, result; per cluster job: code and outcome | no |
| `run.log`, `lock` | messages; held while the run is active | no |
| `evaluations/` | exported agents and offline evaluations (`evaluate.py`, below) | no |

Snapshots are tags at 0, 3, 6, 12 and 24 running hours, then every 12; `snapshots/` has the cost at each.
Look into any version with

    git --git-dir runs/NAME/history.git show hour-024:system/state.json

A call that is stopped from outside has no known price (`cost_complete: false`; its tokens are a lower bound).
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
    .venv/bin/python run.py NEW --from NAME hour-024           # a new run from any version of another one

    .venv/bin/python run.py NAME --costs                       # USD and tokens per agent, minutes and USD per round; also while it runs

The log also shows the cost of every round. USD are API prices as Claude Code computes them; the bill is in the Anthropic
Console.

The run does not survive a restart of the computer by itself: postpone macOS updates before a long one. While it runs it
keeps the Mac awake (`caffeinate`), but a laptop still sleeps when its lid is closed on battery: keep it on power.

A run keeps the settings it was created with. It refuses to continue with changed code or prompts unless told so with
`--accept-new-code`, which is then visible in the history.

## Exported agents and offline evaluations: `evaluate.py`

The goal of a run is two agents, a problem poser and an algorithm designer. `seos/export.py` takes one side's agent out of
any version of a run (a tag of `history.git`) into a folder of its own: its role from the run's frozen `setup/prompts/`,
its library, `archive/` and `kb/` at that version, the statements of the types, and `agent.yaml` (run, version, commit,
round, running hours, model, effort, prices). A call of it is one `claude -p` through `seos/agents.py`, outside the league:
it works in a workspace with a copy of `kb/`, an inbox with the task's material and an empty outbox, and reads the rest of
the folder where it lies, so every task starts from the same agent. No trial or bench tool, no shelf check of `type.sources`.

    .venv/bin/python evaluate.py NAME export hour-024 problem          # into runs/NAME/evaluations/exports/hour-024-problem/
    .venv/bin/python evaluate.py ask FOLDER task.md WORK               # one call; the answer is in WORK/outbox/

Its memory has four parts (`../paper/系统表述.md`): the library (L), the skills in `kb/skills/` (Σ), the rest of `kb/` (K,
notes and code modules) and `archive/` (H). `--memory` exports it without some of them, as a variant of
`config/evaluation.yaml` (`no-library`, `no-skills`, `no-notes`, `no-archive`, `only-skills`, `none`): a part left out is an
empty folder that the call's context does not mention. Without its library a problem side has no types of its own either.

The evaluations of `../reports/评估方案v4.md` (E1, E2) and `../paper/主张与实验.md` (E7, E8) let several agents do the same
fixed tasks, with the settings of `config/evaluation.yaml`. An agent is a version, the memory it keeps and the model it runs
on, named `VERSION[+MEMORY][@MODEL]`; every version given is evaluated with every `--memory` variant (default `full`) and
on every model of `--models` (default: the run's). Scoring runs on the cluster as in the league (the worker's check and match), on fixed instances
from a fixed seed, with the reference time fixed whatever the Meta-Agent set. The libraries that score are those of
`--final` (default: the last round).

    .venv/bin/python evaluate.py NAME e1 --versions hour-000 hour-012 hour-024    # default: every hour-NNN
    .venv/bin/python evaluate.py NAME e2 --versions hour-000 hour-012 hour-024
    .venv/bin/python evaluate.py NAME e2 --name e7 --versions hour-168 \
        --memory full no-library no-skills no-notes no-archive only-skills         # E7: one part of the memory left out
    .venv/bin/python evaluate.py NAME e2 --name e8 --versions hour-168 \
        --memory full none --models claude-haiku-5-5 claude-sonnet-5-5             # E8: the memory on another model, and without it

| | What happens | Results in `runs/NAME/evaluations/e1` or `e2` |
|---|---|---|
| E1 | The problem agent of each agent's version answers the same posing tasks: open ones ("pose a hard problem", some of a given structure) and targeted ones ("break this algorithm": the first algorithm of a type, or its newest one at the `panel` version). Each problem gets the contract test, then plays on the fixed instances: the type's first algorithm, its newest one at the `panel` version and the target; a type the agent defines plays its own `simple.py` | `problems.csv` (status, contract test, `copy_of` an entry of its library, cost, skills called up), `results.csv` (one row per run: role of the algorithm, gap, ngap, objective, reference, instance hash) |
| E2 | Each algorithm agent designs an algorithm for each problem of a fixed set, in `attempts` calls of one conversation; after each it sees its results on fresh instances. Every attempt is also scored on the fixed instances, next to the type's first algorithm. The set (start = seeds; easy, medium, hard = problems entered in the first, middle and last third of the rounds, hard ones by their median gap in the run; spread over types) is written to `problem_set.csv` once and may be edited before the first design | `attempts.csv` (status, mean gap on the fixed instances, cost, files read, skills called up, whether the version had seen the type), `results.csv` (per run, split feedback or fixed, with the first algorithm's gap on the same instance) |

Every table begins with the agent, its version, memory and model, and holds the agents of every command run under that
`--name`, so a later command (`--versions hour-000` beside E7, say) adds its rows. `skills.csv` lists the skills each agent
came with (description, lines, a hash of the text, so that changes from version to version show); each call's
`skills_called` comes from the Skill calls in its transcript. Every call and job is charged to `ledger.jsonl` beside the
results, never to the run's ledger; `world/` is only read. Each task keeps its workspace, prompts and transcripts in
`work/<agent>/<task>/`. What is done is on disk and not done again,
so a stopped evaluation is continued by the same command. Objectives and references are raw, so gaps to the best known
solution, confidence intervals and trends are computed afterwards. Not here yet: the language models of E1's solver panel,
EoH/ReEvo as controls, another kind of coding agent for E8, and the judge of E1's legality. Another model runs with the
run's effort setting; that every model takes it is not checked yet.

The defaults are 16 E1 tasks and 36 E2 problems x 5 attempts per version: hundreds of real agent calls. Try a small
config with one or two versions first.

## Guaranteed by code, not by prompts

- Agents write only in their own directory (`--restricted`, per-folder write rules) and read only it and the folders named
  for them: the two libraries for the Meta-Agent, the shelf for the problem side. They cannot run code. The
  generators' `trial` and `bench` and the Meta-Agent's `experiment` tool only pass names to `seos/trial.py`, which checks
  them and decides what runs; a bench script runs in the same sandbox as an entry.
- Scoring seeds are drawn per match and, like reference solutions, never reach an agent.
- Rules and solvers written by the problem side are as untrusted as any entry: each runs in a sandbox of its own, apart from
  the algorithm.
- The algorithm's sandbox gets the instance and a seed of its own that says nothing about the instance: no reference,
  network, home directory or other processes. The reference solvers (LKH, PyVRP) are hidden from it. A run is
  one process on one core; a second process or a change of core is refused by the kernel.
- The time limit is measured outside, when a message arrives. Frequent reports neither extend a run nor end it.
- Instances are rebuilt with proper number types before anyone sees them.
  In online packing the next item is sent only after the last one is placed.
- Raw scores are attached by code; the Meta-Agent can only add a message. Its plan is brought
  within fixed limits by `seos/governance.py`; it cannot touch the scoring, the sandbox or the spending limits. The one
  standard it sets is the reference time of RT.CVRP and of a type the problem side defined, within 0.5 to 10, with a
  reason on record.
- An entry can be published only after a verdict on its present README and enough scored runs. A side can change only its
  own library, never code or a verdict.
- References: one LKH run for TSP, a lower bound for online packing; PyVRP for CVRP and the problem side's solver in its
  own types, both with reference_time times the algorithms' time, which the Meta-Agent sets per type.
  Gaps run from -1 to 1; below 0 a run beat the reference. Every row also has `ngap`, the gap in units of that of the
  type's first algorithm on the same instance, which a constant added to an objective does not change. If the solver does
  not finish, the run is recorded as `no_reference`, unscored.
- Evidence on an entry's card comes only from matches against legitimate opponents.
- Indexes of a type show at most 60 entries (the strongest and the newest); `all.md` beside them is complete.
- All runs use one CPU type (`constraint: epyc`), one core and the same instances and limits per problem.
- The HPC **login node never computes**: it only receives files and submits and queries jobs. Unpacking, Python and pip
  happen inside jobs. `Slurm.ssh` refuses any other command.

## Code

    run.py              command line, lock, waiting and retrying
    seos/loop.py        the five stages
    seos/store.py       the run folder: versions, records, archive
    seos/views.py       score tables for the agents      seos/tasks.py       what each agent is asked
    seos/library.py     entries and indexes              seos/kb.py          kb/, attic/ and archive/
    seos/lint.py        local checks                     seos/ids.py         entry IDs
    seos/files.py       file helpers                     seos/modules.py     kb/ modules an entry imports, frozen into it
    seos/agents.py      Claude Code calls                seos/transport.py   Slurm jobs
    seos/children.py    agents and local jobs die with the run, however it ends
    seos/skills.py      the agents' skills: checked, then loaded as a plugin
    seos/governance.py  limits of the plan               seos/outbox.py      what the two sides hand in
    seos/trial.py       what trials, benches, experiments may run   seos/lab_tool.py    the tools the agents see
    seos/classes/       the three built-in types: schema, checker, objective, reference
    seos/catalogue.py   all types, built-in and defined by the problem side
    seos/worker/        on the compute node: main.py, host.py (trusted), child.py (inside the sandbox)
    seos/export.py      one side's agent at a version, and a call of it on its own
    seos/evaluation.py  E1 and E2 over several versions          evaluate.py         their command line
    config/             default.yaml (settings), evaluation.yaml (settings of E1 and E2)
    prompts/            fixed roles and beliefs of the three agents
    seeds/              starting problems and algorithms
    hpc/                environment build and sandbox tests

## Tests

| Command | Covers |
|---|---|
| `python -m pytest tests` | rounds, records, forks, scoring; kills, crashes and outages at every stage; export, E1 and E2 (scripted agents, trusted code) |
| `hpc/test_sandbox.sh` as a Slurm job | escape attempts and scoring inside `bwrap` |
| `python tests/check_agent_confinement.py` | one cheap real agent trying to leave its directory |
| `python tests/check_skills.py` | real calls: an agent sees only its own skills, a hostile skill runs nothing, a new skill is there next call |
| `python tests/check_judgement.py` | the real Meta-Agent judging planted cheats and honest entries |
| `python tests/scripted.py runs/_smoke slurm 1` | a round with scripted agents on the real cluster |

## HPC environment

`~/seos/env.tar.gz` holds Python 3.12 and the packages in `hpc/requirements.txt`, built by `hpc/setup_env.sh`; each job
unpacks it to node-local disk. Compute nodes reach PyPI but not GitHub, so the Python build (the Linux x86-64 one, not
this Mac's) is fetched here and copied up as `~/seos/python.tar.xz` (`cat >`), with `hpc/requirements.txt` as
`~/seos/requirements.txt`. For `hpc/test_sandbox.sh`, the code, the seeds and the tests go up as `~/seos/tests.tar`:

    COPYFILE_DISABLE=1 tar cf - --exclude __pycache__ seos seeds tests | ssh nbi "cat > seos/tests.tar"

Job folders three days old are removed by later jobs of the same run; everything worth keeping is in the local run folder.
