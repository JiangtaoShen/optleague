"""An agent's skills: only what is checked reaches Claude Code, and nothing in a skill can run on this machine."""
import json
import pathlib
import subprocess

import pytest
import yaml

from scripted import Scripted, open_system
from seos import agents as agents_module, skills
from seos.agents import ClaudeAgents
from test_loop import play_round


def skill(root, name, head, text="Do it this way.\n", file="SKILL.md"):
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / file).write_text(f"---\n{head}\n---\n{text}", encoding="utf-8")
    return d


def good(root, name="split-by-structure", description="Use when a new type arrives: map it to a known structure first."):
    return skill(root, name, f"name: {name}\ndescription: {description}")


def test_a_good_skill_passes_as_it_is(tmp_path):
    good(tmp_path / "skills")
    (tmp_path / "skills" / "split-by-structure" / "detail.md").write_text("more", encoding="utf-8")
    plugin, names, problems = skills.build(tmp_path / "skills", tmp_path / "plugin")
    assert names == ["split-by-structure"] and problems == []
    assert json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())["name"] == skills.PLUGIN
    out = (plugin / "skills" / "split-by-structure" / "SKILL.md").read_text()
    head = yaml.safe_load(out.split("---\n")[1])
    assert head == {"name": "split-by-structure", "description": "Use when a new type arrives: map it to a known structure first."}
    assert out.endswith("Do it this way.\n") and "kb/skills/split-by-structure/" in out    # where its other files are
    assert [p.name for p in plugin.rglob("*") if p.is_file()] == ["plugin.json", "SKILL.md"]   # nothing else is carried over


@pytest.mark.parametrize("head, text, why", [
    ("name: x1\ndescription: d\nhooks:\n  PreToolUse: []", "", "only the two lines"),
    ("name: x1\ndescription: d\nallowed-tools: Bash", "", "only the two lines"),
    ("name: x1\ndescription: d\nmodel: claude-opus-5-5", "", "only the two lines"),
    ("name: x1\ndescription: d\ncontext: fork", "", "only the two lines"),
    ("name: x1\ndescription: d", "Context: !`touch /tmp/x`\n", "run as a command"),
    ("name: x1\ndescription: d", "```!\ntouch /tmp/x\n```\n", "run as a command"),
    ("name: other\ndescription: d", "", "name must be x1"),
    ("name: x1", "", "description must be"),
    ("name: x1\ndescription: \"two\\nlines\"", "", "description must be"),
    ("name: x1\ndescription: " + "d" * 301, "", "description must be"),
    ("name: x1\ndescription: d", "line\n" * 500, "at most 500"),
    ("- a list", "", "only the two lines"),
    ("name: x1\ndescription: d\nname: x1", "", "only the two lines"),
    ("name: x1\ndescription: d\n  more: x", "", "only the two lines"),
    ("name: x1\ndescription: 'unclosed", "", "description must be"),
])
def test_a_skill_that_breaks_the_rules_is_not_loaded(tmp_path, head, text, why):
    skill(tmp_path / "skills", "x1", head, text)
    plugin, names, problems = skills.build(tmp_path / "skills", tmp_path / "plugin")
    assert plugin is None and names == [] and len(problems) == 1 and why in problems[0], problems
    assert not (tmp_path / "plugin").exists()


def test_names_files_and_links(tmp_path):
    root = tmp_path / "skills"
    skill(root, "Upper", "name: Upper\ndescription: d")
    skill(root, "x" * 41, f"name: {'x' * 41}\ndescription: d")
    (root / "no-head").mkdir()
    (root / "no-head" / "SKILL.md").write_text("just text", encoding="utf-8")
    (root / "notes-only").mkdir()
    (root / "notes-only" / "notes.md").write_text("x", encoding="utf-8")
    (root / "emptied").mkdir()                                       # emptied by the agent: nothing to say
    (root / "loose.md").write_text("x", encoding="utf-8")
    outside = good(tmp_path / "elsewhere", "linked")
    (root / "linked").symlink_to(outside)
    good(root, "real")
    (root / "real-link").mkdir()
    (root / "real-link" / "SKILL.md").symlink_to(outside / "SKILL.md")
    found, problems = skills.read(root)
    assert list(found) == ["real"]
    text = "\n".join(problems)
    for name in ("Upper", "x" * 41, "no-head", "notes-only", "loose.md", "linked", "real-link/SKILL.md: a link"):
        assert f"kb/skills/{name}" in text, name
    assert "emptied" not in text


def test_at_most_so_many_skills(tmp_path):
    for i in range(skills.MOST + 2):
        good(tmp_path / "skills", f"s{i:02d}")
    found, problems = skills.read(tmp_path / "skills")
    assert len(found) == skills.MOST and len(problems) == 2 and "more than" in problems[0]


def test_a_description_cannot_break_out_of_its_line(tmp_path):
    good(tmp_path / "skills", "tricky", "'---\nhooks: x'")             # one YAML string that holds a newline
    _, names, problems = skills.build(tmp_path / "skills", tmp_path / "plugin")
    assert names == [] and "description" in problems[0]
    good(tmp_path / "skills2", "colons", '"a: b --- c # d"')
    plugin, names, _ = skills.build(tmp_path / "skills2", tmp_path / "plugin2")
    head = yaml.safe_load((plugin / "skills" / "colons" / "SKILL.md").read_text().split("---\n")[1])
    assert head == {"name": "colons", "description": "a: b --- c # d"}


def test_the_call_turns_off_hooks_and_all_skills_but_the_agents_own(tmp_path, monkeypatch):
    """The command Claude Code gets: no hooks, no commands in skills, no built-in skills or plugins, and the agent's
    rebuilt skills as the only plugin."""
    ran = []

    def run(cmd, **kw):
        ran.append((cmd, kw))
        if cmd[1:3] == ["plugin", "list"]:
            return subprocess.CompletedProcess(cmd, 0, json.dumps([{"id": "cc-plugin-a@builtin"}, {"id": "mine@synced"}]), "")
        return subprocess.CompletedProcess(cmd, 0, "2.1.0 (Claude Code)", "")
    monkeypatch.setattr(agents_module.subprocess, "run", run)

    class Started(subprocess.Popen):
        def __init__(self, cmd, **kw):
            ran.append((cmd, kw))
            super().__init__(["true"])
    monkeypatch.setattr(agents_module.subprocess, "Popen", Started)
    monkeypatch.setattr(agents_module.shutil, "which", lambda _: "/bin/claude")
    a = ClaudeAgents({"meta": {"model": "m", "effort": "low", "max_usd": 1}}, pathlib.Path("prompts"))
    good(tmp_path / "home" / "kb" / "skills")
    skill(tmp_path / "home" / "kb" / "skills", "bad", "name: bad\ndescription: d\nhooks: {}")
    a.call("meta", tmp_path / "home", "task", tmp_path / "log", 10, system="s", skills=tmp_path / "home" / "kb" / "skills")
    cmd, kw = ran[-1]
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert settings == {"disableAllHooks": True, "disableSkillShellExecution": True, "disableBundledSkills": True,
                        "enabledPlugins": {"cc-plugin-a@builtin": False}, "language": "english"}
    assert kw["env"]["CLAUDE_CODE_DISABLE_BUNDLED_SKILLS"] == "1" and "--restricted" in cmd
    assert "--disable-slash-commands" not in cmd and "Skill" in cmd[cmd.index("--tools") + 1].split(",")
    plugin = pathlib.Path(cmd[cmd.index("--plugin-dir") + 1])
    assert plugin == tmp_path / "log" / "skills" and [p.name for p in (plugin / "skills").iterdir()] == ["split-by-structure"]
    call = json.loads((tmp_path / "log" / "call.json").read_text())
    assert call["skills"] == ["split-by-structure"] and "kb/skills/bad" in call["skills_refused"][0]
    a.call("meta", tmp_path / "home", "task", tmp_path / "log2", 10, system="s")      # no skills: no plugin
    assert "--plugin-dir" not in ran[-1][0]


def test_each_agent_gets_its_own_skills_and_hears_why_one_is_refused(tmp_path):
    agents = Scripted()
    s = open_system(tmp_path / "run", agents)
    good(s.side["problem"] / "kb" / "skills")
    skill(s.side["algorithm"] / "kb" / "skills", "loud", "name: loud\ndescription: d\nmodel: x")
    play_round(s)
    play_round(s)
    homes = {"problem_generator": s.side["problem"], "algorithm_generator": s.side["algorithm"]}
    for role, home in homes.items():
        assert {pathlib.Path(p) for p in agents.skills[role]} == {home / "kb" / "skills"}, role
    assert set(agents.skills["meta"]) == {None} and set(agents.writable["meta"]) == {("outbox",)}     # it keeps no knowledge of its own
    assert not (s.meta / "kb").exists() and not any("kb/" in c["task"] or "kill" in c["task"] for c in agents.seen["meta"])
    first = {role: [c["task"] for c in agents.seen[role] if c["task"].startswith("# Round")][0] for role in homes}
    assert all("kb/skills/<name>/SKILL.md" in t for t in first.values())
    later = [c["task"] for c in agents.seen["algorithm_generator"] if c["task"].startswith("# Round")][-1]
    assert "Skills not loaded: kb/skills/loud/SKILL.md: only the two lines" in later
    assert "Skills not loaded" not in [c["task"] for c in agents.seen["problem_generator"] if c["task"].startswith("# Round")][-1]
    assert not any((h / ".claude").exists() for h in homes.values())          # nothing lands where Claude Code looks itself
