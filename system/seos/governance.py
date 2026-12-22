"""What the Meta-Agent decides in outbox/plan.json, checked and brought into the form the round uses.

Code does not judge the choices, only that the plan is complete and within the rules. A plan that is not is sent back once
with what is wrong; if it is still wrong, what can be used of it is used, and the last plan fills in its types.
"""
import json

from .files import foreign
from .library import SIDES
from .table import OVER, TIMES

NEW = "new"                     # in "types": a type the problem side is to define


def items(answer, key):
    return answer[key] if isinstance(answer.get(key), list) else []


def text(value, limit):
    """One line; nothing of a text that is not in English."""
    return " ".join(value.split())[:limit] if isinstance(value, str) and not foreign(value) else ""


def short(x):
    return json.dumps(x)[:120]


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def may_open(league, cfg):
    """Whether a new type may be defined: every open type has had enough iterations."""
    return cfg.get("new_types", True) and all(n >= cfg["governance"]["iterations"] for n in league["types"].values())


def _types(answer, league, cfg, last, errors):
    """The types of the round, NEW among them if there is one, with the reasons."""
    allowed = [*league["types"], *([NEW] if may_open(league, cfg) else [])]
    want, given = min(cfg["governance"]["types"], len(allowed)), answer.get("types")
    if not isinstance(given, list) or not all(isinstance(x, dict) and isinstance(x.get("type"), str) for x in given):
        errors.append('"types" must be a list of {"type", "reason"}')
        given = []
    named = [x["type"] for x in given]
    if len(set(named)) != want or len(named) != want:
        errors.append(f'"types" must name {want} different types, it names {", ".join(named) or "none"}')
    for x in given:
        if x["type"] == NEW and NEW not in allowed:
            errors.append(f'"types": no new type yet: {behind(league, cfg)}')
        elif x["type"] not in allowed:
            errors.append(f'"types": {x["type"][:40]} is not an open type')
        elif not text(x.get("reason"), 600):
            errors.append(f'"types": give a reason for {x["type"]}')
    chosen = list(dict.fromkeys(c for c in named if c in allowed))[:want]
    chosen += [c for c in [*(last or {}).get("types", []), *league["types"]] if c in league["types"] and c not in chosen][:want - len(chosen)]
    return list(dict.fromkeys(chosen)), {x["type"]: text(x.get("reason"), 600) for x in given if x["type"] in chosen}


def behind(league, cfg):
    if not cfg.get("new_types", True):
        return "this league has none"
    need = cfg["governance"]["iterations"]
    return f"every open type needs {need} iterations first; " + ", ".join(f"{c} has {n}" for c, n in league["types"].items() if n < need)


def _metrics(answer, league, cfg, chosen, errors):
    """The metrics set in this plan: [{"problem", "time", "scale", "over", "reason"}]."""
    g, given = cfg["governance"], answer.get("metrics", [])
    if not isinstance(given, list):
        errors.append('"metrics" must be a list of {"problem", "time", "scale", "over", "reason"}')
        given = []
    now, out = {p: (c, m) for c, ps in league["problems"].items() for p, m in ps.items()}, {}
    for x in given:
        p = x.get("problem") if isinstance(x, dict) else None
        if not isinstance(p, str) or p not in now:
            errors.append(f'"metrics": {short(x)} names no problem that may play')
        elif not number(x.get("time")) or x["time"] not in TIMES or not number(x.get("scale")) or not g["least_scale"] <= x["scale"] <= 1 \
                or x.get("over") not in OVER:
            errors.append(f'"metrics" of {p}: time must be one of {", ".join(f"{t:g}" for t in TIMES)}, scale a number from {g["least_scale"]} to 1, '
                          f'over one of {", ".join(OVER)}')
        elif not text(x.get("reason"), 600):
            errors.append(f'"metrics" of {p}: give a reason from the data')
        else:
            out[p] = {"problem": p, "time": x["time"], "scale": x["scale"], "over": x["over"], "reason": text(x["reason"], 600)}
    errors += [f'"metrics": {p} has none yet, and {c} is one of this round\'s types: set one' for c in chosen
               for p, m in league["problems"].get(c, {}).items() if m is None and p not in out]
    for c, ps in league["problems"].items():                 # early scoring is one way to raise the difficulty, never the only one
        early = [p for p, m in ps.items() if (out.get(p) or m or {"time": 1})["time"] < 1]
        most = int(g["early_share"] * len(ps))
        if len(early) > most and any(p in out for p in early):
            errors.append(f'"metrics": {len(early)} of the {len(ps)} problems of {c} would be scored before the end of the time; at most '
                          f'{g["early_share"]:.0%} may be, here {most}')
            for p in [p for p in early if p in out][-(len(early) - most):]:
                out[p]["time"] = 1
    return list(out.values())


def check_plan(answer, league, cfg, last=None, to_judge=()):
    """(errors, plan). errors: what is missing or not allowed, [] if nothing. plan: what the round uses.

    league: {"types": {open type: its iterations}, "problems": {type: {id of a problem that may play: its metric or None}}}
    last: the plan of the last round, for the types if this one names too few. to_judge: the entries that wait for a verdict.
    The plan.json:
      types      [{"type", "reason"}]: the types of the round, one of them possibly "new"
      metrics    [{"problem", "time", "scale", "over", "reason"}]: for every problem of these types that has none, and any change
      requests   {"problem": [text], "algorithm": [text]}, at most max_requests a side
      verdicts   [{"id", "legitimate", "reason"}], which the round itself reads: here only whether one is missing
    """
    g, errors = cfg["governance"], []
    if not isinstance(answer, dict):
        answer, errors = {}, ["outbox/plan.json is missing or is not a JSON object"]
    if foreign(json.dumps(answer, ensure_ascii=False)):
        errors.append("write the plan in English: texts with letters of another script are dropped")
    chosen, reasons = _types(answer, league, cfg, last, errors)
    metrics = _metrics(answer, league, cfg, chosen, errors)
    requests = answer.get("requests")
    if not isinstance(requests, dict) or any(not isinstance(requests.get(s, []), list) for s in SIDES):
        errors.append('"requests" must be {"problem": [...], "algorithm": [...]}')
        requests = {}
    errors += [f'"requests": at most {g["max_requests"]} for the {s} side' for s in SIDES if len(items(requests, s)) > g["max_requests"]]
    requests = {s: [r for r in (text(x, 600) for x in items(requests, s)) if r][:g["max_requests"]] for s in SIDES}
    named = {str(v.get("id")) for v in items(answer, "verdicts") if isinstance(v, dict)}
    unjudged = [i for i in to_judge if i not in named]
    errors += [f'"verdicts": none on {", ".join(unjudged)}'] if unjudged else []
    return errors, {"types": [c for c in chosen if c != NEW], "new_type": NEW in chosen, "reasons": reasons, "metrics": metrics,
                    "requests": requests}
