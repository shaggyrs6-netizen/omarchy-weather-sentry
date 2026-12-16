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


def complete_window(hours):
    if len(hours) != 12:
        return False
    stamps = [datetime.fromisoformat(h["time"]).timestamp() for h in hours]
    return all(b - a == 3600 for a, b in zip(stamps, stamps[1:]))


def evaluate_rule(rule, hours):
    """Return {"id", "group", "status": fires|quiet|missing, "hour", "values"}."""
    usable = [h for h in hours if all(h["values"].get(n) is not None for n in rule.needs)]
    base = {"id": rule.id, "group": rule.group}
    if not usable or (rule.how == "sum" and not complete_window(usable)):
        return {**base, "status": "missing"}
    if rule.when:
        usable = [h for h in usable if rule.when(h["values"])]
        if not usable:
            return {**base, "status": "quiet"}
    if rule.how == "sum":
        total = sum(h["values"][rule.measure] for h in usable)
        return {**base, "status": "fires" if total >= rule.threshold else "quiet",
                "hour": None, "hours": usable, "values": {rule.measure: total}}
    if rule.how == "min":
        peak = min(usable, key=lambda h: h["values"][rule.measure])  # first hour wins ties
        fires = peak["values"][rule.measure] <= rule.threshold
    else:
        peak = max(usable, key=lambda h: h["values"][rule.measure])  # first hour wins ties
        x = peak["values"][rule.measure]
        fires = x < rule.threshold if rule.below else x >= rule.threshold
    return {**base, "status": "fires" if fires else "quiet", "hour": peak,
            "values": {var: peak["values"][var] for _, var, _ in rule.slots}}


def window_label(hours, derived=False):
    """Every model run a window total came from, in order, joined with "and"."""
    seen = []
    for h in hours:
        label = model_label(h)
        if label not in seen:
            seen.append(label)
    label = " and ".join(seen)
    return f"derived from {label}" if derived else label


def render(rule, result, units="us"):
    """The sentence for a firing rule: template + numbers + time + model label."""
    if result["status"] != "fires":
        return None
    h = result["hour"]
    if h is None:                                      # a window total
        filled = {name: _fmt(result["values"][var], kind, units) for name, var, kind in rule.slots}
        return f"{rule.template.format(**filled)} ({window_label(result['hours'], rule.derived)})"
    filled = {name: _fmt(h["values"][var], kind, units) for name, var, kind in rule.slots}
    filled["time"] = _fmt_time(h["time"])
    return f"{rule.template.format(**filled)} ({model_label(h, rule.derived)})"


def evaluate(hours, units="us", *, accumulations=None):
    """All rules over the window. Missing rules are listed, never silently dropped."""
    out = []
    for rule in RULES:
        window = accumulations if rule.how == "sum" and accumulations is not None else hours
        r = evaluate_rule(rule, window)
        item = {"id": r["id"], "group": r["group"], "status": r["status"], "short": rule.short}
        if r["status"] == "fires":
            h = r["hour"]
            item.update(text=render(rule, r, units), model=h["model"] if h else None,
                        run=h["run"] if h else None, time=h["time"] if h else None)
        out.append(item)
    # Keep the strongest shear if it occurs at a different hour. Never pair
    # measurements across hours or present low fuel alone alongside strong shear.
    by_id = {r["id"]: r for r in out}
    shear = by_id["wind.deep_shear"]
    combined = by_id["wind.low_cape_shear"]
    if shear["status"] == "fires":
        suppress = {"fuel.low"}
        if combined.get("time") == shear["time"]:
            suppress.add("wind.deep_shear")
        for i, item in enumerate(out):
            if item["id"] in suppress and item["status"] == "fires":
                out[i] = {**{k: item[k] for k in ("id", "group", "short")}, "status": "quiet"}
    return out


def sentences(hours, units="us"):
    return [r["text"] for r in evaluate(hours, units) if r["status"] == "fires"]
