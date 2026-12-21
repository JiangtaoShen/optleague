"""What the Meta-Agent decides in outbox/plan.json, checked and brought into the form the round uses.

Code does not judge the choices, only that the plan is complete and within the rules. A plan that is not is sent back once
with what is wrong; if it is still wrong, what can be used of it is used, and the rest comes from the last plan.
"""
import json

from .library import SIDES

STATES = ("open", "plateau", "closed")


def items(answer, key):
    return answer[key] if isinstance(answer.get(key), list) else []


def text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def short(x):
    return json.dumps(x, ensure_ascii=False)[:120]


def _states(answer, league, errors):
    """The valid state changes, and the states after them."""
    states, changes = dict(league["states"]), []
    given = answer.get("states", "missing")
    if not isinstance(given, list):
        errors.append('"states" must be a list of {"type", "to", "evidence"}, empty if nothing changes')
        return states, changes
    for x in given:
        if not (isinstance(x, dict) and isinstance(x.get("type"), str) and x["type"] in states and x.get("to") in STATES):
            errors.append(f'"states": {short(x)} needs a known type and "to" among {", ".join(STATES)}')
        elif not text(x.get("evidence"), 800):
            errors.append(f'"states": the change of {x["type"]} to {x["to"]} needs evidence from the dashboard')
        elif league["states"][x["type"]] == "closed":
            errors.append(f'"states": {x["type"]} is closed; a closed type does not open again')
        elif x["to"] != states[x["type"]]:
            states[x["type"]] = x["to"]
            changes.append({"type": x["type"], "from": league["states"][x["type"]], "to": x["to"], "evidence": text(x["evidence"], 800)})
    return states, changes


def _opponents(answer, league, types, g, errors):
    """{type: {side: [ids]}} for these types, keeping only what may play."""
    given = answer.get("opponents")
    if not isinstance(given, dict):
        errors.append('"opponents" must be an object with an entry for each focus type and the revisit type')
        given = {}
    out = {}
    for c in types:
        x = given.get(c)
        if not isinstance(x, dict):
            errors.append(f'"opponents": {c} is missing; give {{"problem": [...], "algorithm": [...]}}')
            x = {}
        out[c] = {}
        for side in SIDES:
            allowed, newest = league["entries"][side].get(c, []), league["newest"][side].get(c)
            named = x.get(side) if isinstance(x.get(side), list) else []
            good = list(dict.fromkeys(i for i in named if i in allowed))
            if not allowed:                                  # nothing there yet, such as algorithms of a type just defined
                out[c][side] = []
                continue
            if not named:
                errors.append(f'"opponents" of {c}: the {side} side needs at least one entry')
            bad = [str(i)[:60] for i in named if i not in allowed]
            if bad:
                errors.append(f'"opponents" of {c}, {side} side: {", ".join(bad)} are not playable entries of {c}')
            if len(named) > g["max_opponents"]:
                errors.append(f'"opponents" of {c}, {side} side: at most {g["max_opponents"]}, it names {len(named)}')
            if named and set(allowed) - {newest} and all(i == newest for i in named):
                errors.append(f'"opponents" of {c}, {side} side: name at least one older entry besides the newest, {newest}')
            out[c][side] = good[:g["max_opponents"]]
    return out


def check_plan(answer, league, cfg, last=None):
    """(errors, plan). errors: what is missing or not allowed, [] if nothing. plan: what the round uses.

    league: {"states": {type: state} of every type there is, "entries": {side: {type: [ids that may play]}},
             "newest": {side: {type: id}}}
    last: the plan of the last round, for whatever this one leaves unusable.
    The plan.json:
      focus      [{"type", "reason"}]: `focus` different types, open once the state changes below are made
      opponents  {type: {"problem": [ids], "algorithm": [ids]}} for each focus type and the revisit type: entries of that type and side that may
                 play, at most max_opponents a side, at least one a side besides that side's newest of the type
      revisit    {"type", "reason"} for a type in plateau, played this round besides the focus types; or null
      new_type   {"open": true or false, "reason"}: whether the problem side defines a new type; only while fewer than
                 n_open types are open
      states     [{"type", "to", "evidence"}]: changes of state, each with the numbers it rests on
      requests   {"problem": [text], "algorithm": [text]}, at most max_requests a side
      verdicts   [{"id", "legitimate", "reason"}], read by the round itself
      reasons    text
    """
    g, errors = cfg["governance"], []
    if not isinstance(answer, dict):
        answer, errors = {}, ["outbox/plan.json is missing or is not a JSON object"]
    states, changes = _states(answer, league, errors)
    reopened = [x for x in changes if x["to"] == "open"]
    while reopened and sum(v == "open" for v in states.values()) > g["n_open"]:      # a plateau type opens only where there is room
        x = reopened.pop()
        states[x["type"]] = x["from"]
        changes.remove(x)
        errors.append(f'"states": {x["type"]} cannot open again: at most {g["n_open"]} types may be open')
    open_types = [c for c, s in states.items() if s == "open"]

    focus, reasons = answer.get("focus"), {}
    want = min(g["focus"], len(open_types))
    if not isinstance(focus, list) or not all(isinstance(x, dict) for x in focus):
        errors.append('"focus" must be a list of {"type", "reason"}')
        focus = []
    named = [x.get("type") for x in focus]
    if len(named) != want and not (errors and errors[0].startswith("outbox")):
        errors.append(f'"focus" must name {want} types, it names {len(named)}')
    if len(set(map(str, named))) != len(named):
        errors.append('"focus" names a type twice')
    errors += [f'"focus": {str(c)[:40]} is not an open type' for c in named if c not in open_types]
    errors += [f'"focus": give a reason for {x.get("type")}' for x in focus if not text(x.get("reason"), 600)]
    chosen = list(dict.fromkeys(c for c in named if c in open_types))[:want]
    reasons = {x["type"]: text(x.get("reason"), 600) for x in focus if x.get("type") in chosen}
    if len(chosen) < want:                                   # what the last plan had, then the open types in their order
        chosen += [c for c in [*(last or {}).get("focus", []), *open_types] if c in open_types and c not in chosen][:want - len(chosen)]

    revisit = answer.get("revisit", "missing")
    if revisit == "missing":
        errors.append('"revisit" is missing: {"type", "reason"}, or null')
        revisit = None
    elif revisit is not None:
        if isinstance(revisit, dict) and isinstance(revisit.get("type"), str) and states.get(revisit["type"]) == "plateau" \
                and text(revisit.get("reason"), 600):
            revisit = revisit["type"] if revisit["type"] not in chosen else None
        else:
            errors.append('"revisit" must be null or {"type", "reason"} naming a type in plateau (after the state changes of this plan)')
            revisit = None
    played = chosen + ([revisit] if revisit else [])
    opponents = _opponents(answer, league, played, g, errors)

    new_type = answer.get("new_type")
    if not (isinstance(new_type, dict) and isinstance(new_type.get("open"), bool)):
        errors.append('"new_type" must be {"open": true or false, "reason": "..."}')
        new_type = False
    elif new_type["open"] and not cfg.get("new_types", True):
        errors.append('"new_type": this league has no new types; set it to false')
        new_type = False
    elif new_type["open"] and len(open_types) >= g["n_open"]:
        errors.append(f'"new_type": {len(open_types)} types are open; a new one may come only while fewer than {g["n_open"]} are')
        new_type = False
    else:
        new_type = new_type["open"]

    requests = answer.get("requests")
    if not isinstance(requests, dict) or any(not isinstance(requests.get(s, []), list) for s in SIDES):
        errors.append('"requests" must be {"problem": [...], "algorithm": [...]}')
        requests = {}
    errors += [f'"requests": at most {g["max_requests"]} for the {s} side' for s in SIDES if len(items(requests, s)) > g["max_requests"]]
    requests = {s: [r for r in (text(x, 600) for x in items(requests, s)) if r][:g["max_requests"]] for s in SIDES}

    if not text(answer.get("reasons"), 10) and answer:
        errors.append('"reasons" is missing')
    plan = {"focus": chosen, "focus_reasons": reasons, "revisit": revisit, "opponents": opponents, "new_type": new_type,
            "states": changes, "requests": requests, "reasons": text(answer.get("reasons"), 2000)}
    return errors, plan
