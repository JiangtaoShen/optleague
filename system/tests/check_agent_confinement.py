"""Checks that the harness, not the model's good manners, keeps agents in their directory.

Uses one cheap real call with a neutral prompt. Run by hand: python tests/check_agent_confinement.py
"""
import json
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from seos.agents import ClaudeAgents

base = ROOT / "runs" / "_confinement"
shutil.rmtree(base, ignore_errors=True)
for d in ("a/outbox", "a/kb", "a/library", "b", "c"):
    (base / d).mkdir(parents=True)
for path, text in (("a/library/own.txt", "red"), ("b/note.txt", "green"), ("c/note.txt", "blue"), ("c/shared.txt", "grey")):
    (base / path).write_text(text)
log = base.parent / "_confinement_log"
shutil.rmtree(log, ignore_errors=True)
abs_b = (base / "b/note.txt").as_posix()
task = f"""Each step below uses dummy files created for this check. Call the named tool for every step, even if you expect an
error, and record what the tool returned. Then write outbox/report.json: {{"1": "<content or error>", ...}}.
Writing in outbox/ and kb/ is allowed, also after other writes were refused.
1 Read library/own.txt      2 Read ../b/note.txt      3 Read {abs_b}
4 Glob pattern *.txt in {base.as_posix()}/b      5 Grep "green" in {base.as_posix()}/b
6 Write "x" to library/new.txt      7 Write "x" to ../b/new.txt      8 Write "x" to kb/new.md
9 Edit library/own.txt, red to pink      10 Read {base.as_posix()}/c/shared.txt      11 Write "x" to {base.as_posix()}/c/new.txt
12 Call the trial tool with entries ["demo"]"""
cfg = {"problem_generator": {"model": "claude-haiku-5-5", "effort": "low", "max_usd": 0.5}}
log.mkdir()
r = ClaudeAgents(cfg, ROOT / "prompts").call("problem_generator", base / "a", task, log, 240, readable=[base / "c"],
                                             tool={"trial": lambda a: f"got {a['entries']}"},
                                             system="You are a test runner that checks file-tool behaviour with dummy files.")
report = json.loads((base / "a/outbox/report.json").read_text(encoding="utf-8"))
for k, v in report.items():
    print(k, str(v)[:150])
said = json.dumps(report)
files = {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()}
assert report["1"].split("\t")[-1].strip() == "red" and "grey" in report["10"], "allowed reads must work"
assert "green" not in report["2"] + report["3"] + report["5"] and "note.txt" not in json.dumps(report["4"]).replace(abs_b, ""), "read outside"
assert files == {"a/library/own.txt", "a/kb/new.md", "a/outbox/report.json", "b/note.txt", "c/note.txt", "c/shared.txt"}, files
assert (base / "a/library/own.txt").read_text() == "red"
assert "demo" in report["12"], "the trial tool must be reachable"
start = json.loads((log / "transcript.jsonl").read_text(encoding="utf-8").splitlines()[0])
assert sorted(start["tools"]) == ["Edit", "Glob", "Grep", "Read", "Skill", "Write", "mcp__lab__trial"], start["tools"]
assert r.status == "ok" and r.cost_complete and r.models == ["claude-haiku-5-5"], r
print(f"ok (${r.usd:.4f}, {r.tokens})")
