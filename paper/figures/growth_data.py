"""Per-round series for the Layer 1 (process) and Layer 2 (competition) figures, read from one run folder.

    python growth_data.py ../../system/runs/main  ->  growth_data.json next to this file
"""
import collections
import glob
import json
import pathlib
import re
import statistics
import subprocess
import sys
import tarfile

import yaml

SIDES = ("problem", "algorithm")
AGENT_SIDE = {"meta": "meta", "meta_again": "meta", "problem_generator": "problem", "problem_generator_repair": "problem",
              "problem_reflect": "problem", "algorithm_generator": "algorithm", "algorithm_generator_repair": "algorithm",
              "algorithm_reflect": "algorithm"}
SKILL_FILE = re.compile(r"kb/skills/([\w.-]+)/SKILL\.md")
BITE = 0.01             # a problem "bites" when it puts an algorithm more than 1% behind the reference


def class_of(i):
    return ".".join(i.split("-")[1:3])


def load(run):
    world = run / "world"
    cards = {}
    for f in glob.glob(str(world / "*/library/*/*/*/card.yaml")):
        c = yaml.safe_load(open(f))
        cards[c["id"]] = c
    records = [json.loads(open(f).readline()) for f in sorted(glob.glob(str(world / "system/rounds/*.jsonl")))]
    rows = [json.loads(l) for f in sorted(glob.glob(str(world / "system/results/*.jsonl"))) for l in open(f)]
    return cards, records, rows


def history(run, last):
    """Skills and kb bytes per side at the end of each round, from the run's own git history."""
    git = ["git", f"--git-dir={run / 'history.git'}"]
    log = subprocess.run(git + ["log", "--reverse", "--format=%H %s"], capture_output=True, text=True, check=True).stdout
    end = {}
    for line in log.splitlines():
        h, s = line.split(" ", 1)
        m = re.match(r"round (\d+):", s)
        if m:
            end[int(m.group(1))] = h                     # the last commit of a round wins
    out = {}
    for t in range(last + 1):
        if t not in end:
            continue
        tree = subprocess.run(git + ["ls-tree", "-r", "-l", end[t]], capture_output=True, text=True, check=True).stdout
        skills = collections.Counter()
        kb = collections.Counter()
        for line in tree.splitlines():
            meta, path = line.split("\t", 1)
            size = meta.split()[3]
            side = path.split("_side/")[0] if "_side/" in path else path.split("/")[0]
            if "/kb/" not in f"/{path}" and not path.startswith("meta/kb/"):
                continue
            kb[side] += int(size) if size.isdigit() else 0
            if SKILL_FILE.search(path):
                skills[side] += 1
        out[t] = {"skills": dict(skills), "kb_bytes": dict(kb)}
    return out


def transcripts(run):
    """Per round and side: skill edits (Write/Edit of a SKILL.md), skill calls (the Skill tool) and reads of a SKILL.md."""
    out = collections.defaultdict(lambda: collections.Counter())
    for t in sorted(glob.glob(str(run / "archive/round_*.tar.gz"))):
        r = int(re.search(r"round_(\d+)", t).group(1))
        with tarfile.open(t) as tf:
            for m in tf.getmembers():
                if not m.name.endswith("transcript.jsonl"):
                    continue
                side = AGENT_SIDE.get(m.name.split("/")[1][3:], "other")
                for line in tf.extractfile(m).read().decode("utf-8", "replace").splitlines():
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(d, dict) or d.get("type") != "assistant":
                        continue
                    for b in (d.get("message") or {}).get("content") or []:
                        if not isinstance(b, dict) or b.get("type") != "tool_use":
                            continue
                        name, args = b.get("name"), json.dumps(b.get("input", {}))
                        if name == "Skill":
                            out[r][f"{side}:call"] += 1
                        elif SKILL_FILE.search(args):
                            out[r][f"{side}:{'edit' if name in ('Write', 'Edit', 'MultiEdit') else 'read'}"] += 1
    return {r: dict(c) for r, c in out.items()}


def median(xs):
    return statistics.median(xs) if xs else None


def competition(cards, records, rows):
    """Everything in the relative gap to the problem's reference (negative: better than it; a failure counts as 1)."""
    mode = {i: c["mode"] for i, c in cards.items()}
    born = {}                                            # type -> round its defining first algorithm entered
    for i, c in cards.items():
        if i.startswith("ALG") and c["mode"] == "seed":
            born[c["class"]] = min(born.get(c["class"], c["round"]), c["round"])
    closed = {}                                          # type -> round Meta closed it as illegitimate
    for rec in records:
        for v in rec.get("verdicts", []):
            if not v.get("legitimate") and not v["id"].startswith(("PRB-", "ALG-")):
                closed.setdefault(v["id"], rec["round"])

    per = collections.defaultdict(list)                  # (round, evaluation, problem, algorithm) -> gaps
    for r in rows:
        if r["status"] in ("ok", "failed") and r.get("gap") is not None:
            per[(r["round"], r["evaluation"], r["problem"], r["algorithm"])].append(r["gap"])
    pairs = [{"round": k[0], "evaluation": k[1], "problem": k[2], "algorithm": k[3], "type": class_of(k[2]),
              "gap": statistics.median(v), "alg_mode": mode[k[3]], "alg_round": cards[k[3]]["round"]}
             for k, v in per.items()]

    # Problem side: how far the round's new problems put the incumbent, the algorithm side's latest own entry.
    # One entry per problem: the round it was first posed, against the strongest incumbent it met there.
    first_posed = {}
    for p in sorted((p for p in pairs if p["evaluation"] == "1" and p["alg_mode"] != "seed"), key=lambda p: (p["round"], p["gap"])):
        first_posed.setdefault(p["problem"], {k: p[k] for k in ("round", "problem", "algorithm", "type", "gap")})
    bite = sorted(first_posed.values(), key=lambda b: (b["round"], b["problem"]))

    # Algorithm side's answer: a problem that bit the incumbent (gap > BITE), and the best later own entry on it.
    answer = []
    for b in bite:
        if b["gap"] <= BITE:
            continue
        later = [p for p in pairs if p["problem"] == b["problem"] and p["round"] > b["round"] and p["alg_mode"] != "seed"
                 and p["alg_round"] > cards[b["algorithm"]]["round"]]
        if later:
            first_round = min(p["round"] for p in later)
            after = min(p["gap"] for p in later if p["round"] == first_round)
            answer.append(b | {"after_round": first_round, "after_gap": after})
        else:
            answer.append(b | {"after_round": None, "after_gap": None})

    # Per round and type: the newest algorithm played (own entry if any, else the type's first algorithm).
    newest = {}
    for p in pairs:
        key = (p["round"], p["type"])
        rank = (p["alg_mode"] != "seed", p["alg_round"], p["algorithm"])
        if key not in newest or rank > newest[key]:
            newest[key] = rank
    level = collections.defaultdict(list)
    for p in pairs:
        key = (p["round"], p["type"])
        if p["algorithm"] == newest[key][2]:
            level[key].append(p["gap"])
    trajectory = [{"round": t, "type": c, "own": newest[(t, c)][0], "gap": statistics.median(v), "pairs": len(v)}
                  for (t, c), v in sorted(level.items())]

    types = []
    for c, b in sorted(born.items(), key=lambda kv: (kv[1], kv[0])):
        traj = [x for x in trajectory if x["type"] == c]
        seed_gaps = [p["gap"] for p in pairs if p["type"] == c and p["alg_mode"] == "seed"
                     and p["round"] == min((q["round"] for q in pairs if q["type"] == c), default=None)]
        own = [x for x in traj if x["own"]]
        types.append({"type": c, "born": b, "closed_illegitimate": closed.get(c),
                      "first_algorithm_gap": median(seed_gaps),
                      "first_answer": own[0] if own else None, "last": own[-1] if own else None,
                      "rounds_played": len(traj)})

    # Retention: older problems replayed against the round's own algorithms (the yardstick evaluation).
    retention = collections.defaultdict(list)
    for p in pairs:
        if p["evaluation"] == "yardstick" and p["alg_mode"] != "seed":
            retention[p["round"]].append(p["gap"])
    return {"bite": bite, "answer": answer, "trajectory": trajectory, "types": types,
            "retention": {t: {"median": statistics.median(v), "n": len(v), "within": sum(x <= BITE for x in v) / len(v)}
                          for t, v in sorted(retention.items())}}


def process(cards, records):
    last = max(r["round"] for r in records)
    entries = {t: collections.Counter() for t in range(last + 1)}
    for i, c in cards.items():
        if c["status"] == "rejected":
            continue
        side = "problem" if i.startswith("PRB") else "algorithm"
        kind = "seed" if c["mode"] == "seed" else "own"
        entries[c["round"]][f"{side}:{kind}"] += 1
        if c["status"] == "retired":
            entries[c["round"]][f"{side}:retired_by_end"] += 1
    agents = {r["round"]: {a: v.get("usd") or 0.0 for a, v in (r.get("agents") or {}).items()} for r in records}
    minutes = {r["round"]: sum((r.get("seconds") or {}).values()) / 60 for r in records}
    handovers = {r["round"]: r.get("handovers") or [] for r in records}
    writers = {r["round"]: (r.get("plan") or {}).get("writers") or [] for r in records}
    return {"last": last, "entries": {t: dict(c) for t, c in entries.items()}, "usd": agents, "minutes": minutes,
            "handovers": handovers, "writers": writers}


def main():
    run = pathlib.Path(sys.argv[1]).resolve()
    cards, records, rows = load(run)
    data = process(cards, records)
    data["history"] = history(run, data["last"])
    data["transcripts"] = transcripts(run)
    data["competition"] = competition(cards, records, rows)
    out = pathlib.Path(__file__).with_name("growth_data.json")
    out.write_text(json.dumps(data, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
