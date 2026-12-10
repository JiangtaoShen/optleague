"""Small file helpers shared by all modules."""
import datetime as dt
import json
import pathlib
import shutil
import time

import yaml


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def write(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def write_yaml(path, data):
    write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))


def read_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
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
    for wait in (0.2, 1, 3, 0):                                  # Windows: a scanner may hold a file for a moment
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            break
        time.sleep(wait)
    path.mkdir(parents=True)
