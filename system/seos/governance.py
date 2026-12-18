"""What the Meta-Agent may decide, and its list of open problems. Whatever it writes is brought within the limits here."""
from .library import SIDES

ISSUE_TEXTS = ("symptom", "evidence", "cause", "action", "expected", "result")
CLOSED = ("solved", "dropped")
CLOSED_KEPT = 12                # the latest ones stay in view; all of them are in the round records
FURTHEST_CHECK = 30


def items(answer, key):
    return answer[key] if isinstance(answer.get(key), list) else []


def opponents(answer):
    """The entries called back: one list, or one list per side."""
    given = answer.get("opponents")
    lists = given.values() if isinstance(given, dict) else [given]
    return [i for x in lists if isinstance(x, list) for i in x if isinstance(i, str)]


def text(value, limit):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def read_plan(answer, last, cfg):
    """The round as the Meta-Agent wants it. Numbers it leaves out stay as they were."""
    plan = {}
    for k, (_, low, high) in cfg["plan"].items():
        v = answer.get(k)
        usable = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
        plan[k] = int(min(high, max(low, v))) if usable else last[k]
    plan["writers"] = [s for s in SIDES if s in items(answer, "writers")] or list(SIDES)
    requests = answer.get("requests") if isinstance(answer.get("requests"), dict) else {}
    limit = cfg["governance"]["max_requests"]
    plan["requests"] = {s: [r for r in (text(x, 600) for x in items(requests, s)) if r][:limit] for s in SIDES}
    return plan | {"third_evaluation": answer.get("third_evaluation", last["third_evaluation"]) is True}


def read_standards(answer, standards, limits, adjustable, t):
    """The reference time per type, as the Meta-Agent sets it: {type: {reference_time, round, reason}}. A change needs a
    reason. Returns the new standards and the changes."""
    _, low, high = limits
    given = answer.get("standards") if isinstance(answer.get("standards"), dict) else {}
    standards, changes = dict(standards), []
    for cls, x in given.items():
        x = x if isinstance(x, dict) else {}
        v, reason = x.get("reference_time"), text(x.get("reason"), 400)
        if not adjustable(cls) or isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not reason:
            continue
        v = round(min(high, max(low, float(v))), 2)
        if v != standards.get(cls, {}).get("reference_time", limits[0]):
            standards[cls] = {"reference_time": v, "round": t, "reason": reason}
            changes.append({"type": cls} | standards[cls])
    return standards, changes


def update_issues(issues, answer, t, limit):
    """Applies the Meta-Agent's changes to its issues {"open", "closed", "count"}. Code gives the numbers and the dates.
    Returns the new issues and what was changed in this round."""
    open_, closed, count, changes = {i["id"]: i for i in issues["open"]}, list(issues["closed"]), issues["count"], []
    for x in items(answer, "issues"):
        if not isinstance(x, dict):
            continue
        new = {k: text(x.get(k), 500) for k in ISSUE_TEXTS if text(x.get(k), 500)}
        check = x.get("check_round")
        if isinstance(check, int) and not isinstance(check, bool):
            new["check_round"] = min(t + FURTHEST_CHECK, max(t + 1, check))
        issue = open_.get(str(x.get("id")))
        if issue:
            issue = issue | new
            if x.get("status") in CLOSED and issue.get("result"):           # closed only with a result
                issue |= {"status": x["status"], "closed_round": t}
        elif not x.get("id") and "symptom" in new and "action" in new and len(open_) < limit:
            count += 1
            issue = {"id": f"I-{count:03d}", "status": "open", "opened_round": t, "check_round": t + 5} | new
        else:
            continue
        changes.append(issue)
        if issue["status"] in CLOSED:
            del open_[issue["id"]]
            closed.append(issue)
        else:
            open_[issue["id"]] = issue
    return {"open": list(open_.values()), "closed": closed[-CLOSED_KEPT:], "count": count}, changes
