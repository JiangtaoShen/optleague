"""Agents run locally as headless Claude Code processes confined to one directory each."""
import concurrent.futures as cf
import contextlib
import dataclasses
import json
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from . import children
from .files import write

log = logging.getLogger("seos")
TOKENS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
KEEP = {"CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR"}


def agent_env():
    """A run started from inside another Claude Code session must not inherit that session's settings."""
    env = {k: v for k, v in os.environ.items() if k in KEEP or not k.startswith(("CLAUDE", "ANTHROPIC_"))}
    return env | {"MCP_TOOL_TIMEOUT": "900000", "DISABLE_AUTOUPDATER": "1"}     # the version must not change during a run


class AgentsUnavailable(Exception):
    """The model service does not answer, e.g. a usage limit or no network."""


@dataclasses.dataclass
class AgentResult:
    status: str                     # ok | cut (time or spending limit; what it saved counts) | unavailable
    seconds: float
    usd: float = 0.0
    tokens: dict = dataclasses.field(default_factory=dict)
    models: list = dataclasses.field(default_factory=list)
    cost_complete: bool = True      # False: stopped from outside, so usd is missing and tokens are a lower bound
    error: str = ""
    read: list = dataclasses.field(default_factory=list)     # paths it opened with Read or searched with Grep


@contextlib.contextmanager
def lab_tool(tools):
    """Answers the requests of lab_tool.py with tools[name](arguments); yields the MCP configuration."""
    spool = pathlib.Path(tempfile.mkdtemp(prefix="seos_lab_"))
    stop = threading.Event()

    def answer(request):
        name = "tool"
        try:
            asked = json.loads(request.read_text(encoding="utf-8"))
            name = asked["tool"]
            text = tools[name](asked["arguments"])
        except Exception:
            log.exception("%s failed", name)
            text = f"The {name} could not be run. Continue without it."
        write(request.with_suffix(".answer"), text)

    def watch():
        seen = set()
        with cf.ThreadPoolExecutor(2) as ex:
            while not stop.wait(0.3):
                for p in sorted(set(spool.glob("*.request")) - seen):
                    seen.add(p)
                    ex.submit(answer, p)

    thread = threading.Thread(target=watch)
    thread.start()
    try:
        yield {"mcpServers": {"lab": {"command": sys.executable, "args": [
            "-I", str(pathlib.Path(__file__).with_name("lab_tool.py")), str(spool), ",".join(tools)]}}}
    finally:
        stop.set()
        thread.join()
        shutil.rmtree(spool, ignore_errors=True)


def read_transcript(path):
    """The final result message, or what can be recovered from a call that was cut short."""
    final, usage, models = None, {}, []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("type") == "result":
            final = d
        elif d.get("type") == "assistant" and isinstance(d.get("message"), dict):
            m = d["message"]
            usage[m.get("id")] = m.get("usage") or {}             # repeated for every block of one message
            models.append(m.get("model"))
    if final:
        u, models = final.get("usage") or {}, list(final.get("modelUsage") or {}) or models
        return final, {k: u.get(k, 0) for k in TOKENS}, sorted(set(filter(None, models)))
    return None, {k: sum(u.get(k) or 0 for u in usage.values()) for k in TOKENS}, sorted(set(filter(None, models)))


def paths_read(path):
    """The files and folders a call opened with Read or searched with Grep, as written in its transcript."""
    found = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") != "assistant" or not isinstance(d.get("message"), dict):
            continue
        for c in d["message"].get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use" and isinstance(c.get("input"), dict):
                x = c["input"].get({"Read": "file_path", "Grep": "path"}.get(c.get("name"), ""))
                if isinstance(x, str) and x:
                    found.append(x)
    return found


class ClaudeAgents:
    def __init__(self, cfg, prompts):
        self.cfg, self.prompts, self.exe = cfg, pathlib.Path(prompts), shutil.which("claude")
        if not self.exe:
            raise RuntimeError("claude is not on PATH")
        self.version = subprocess.run([self.exe, "--version"], capture_output=True, text=True, env=agent_env(),
                                      stdin=subprocess.DEVNULL).stdout.strip()

    def call(self, role, cwd, task, log_dir, seconds, writable=("outbox", "kb"), readable=(), tool=None, system=None):
        """`tool`: {name from lab_tool.py: the function that answers it}."""
        c, d = self.cfg[role], pathlib.Path(log_dir)
        system = system or (self.prompts / f"{role}.md").read_text(encoding="utf-8")
        cmd = [self.exe, "-p", "--restricted", "--strict-mcp-config", "--disable-slash-commands",
               "--no-session-persistence", "--output-format", "stream-json", "--verbose", "--model", c["model"],
               "--effort", c["effort"], "--max-budget-usd", str(c["max_usd"]), "--permission-mode", "dontAsk",
               "--tools", "Read,Glob,Grep,Write,Edit", "--system-prompt", system,
               "--allowedTools", "Read", "Glob", "Grep", *(f"Edit(./{w}/**)" for w in writable)]
        cmd += [f"mcp__lab__{name}" for name in tool or ()]
        for r in readable:
            cmd += ["--add-dir", str(r)]
        write(d / "system.md", system)
        write(d / "task.md", task)
        write(d / "call.json", json.dumps({"model": c["model"], "effort": c["effort"], "max_usd": c["max_usd"],
                                           "limit_s": round(seconds), "claude_code": self.version}))
        start, late = time.time(), False
        with lab_tool(tool) if tool else contextlib.nullcontext() as mcp, \
                open(d / "transcript.jsonl", "wb") as out, open(d / "stderr.txt", "wb") as err:
            if mcp:
                cmd += ["--mcp-config", json.dumps(mcp)]
            try:
                subprocess.run(cmd, input=task.encode(), stdout=out, stderr=err, cwd=cwd, timeout=seconds, env=agent_env(),
                               **children.group())
            except subprocess.TimeoutExpired:
                late = True
        used = round(time.time() - start, 1)
        final, tokens, models = read_transcript(d / "transcript.jsonl")
        read = paths_read(d / "transcript.jsonl")
        if late and models:
            return AgentResult("cut", used, tokens=tokens, models=models, cost_complete=False, error="time limit", read=read)
        if final is None:
            tail = (d / "stderr.txt").read_text(encoding="utf-8", errors="replace")[-500:]
            return AgentResult("unavailable", used, tokens=tokens, models=models, cost_complete=False,
                               error=tail or ("no answer in time" if late else "ended without a result"))
        usd = final.get("total_cost_usd") or 0.0
        if final.get("is_error"):
            capped = str(final.get("subtype")).startswith("error_max")
            return AgentResult("cut" if capped else "unavailable", used, usd, tokens, models,
                               error=f"{final.get('subtype')}: {final.get('result')}"[:500], read=read)
        return AgentResult("ok", used, usd, tokens, models, read=read)
