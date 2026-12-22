"""Small file helpers shared by all modules."""
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import threading

import yaml


# The whole system runs in English: letters of other scripts in what an agent writes are refused or reported.
FOREIGN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u0900-\u097f\u0e00-\u0e7f\u3040-\u30ff\u3000-\u303f\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]")


def foreign(text):
    """Whether a text holds letters of a script English does not use."""
    return bool(FOREIGN.search(str(text)))


def english(text):
    """A text that goes from one agent to another, without its lines in other scripts."""
    return "".join(line for line in str(text).splitlines(keepends=True) if not foreign(line))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")     # two threads may write the same file
    tmp.write_text(text, encoding="utf-8", errors="replace")      # agents may send half a character
    tmp.replace(path)


def write_yaml(path, data):
    write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))


def read_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):                # RecursionError: JSON nested thousands deep
        return default


def read_jsonl(path):
    """Skips a line that was cut off by a crash."""
    out, path = [], pathlib.Path(path)
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def empty_dir(path):
    """Left-over files would be taken for new ones, so failing to remove them is an error."""
    path = pathlib.Path(path)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
