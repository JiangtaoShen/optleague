"""Agents run locally as headless Claude Code processes confined to one directory each.

Each agent goes on in one conversation over many rounds, so it remembers what it did, until its context reaches a limit
and it hands over in files to a new one. Claude Code must not compact a conversation on its own meanwhile. A call that
Claude Code could not finish is priced from the tokens it saw."""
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
from .clock import Clock
from .skills import PLUGIN, build as build_skills
from .files import write

log = logging.getLogger("seos")
TOKENS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
KEEP = {"CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR"}
REREADS = 60                    # steps of a call that each read the conversation again, for its budget


def agent_env():
    """A run started from inside another Claude Code session must not inherit that session's settings."""
    env = {k: v for k, v in os.environ.items() if k in KEEP or not k.startswith(("CLAUDE", "ANTHROPIC_"))}
    return env | {"MCP_TOOL_TIMEOUT": "172800000",     # two days: a trial may wait long in the queue
                  "CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT": "0",
                  "DISABLE_AUTOUPDATER": "1",          # the version must not change during a run
                  "DISABLE_AUTO_COMPACT": "1",         # a conversation ends by handing over in files, never by a summary
                  "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1"}          # an agent's skills are its own (seos/skills.py)


def builtin_plugins(exe):
    """The plugins built into Claude Code, which an agent's call turns off: they would bring skills of their own."""
    try:
        out = subprocess.run([exe, "plugin", "list", "--json"], capture_output=True, text=True, env=agent_env(),
                             stdin=subprocess.DEVNULL, timeout=60).stdout
        return sorted(p["id"] for p in json.loads(out) if str(p.get("id", "")).endswith("@builtin"))
    except (subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return []


def at_start(transcript):
    """The plugins and skills Claude Code loaded for a call, from the first line of its transcript."""
    try:
        with open(transcript, encoding="utf-8") as f:
            for line in f:
                m = json.loads(line)
                if m.get("type") == "system" and m.get("subtype") == "init":
                    return {"plugins": [p.get("name") for p in m.get("plugins") or []], "skills": m.get("skills") or []}
    except (OSError, ValueError):
        pass
    return {"plugins": [], "skills": []}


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
    estimated: bool = False         # usd computed from the tokens seen, because Claude Code reported none
    context: int = 0                # tokens in the agent's context at its last step
    window: int = 0                 # the model's context window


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


def _projects():
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude") / "projects"


def _session_files(session):
    return [p for p in _projects().glob(f"*/{session}*") if p.name in (session, f"{session}.jsonl")]


def has_session(session):
    """Whether Claude Code kept a conversation with this id, that is, whether a call can resume it."""
    return any(p.suffix == ".jsonl" for p in _session_files(session))


def forget(session):
    """Removes a finished conversation; every call's transcript stays in the round's archive."""
    for p in _session_files(session):
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def keep(sessions, folder, label):
    """A copy of these conversations as they are now, in folder/ under label, which replaces what was there."""
    folder, root = pathlib.Path(folder), _projects()
    new = folder.with_name(folder.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    (new / "label.txt").write_text(label)
    for session in sessions:
        for p in _session_files(session):
            to = new / p.relative_to(root)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(p, to) if p.is_dir() else shutil.copy2(p, to)
    shutil.rmtree(folder, ignore_errors=True)
    new.rename(folder)


def label_of(folder):
    """The label of what keep() last put in folder/, or None."""
    p = pathlib.Path(folder) / "label.txt"
    return p.read_text() if p.exists() else None


def put_back(sessions, folder):
    """These conversations as keep() found them: one that did not exist then is removed."""
    folder, root = pathlib.Path(folder), _projects()
    for session in sessions:
        forget(session)
        for p in folder.glob(f"*/{session}*"):
            if p.name in (session, f"{session}.jsonl"):
                to = root / p.relative_to(folder)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(p, to) if p.is_dir() else shutil.copy2(p, to)


def price(usages, prices):
    """USD of model messages [(model, usage)] at the list prices per million tokens; None if a model has no price.
    Claude Code writes its cache for an hour; creation the usage does not split is priced so."""
    usd = 0.0
    for model, u in usages:
        p = next((prices[k] for k in sorted(prices, key=len, reverse=True) if (model or "").startswith(k)), None)
        if p is None:
            return None
        split = u.get("cache_creation") or {}
        short = split.get("ephemeral_5m_input_tokens") or 0
        usd += ((u.get("input_tokens") or 0) * p["input"] + short * p["cache_write_5m"]
                + ((u.get("cache_creation_input_tokens") or 0) - short) * p["cache_write_1h"]
                + (u.get("cache_read_input_tokens") or 0) * p["cache_read"] + (u.get("output_tokens") or 0) * p["output"]) / 1e6
    return usd


def read_transcript(path):
    """The final result message, or what can be recovered from a call that was cut short; the usage of each model
    message, with its model."""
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
            usage[m.get("id")] = (m.get("model"), m.get("usage") or {})     # repeated for every block of one message
            models.append(m.get("model"))
    messages = list(usage.values())
    if final:
        u, models = final.get("usage") or {}, list(final.get("modelUsage") or {}) or models
        return final, {k: u.get(k, 0) for k in TOKENS}, sorted(set(filter(None, models))), messages
    return None, {k: sum(u.get(k) or 0 for _, u in messages) for k in TOKENS}, sorted(set(filter(None, models))), messages


def this_call(final, resumed, models, prices):
    """USD of this call alone: total_cost_usd counts the whole conversation, so a resumed one is priced from what Claude
    Code reports since its last result, or else from this call's tokens."""
    since = final.get("model_usage_since_last_result")
    if isinstance(since, dict) and since:
        return sum(v.get("costUSD") or 0 for v in since.values() if isinstance(v, dict))
    if not resumed:
        return final.get("total_cost_usd") or 0.0
    return (price([(models[0], final.get("usage") or {})], prices) if len(models) == 1 else None) or 0.0


def context_of(final, messages):
    """Tokens in the context at the last model message, and the size of the model's context window."""
    last = messages[-1][1] if messages else {}
    window = max([m.get("contextWindow") or 0 for m in ((final or {}).get("modelUsage") or {}).values()] or [0])
    return sum(last.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")), window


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
        """cfg: per role its model, effort and spending cap, and `prices`: USD per million tokens per model."""
        self.cfg, self.prompts, self.exe = cfg, pathlib.Path(prompts), shutil.which("claude")
        if not self.exe:
            raise RuntimeError("claude is not on PATH")
        self.version = subprocess.run([self.exe, "--version"], capture_output=True, text=True, env=agent_env(),
                                      stdin=subprocess.DEVNULL).stdout.strip()
        # Nothing that runs commands on this machine, no skills but the agent's own, and English whatever the user's settings say
        self.settings = json.dumps({"disableAllHooks": True, "disableSkillShellExecution": True, "disableBundledSkills": True,
                                    "enabledPlugins": {p: False for p in builtin_plugins(self.exe)}, "language": "english"})

    has_session, forget, keep, label_of, put_back = map(staticmethod, (has_session, forget, keep, label_of, put_back))

    def call(self, role, cwd, task, log_dir, clock, writable=("outbox", "kb"), readable=(), tool=None, system=None, session=None,
             context=0, skills=None, model=None):
        """`clock`: the Clock the call must keep to, or seconds. `tool`: {name from lab_tool.py: the function that answers
        it}. `session`: the id of the agent's conversation;
        the call resumes it if it exists, otherwise starts it. Without one the call keeps nothing. `context`: the tokens
        the conversation holds, which every step of the call reads again: the budget of the call grows with them.
        `skills`: the agent's kb/skills, loaded as a plugin rebuilt for this call. `model`: another model than the role's."""
        clock = clock if isinstance(clock, Clock) else Clock(clock)
        c, d = self.cfg[role] | ({"model": model} if model else {}), pathlib.Path(log_dir)
        prices = self.cfg.get("prices") or {}
        rate = next((prices[k]["cache_read"] for k in sorted(prices, key=len, reverse=True) if c["model"].startswith(k)), 0)
        reread = context * REREADS * rate / 1e6
        max_usd = round(c["max_usd"] + reread, 2)
        system = system or (self.prompts / f"{role}.md").read_text(encoding="utf-8")
        cmd = [self.exe, "-p", "--restricted", "--strict-mcp-config",
               "--output-format", "stream-json", "--verbose", "--model", c["model"],
               "--effort", c["effort"], "--max-budget-usd", str(max_usd), "--permission-mode", "dontAsk",
               "--tools", "Read,Glob,Grep,Write,Edit,Skill", "--system-prompt", system, "--settings", self.settings,
               "--allowedTools", "Read", "Glob", "Grep", "Skill", *(f"Edit(./{w}/**)" for w in writable)]
        cmd += [f"mcp__lab__{name}" for name in tool or ()]
        resumed = bool(session) and has_session(session)
        cmd += ["--resume", session] if resumed else ["--session-id", session] if session else ["--no-session-persistence"]
        for r in readable:
            cmd += ["--add-dir", str(r)]
        plugin, names, refused = build_skills(pathlib.Path(skills), d / "skills") if skills else (None, [], [])
        if plugin:
            cmd += ["--plugin-dir", str(plugin)]
        write(d / "system.md", system)
        write(d / "task.md", task)
        write(d / "call.json", json.dumps({"model": c["model"], "effort": c["effort"], "max_usd": max_usd,
                                           "limit_s": round(clock.left()), "claude_code": self.version,
                                           "session": session, "resumed": resumed, "skills": names, "skills_refused": refused}))
        start = time.time()
        with lab_tool(tool) if tool else contextlib.nullcontext() as mcp, \
                open(d / "task.md", "rb") as text, open(d / "transcript.jsonl", "wb") as out, open(d / "stderr.txt", "wb") as err:
            if mcp:
                cmd += ["--mcp-config", json.dumps(mcp)]
            with subprocess.Popen(cmd, stdin=text, stdout=out, stderr=err, cwd=cwd, env=agent_env(), **children.group()) as p:
                try:
                    while p.poll() is None and (left := clock.left()) > 0:       # the clock may stand still meanwhile
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            p.wait(min(left, 5))
                    late = p.poll() is None
                finally:
                    p.kill()
        used = round(time.time() - start, 1)
        loaded = at_start(d / "transcript.jsonl")
        if [p for p in loaded["plugins"] if p != PLUGIN]:
            log.warning("%s: Claude Code loaded plugins that are not the agent's own: %s", role, loaded["plugins"])
        write(d / "loaded.json", json.dumps(loaded))
        final, tokens, models, messages = read_transcript(d / "transcript.jsonl")
        read = paths_read(d / "transcript.jsonl")
        context, window = context_of(final, messages)
        seen = {"tokens": tokens, "models": models, "context": context, "window": window}
        if final is None:                       # stopped from outside: what the messages seen so far cost, a lower bound
            usd = price(messages, self.cfg.get("prices") or {})
            seen |= {"usd": usd or 0.0, "estimated": usd is not None, "cost_complete": False}
            if late and models:
                return AgentResult("cut", used, error="time limit", read=read, **seen)
            tail = (d / "stderr.txt").read_text(encoding="utf-8", errors="replace")[-500:]
            return AgentResult("unavailable", used, error=tail or ("no answer in time" if late else "ended without a result"), **seen)
        seen["usd"] = this_call(final, resumed, models, self.cfg.get("prices") or {})
        if final.get("is_error"):
            capped = str(final.get("subtype")).startswith("error_max")
            return AgentResult("cut" if capped else "unavailable", used, error=f"{final.get('subtype')}: {final.get('result')}"[:500],
                               read=read, **seen)
        return AgentResult("ok", used, read=read, **seen)
