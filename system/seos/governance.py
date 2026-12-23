"""What the Meta-Agent decides in outbox/plan.json, checked and brought into the form the round uses.

Code does not judge the choices, only that the plan is complete and within the rules. A plan that is not is sent back once
with what is wrong; if it is still wrong, what can be used of it is used, and the table fills in the rest.
"""
import json

from .files import foreign
from .library import OTHER, SIDES
from .metric import DEFAULT, OVER, TIMES

NEW = "new"                     # in place of a type: the problem side defines one


def items(answer, key):
    return answer[key] if isinstance(answer.get(key), list) else []


def text(value, limit):
    """One line; nothing of a text that is not in English."""
    return " ".join(value.split())[:limit] if isinstance(value, str) and not foreign(value) else ""


def short(x):
    return json.dumps(x)[:120]


def _page(side, x, league, cfg, last, errors):
    """(the type a side works on, whether it is to define a new one instead). What is wrong is filled in: the page it worked on
    last, else the first one."""
    cls, allowed, there = x.get("type"), side == "problem" and cfg.get("new_types", True), [c for c in league if league[c][side]]
    if not there or allowed and cls == NEW:
        return None, allowed
    if isinstance(cls, str) and cls in there:
        return cls, False
    errors.append(f'"{side}": "type" {short(cls)} is not an open type with {OTHER[side]}s to work against')
    before = ((last or {}).get("pages") or {}).get(side)
    return before if before in there else there[0], False


def _metric(side, x, there, cfg, cls, errors):
    """{entry of the other side: {"weight", "at", "over"}}, the heaviest first; the weights sum to 1. there: the entries that may
    play, in the order in which the table fills in what is missing, with equal weights: the problems most in need of an
    algorithm, or the strongest algorithms, first."""
    most, named, out = cfg["governance"]["targets"], x["metric"] if isinstance(x.get("metric"), dict) else {}, {}
    wrong = [i for i in named if i not in there]
    if wrong or not 1 <= len(named) <= most:
        errors.append(f'"{side}": "metric" must name 1 to {most} {OTHER[side]}s of {cls}' + (f"; {', '.join(i[:40] for i in wrong)} is none that may play" if wrong else ""))
    for i, rule in named.items():
        rule = rule if isinstance(rule, dict) else {}
        w, wants = rule.get("weight"), {"at": tuple(TIMES), "over": OVER}
        bad = [f'"{k}" must be one of {", ".join(map(str, v))}' for k, v in wants.items() if k in rule and (isinstance(rule[k], (bool, list, dict)) or rule[k] not in v)]
        bad += [f"it has no {k}" for k in sorted(set(rule) - {"weight", *wants})]
        fine = isinstance(w, (int, float)) and not isinstance(w, bool) and 0 < w <= 1
        bad += [] if fine else ['"weight" must be a number above 0 and at most 1']
        errors += [f'"{side}": in the metric of {i[:40]}, {b}' for b in bad]
        if fine and i in there:
            out[i] = {"weight": w} | {k: rule[k] if k in rule and not any(b.startswith(f'"{k}"') for b in bad) else DEFAULT[k] for k in wants}
    out = out or {i: {"weight": 1} | DEFAULT for i in there}
    out = dict(sorted(out.items(), key=lambda e: -e[1]["weight"])[:most])
    total = sum(rule["weight"] for rule in out.values())
    return {i: rule | {"weight": round(rule["weight"] / total, 4)} for i, rule in out.items()}


def _trials(side, x, cfg, errors):
    """How many trials the side makes; the most if that is missing or wrong."""
    (least, most), n = cfg["governance"]["trials"], x.get("trials")
    if isinstance(n, int) and not isinstance(n, bool) and least <= n <= most:
        return n
    errors.append(f'"{side}": "trials" must be a whole number from {least} to {most}')
    return most


def check_plan(answer, league, cfg, last=None, to_judge=()):
    """(errors, plan). errors: what is missing or not allowed, [] if nothing. plan: what the round uses.

    league: {open type: {"algorithm": the problems of it that may play, those most in need of an algorithm first, "problem": its
    algorithms, the strongest first}}: what each side may work against
    last: the plan of the last round, whose page fills in for a missing one. to_judge: the entries that wait for a verdict.
    The plan.json:
      algorithm  {"type", "metric": {problem: {"weight", "at", "over"}}, "trials", "reason"}: the page it works on, what counts there,
                 and how many trials it makes
      problem    {"type", "metric": {algorithm: {"weight", "at", "over"}}, "trials", "reason"}, or {"type": "new", "trials", "reason"}: it
                 defines a new type
      verdicts   [{"id", "legitimate", "reason"}], which the round itself reads: here only whether one is missing
    """
    errors = []
    if not isinstance(answer, dict):
        answer, errors = {}, ["outbox/plan.json is missing or is not a JSON object"]
    if foreign(json.dumps(answer, ensure_ascii=False)):
        errors.append("write the plan in English: texts with letters of another script are dropped")
    plan = {"pages": {}, "new_type": False, "metric": {}, "trials": {}, "reasons": {}}
    for side in SIDES:
        x = answer[side] if isinstance(answer.get(side), dict) else {}
        cls, new = _page(side, x, league, cfg, last, errors)
        plan["new_type"] |= new
        plan["pages"][side], plan["reasons"][side] = cls, text(x.get("reason"), 600)
        plan["metric"][side] = _metric(side, x, league[cls][side], cfg, cls, errors) if cls else {}
        plan["trials"][side] = _trials(side, x, cfg, errors if league else []) if cls or new else 0
        if (cls or new and league) and not plan["reasons"][side]:
            errors.append(f'"{side}": give a reason from the table')
    named = {str(v.get("id")) for v in items(answer, "verdicts") if isinstance(v, dict)}
    unjudged = [i for i in to_judge if i not in named]
    errors += [f'"verdicts": none on {", ".join(unjudged)}'] if unjudged else []
    return errors, plan
