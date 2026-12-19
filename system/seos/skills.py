"""An agent's skills: kb/skills/<name>/SKILL.md, written like any other file of its own space.

Before each call, code builds from them a plugin that Claude Code loads, so the agent sees the description of every
skill and can call one up when it applies. Only the name, the description and the text pass. A skill must not bring
hooks, tools, a model or commands of its own: Claude Code would carry them out on this machine, outside the sandbox.
"""
import json
import re

import yaml

PLUGIN = "kb"                       # the skills show as kb:<name>
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
MOST = 30                           # the descriptions of all of them are in the agent's context in every call
DESCRIPTION = 300                   # characters
LINES, BYTES = 500, 50_000          # of SKILL.md; longer detail goes into other files of the skill's folder
COMMANDS = re.compile(r"!`|```!")   # text that Claude Code would run as a shell command when the skill is called up
WHERE = "(The other files of this skill are in kb/skills/{}/; read them there, not in the base directory above.)"
FORMAT = (f"a skill is kb/skills/<name>/SKILL.md (name: a-z 0-9 -, at most 40 characters) that begins with the lines "
          f"'---', 'name: <name>', 'description: <when it applies, one line of at most {DESCRIPTION} characters>', '---'")


def read(folder):
    """The usable skills of kb/skills, {name: (description, text)}, and what is wrong with the others."""
    skills, problems = {}, []
    if not folder.is_dir() or folder.is_symlink():
        return skills, problems
    for d in sorted(folder.iterdir()):
        where = f"kb/skills/{d.name}"
        if d.is_symlink() or not d.is_dir():
            if d.is_symlink() or d.stat().st_size:
                problems.append(f"{where}: not a skill; {FORMAT}")
            continue
        f = d / "SKILL.md"
        if f.is_symlink():
            problems.append(f"{where}/SKILL.md: a link, not a file")
            continue
        if not f.is_file() or not f.stat().st_size:
            if any(p.is_file() and p.stat().st_size for p in d.rglob("*")):
                problems.append(f"{where}: no SKILL.md")
            continue
        error = _check(d.name, f)
        if isinstance(error, str):
            problems.append(f"{where}/SKILL.md: {error}")
        elif len(skills) == MOST:
            problems.append(f"{where}: more than {MOST} skills; merge or empty some")
        else:
            skills[d.name] = error
    return skills, problems


def _check(name, f):
    """(description, text) of a skill, or what is wrong with it."""
    if not NAME.match(name):
        return "the folder name must be 1-40 characters of a-z 0-9 -, starting with a letter or digit"
    raw = f.read_bytes()
    if len(raw) > BYTES:
        return f"{len(raw)} bytes; at most {BYTES}"
    m = re.match(r"---\n(.*?)\n---[ \t]*(?:\n(.*))?\Z", raw.decode("utf-8", errors="replace").replace("\r\n", "\n"), re.S)
    if not m:
        return f"it must begin with a block between --- lines; {FORMAT}"
    head = {}
    for line in m[1].split("\n"):
        field = re.match(r"(name|description):[ \t]*(.*)\Z", line)
        if not field or field[1] in head:
            return f"only the two lines name: and description: may stand between the --- lines, not {line[:60]!r}; {FORMAT}"
        head[field[1]] = _value(field[2])
    if head.get("name") != name:
        return f"name must be {name}, the name of its folder"
    description = head.get("description")
    if not isinstance(description, str) or not description.strip() or re.search(r"[\x00-\x1f\x7f]", description) or len(description) > DESCRIPTION:
        return f"description must be one line of 1-{DESCRIPTION} characters"
    text = m[2] or ""
    if text.count("\n") >= LINES:
        return f"{text.count(chr(10)) + 1} lines; at most {LINES}, with longer detail in other files of the folder"
    if COMMANDS.search(text):
        return "it holds !` or ```!, which would be run as a command; write it otherwise"
    return description.strip(), text


def _value(raw):
    """A value as written, or unquoted if it is quoted."""
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        try:
            value = yaml.safe_load(raw)
        except yaml.YAMLError:
            return None
        return value if isinstance(value, str) else None
    return raw


def build(folder, dest):
    """Writes the plugin of the skills in kb/skills to dest. Returns (dest or None if there are none, names, problems)."""
    skills, problems = read(folder)
    if not skills:
        return None, [], problems
    (dest / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (dest / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": PLUGIN, "version": "1.0.0"}), encoding="utf-8")
    for name, (description, text) in skills.items():
        (dest / "skills" / name).mkdir(parents=True, exist_ok=True)
        (dest / "skills" / name / "SKILL.md").write_text(            # Claude Code names this copy's folder as the skill's
            f"---\nname: {name}\ndescription: {json.dumps(description)}\n---\n{WHERE.format(name)}\n\n{text}", encoding="utf-8")
    return dest, sorted(skills), problems
