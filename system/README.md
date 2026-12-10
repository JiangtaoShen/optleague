# Self-evolving optimization software

Two sides compete in rounds: one writes problems, the other writes algorithms. Five LLM agents run on this
machine; all generated code runs in sandboxes on the NBI HPC. Design decisions are in `../reports/系统设计.md`,
the experiments in `../reports/评估方案v2.md`.

## One round: four stages, at most 30 minutes

| Stage | What happens |
|---|---|
| plan | The **Meta-Agent** reads the scores, judges new entries, approves publication, divides the round's time and places, and writes one message per side |
| write | The **Problem** and the **Algorithm Generator** work in parallel. Each sees the other side's previous entries with code, the raw scores, and what became of its own submissions. Each may test drafts with a few trials |
| admit | Format, static scan and held-out block locally; reproducibility, feasibility and a contract test on the cluster. One chance to repair. What passes enters the library |
| play | The match on the cluster: 1 = new problems x previous algorithms, 2 = previous problems x new algorithms, 3 = new x new, look_back = new entries x older ones. When due, the two **Curators** tidy the libraries meanwhile |

Round 0 has only the last stage: the seeds play each other.

## Interruptions

Every stage ends with a commit of `world/`. Whatever interrupts a stage, the run returns to the last commit and repeats
that stage only. Entries, notes, verdicts and scores of the interrupted attempt are gone; its costs and transcripts stay.

| What happens | Reaction |
|---|---|
| Process killed, power cut, crash | Start the same command again. Agents die with the process; the lock frees itself |
| Cluster away, or a job does not start | Wait 1, then 10 minutes at a time, and repeat the stage. Checked before any agent is paid |
| Model service away, usage limit | One more try after 30 s, then wait in the same way. Curators are not waited for: they are due again next round |
| A job dies without a result | Run again once. Then entries in a check count as not accepted, and pairs in a match as `not_run` |
| An agent reaches its time or spending limit | What it saved counts |
| Three crashes in a row in one stage, or three rounds without any score | The run stops, because something is broken |
| `STOP` file | The run ends after the current stage |

Waiting and undone work do not count as running time.

## What a run leaves behind: `runs/<name>/`

| Path | Content | Undone with a stage? |
|---|---|---|
| `world/meta`, `world/*_side`, `world/*_curator` | the agents' directories: inbox, outbox, knowledge base, library | yes |
| `world/system/` | `state.json`; one file per round in `results/` (every run with its seed), `rounds/` (plan, verdicts, rosters, failures, times) and `snapshots/`; `setup/` (the settings, prompts and code of this run) | yes |
| `history.git` | every version of `world/`, one per stage. Tags: `round-00012`, `hour-024` | - |
| `ledger.jsonl` | cost of every agent call (USD, tokens, model) and cluster job (core hours) | no |
| `archive/round_*.tar.gz` | per agent call: prompts, transcript, settings, result; per cluster job: code and outcome | no |
| `run.log`, `lock` | messages; held while the run is active | no |

Snapshots are tags at 0, 3, 6, 12 and 24 running hours, then every 12; `snapshots/` has the cost at each.
Look into any version with

    git --git-dir runs/NAME/history.git show hour-024:system/state.json

A call that is stopped from outside has no known price (`cost_complete: false`; its tokens are a lower bound).
Transcripts may contain personal details of the account: check them before any release.

## Use

    claude auth login                                          # once: the agents use the command-line login
    .venv/Scripts/python run.py NAME --rounds 1                # create or continue a run
    .venv/Scripts/python run.py NAME --rounds 0                # until runs/NAME/STOP exists
    .venv/Scripts/python run.py NEW --from NAME hour-024       # a new run from any version of another one

A run keeps the settings it was created with. It refuses to continue with changed code or prompts unless told so with
`--accept-new-code`, which is then visible in the history.

## Guaranteed by code, not by prompts

- Agents can only read and write their own directory (`--restricted`, per-folder write rules). They cannot run code. The
  generators' `trial` tool only passes names of drafts to `seos/trial.py`, which checks them and decides what runs.
- Scoring seeds are drawn per match and, like reference solutions, never reach an agent.
- The algorithm's sandbox gets the instance only: no seed, reference, network, home directory or other processes.
  In online packing the next item is sent only after the last one is placed; BBOB evaluations are counted outside.
- Raw scores are attached by code; the Meta-Agent can only add a message. An entry can be published only after a verdict,
  the curator's approval and enough scored runs.
- References: LKH for TSP, PyVRP for CVRP, or the best solution of the match if that is better; a lower bound for
  packing; the known optimum for BBOB.
- All runs use one CPU type (`constraint: epyc`), one core and the same instances and limits per problem.
- The HPC **login node never computes**: it only receives files and submits and queries jobs. Unpacking, Python and pip
  happen inside jobs. `Slurm.ssh` refuses any other command.

## Code

    run.py              command line, lock, waiting and retrying
    seos/loop.py        the four stages
    seos/store.py       the run folder: versions, records, archive
    seos/views.py       score tables for the agents      seos/tasks.py       what each agent is asked
    seos/library.py     entries and indexes              seos/kb.py          knowledge-base indexes
    seos/lint.py        local checks                     seos/ids.py         entry IDs
    seos/agents.py      Claude Code calls                seos/transport.py   Slurm jobs
    seos/trial.py       what a trial may run             seos/trial_tool.py  the tool the generators see
    seos/classes/       the four problem classes: schema, checker, objective, reference
    seos/worker/        on the compute node: main.py, host.py (trusted), child.py (inside the sandbox)
    config/             default.yaml (settings), sealed.yaml (held-out classes; agents never see it)
    prompts/            fixed roles and beliefs of the five agents
    seeds/              starting problems and algorithms
    hpc/                environment build and sandbox tests
    tools/              render_prompts.py writes ../reports/五个agent提示词.md from a finished round

## Tests

| Command | Covers |
|---|---|
| `python -m pytest tests` | rounds, records, forks, scoring; kills, crashes and outages at every stage (scripted agents, trusted code) |
| `hpc/test_sandbox.sh` as a Slurm job | escape attempts and scoring inside `bwrap` |
| `python tests/check_agent_confinement.py` | one cheap real agent trying to leave its directory |
| `python tests/scripted.py runs/_smoke slurm 1` | a round with scripted agents on the real cluster |

## HPC environment

`~/seos/env.tar.gz` holds Python 3.12 and the packages in `hpc/requirements.txt`, built by `hpc/setup_env.sh`; each job
unpacks it to node-local disk. Compute nodes reach PyPI but not GitHub, so the Python build is fetched here with
`uv python install` and copied up as `~/seos/python.tar.xz` (`cat >`). Job folders older than two days are removed by
later jobs of the same run; everything worth keeping is in the local run folder.
