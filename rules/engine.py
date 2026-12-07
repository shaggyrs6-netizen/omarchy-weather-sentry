"""Evaluate the rule table over a window of merged hours and render the fixed sentences."""

from datetime import datetime

from .table import RULES
from .units import fmt as _fmt, fmt_time as _fmt_time


def model_label(hour, derived=False):
    if hour["run"]:
        run = datetime.fromisoformat(hour["run"].replace("Z", "+00:00"))
        label = f"{hour['model']} {run:%H}Z run, {run.day} {run:%b}"
    else:
        label = f"{hour['model']}, run time not stated"
    return f"derived from {label}" if derived else label


def evaluate_rule(rule, hours):
    """Return {"id", "group", "status": fires|quiet|missing, "hour", "values"}."""
    usable = [h for h in hours if all(h["values"].get(n) is not None for n in rule.needs)]
    base = {"id": rule.id, "group": rule.group}
    if not usable:
        return {**base, "status": "missing"}
    if rule.when:
        usable = [h for h in usable if rule.when(h["values"])]
        if not usable:
            return {**base, "status": "quiet"}
    peak = max(usable, key=lambda h: h["values"][rule.measure])  # first hour wins ties
    x = peak["values"][rule.measure]
    fires = x < rule.threshold if rule.below else x >= rule.threshold
    return {**base, "status": "fires" if fires else "quiet", "hour": peak,
            "values": {var: peak["values"][var] for _, var, _ in rule.slots}}


def render(rule, result, units="us"):
    """The sentence for a firing rule: template + numbers + time + model label."""
    if result["status"] != "fires":
        return None
    h = result["hour"]
    filled = {name: _fmt(h["values"][var], kind, units) for name, var, kind in rule.slots}
    filled["time"] = _fmt_time(h["time"])
    return f"{rule.template.format(**filled)} ({model_label(h, rule.derived)})"


def evaluate(hours, units="us"):
    """All rules over the window. Missing rules are listed, never silently dropped."""
    out = []
    for rule in RULES:
        r = evaluate_rule(rule, hours)
        item = {"id": r["id"], "group": r["group"], "status": r["status"], "short": rule.short}
        if r["status"] == "fires":
            item.update(text=render(rule, r, units), model=r["hour"]["model"],
                        run=r["hour"]["run"], time=r["hour"]["time"])
        out.append(item)
    return out


def sentences(hours, units="us"):
    return [r["text"] for r in evaluate(hours, units) if r["status"] == "fires"]
