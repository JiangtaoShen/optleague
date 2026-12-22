# OptLeague

Self-evolving optimization software: one side keeps inventing hard combinatorial problems, the other keeps improving
algorithms for them, and a Meta-Agent governs the contest (three LLM agents in all). It runs for days without people.

| Folder | Content |
|---|---|
| [system/](system/README.md) | the software: how it works, how to run it, what a run leaves behind |
| [reports/](reports/) | the design of the framework (`framework_v5.md`) and the evaluation plan (`evaluation_plan_v4.md`); superseded versions are in the git history |
| [research_notes/](research_notes/) | reading notes on related work |
| [paper/](paper/README.md) | the paper: the formal statement of the system, claims and experiments, later the draft |

Runs are not stored here. Each run keeps its own history and a frozen copy of the code it was started with.

## How this repository is maintained

- The framework changes only between runs, never while one is active, and never by the agents of the system.
- Everything in this repository is in English: code, prompts, documents, file names and commit messages.
- Every change passes `python -m pytest tests` in `system/` before it is committed.
- The version used for a main run gets a tag.
