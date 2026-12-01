"""The signal decision laid out so a person can check it and carry it out.

  checks  the questions asked, in priority order, and which answer decided
  order   which road should be released first, second, ... and why
  steps   what happens, or what the officer should press, one step at a time

The decision itself comes from signals.decide, so these words can never disagree with the rules.
Like everything here it drives a SIMULATED signal only.
"""
import math

from .controller import WALK
from .signals import decide

REFRESH_S = 10.0  # advice nobody has acted on is worked out again after this long, so it can be read and followed


def history(plan_steps, phases, t):
    """Seconds since each phase (and 'PED', if ever) was served in the suggested plan, at video time t."""
    start = plan_steps[0]["start_s"] if plan_steps else t
    served = {p.id: start for p in phases}
    for step in plan_steps:
        if step["end_s"] > t:
            break
        if step["type"] == "vehicle":
            served[step["phase"]] = step["end_s"]
        elif step["type"] == "pedestrian":
            served["PED"] = step["end_s"]
    return {key: max(0.0, t - when) for key, when in served.items()}


def road(config, phase_id):
    names = {a.id: a.name or f"Road {a.id}" for a in config.approaches}
    phase = next(p for p in config.plan.phases if p.id == phase_id)
    return " and ".join(names[a] for a in phase.approaches)


def _count(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _where(hold, config):
    if hold:
        return "the road" if hold["where"] == "the road" else "the crossing"
    return "the crossing" if config.crossings else "the road"


def _with_hold(snapshot, hold):
    """People seen in the last moments count as still there, as they do for the signal's safety rules."""
    if not hold:
        return snapshot
    ped = dict(snapshot["pedestrians"])
    key = "on_crossing" if hold["where"] == "a crossing" else "on_road"
    ped[key] = max(ped.get(key, 0), hold["count"])
    return {**snapshot, "pedestrians": ped}


def release_order(decision, config, snapshot, ambulance=None):
    plan = config.plan
    rows = []
    for s in decision["scores"]:
        demand = s["queue"] > 0 or s["vehicles"] > 0
        overdue = demand and s["unserved_s"] >= plan.vehicle_max_red_s
        largest = max(snapshot["approaches"][a]["queue"] for a in s["approaches"])
        green = max(plan.min_green_s, min(plan.max_green_s, math.ceil(4 + largest * plan.headway_s)))
        if s["phase"] == decision["phase"]:
            green = decision["green_s"]
        if s["phase"] == ambulance:
            why = "Ambulance: clear its way first"
        elif overdue:
            why = f"No green for {s['unserved_s']:.0f} s"
        elif s["queue"]:
            why = f"{s['queue']} waiting, longest {s['longest_wait_s']:.0f} s"
        elif demand:
            why = f"{_count(s['vehicles'], 'vehicle', 'vehicles')} moving, none waiting"
        else:
            why = "No vehicles now"
        waited = -s["unserved_s"] if overdue else 0  # among overdue roads the longest wait goes first, as in decide
        rows.append({"phase": s["phase"], "approaches": s["approaches"], "queue": s["queue"],
                     "vehicles": s["vehicles"], "score": s["score"], "why": why,
                     "green_s": green if demand or s["phase"] == ambulance else None,
                     "_sort": (s["phase"] != ambulance, s["phase"] != decision["phase"], not overdue, waited,
                               not demand, -s["score"], -s["unserved_s"])})
    rows.sort(key=lambda r: r.pop("_sort"))
    rank = 0
    for r in rows:
        rank += r["green_s"] is not None
        r["rank"] = rank if r["green_s"] is not None else None
    return rows


def checks(decision, config, snapshot, hold, ambulance=None):
    plan, ped = config.plan, snapshot["pedestrians"]
    out = []

    def add(key, question, level, answer):
        out.append({"id": key, "question": question, "level": level, "answer": answer, "decides": False})

    if ambulance:
        add("ambulance", "Is an ambulance coming?", "act", f"Yes, on {road(config, ambulance)}. It goes first.")
    else:
        add("ambulance", "Is an ambulance coming?", "ok", "None reported")

    question = "Is anyone on a crossing?" if config.crossings else "Is anyone on the road?"
    if hold:
        add("crossing", question, "act", f"Yes, {_count(hold['count'], 'person', 'people')}. No green until clear.")
    elif ped.get("on_road") and config.crossings:
        add("crossing", question, "watch",
            f"No, but {_count(ped['on_road'], 'person is', 'people are')} on the road. Look before changing.")
    else:
        add("crossing", question, "ok", "No")
    if ped.get("blocked_crossings"):
        add("blocked", "Is a crossing blocked?", "watch",
            f"Yes, {_count(ped['blocked_crossings'], 'crossing', 'crossings')}. Send an officer to clear it.")

    question = "Do people need to cross now?"
    if not ped["measured"]:
        add("waiting", question, "unknown", "Unknown: no waiting area is marked for this camera")
    elif not ped["waiting"]:
        add("waiting", question, "ok", "Nobody is waiting")
    else:
        text = (f"{_count(ped['waiting'], 'person', 'people')} waiting, longest {ped['longest_wait_s']:.0f} s "
                f"(limit {plan.ped_max_wait_s:g} s)")
        if decision["type"] == "pedestrian":
            add("waiting", question, "act", f"Yes. {text}")
        else:
            add("waiting", question, "watch", f"Not yet. {text}")

    overdue = [s for s in decision["scores"]
               if (s["queue"] or s["vehicles"]) and s["unserved_s"] >= plan.vehicle_max_red_s]
    if overdue:
        worst = max(overdue, key=lambda s: s["unserved_s"])
        add("overdue", "Has a road waited too long?", "act",
            f"Yes, {road(config, worst['phase'])}: no green for {worst['unserved_s']:.0f} s")
    else:
        add("overdue", "Has a road waited too long?", "ok", f"No road has passed {plan.vehicle_max_red_s:g} s")

    busy = [s for s in decision["scores"] if s["queue"] or s["vehicles"]]
    if busy:
        top = max(busy, key=lambda s: (s["score"], s["unserved_s"]))
        add("busiest", "Which road needs it most?", "act" if decision["type"] == "vehicle" else "watch",
            f"{road(config, top['phase'])}: {top['queue']} waiting, "
            f"{_count(top['vehicles'], 'vehicle', 'vehicles')} on it")
    else:
        add("busiest", "Which road needs it most?", "ok", "No vehicles on any watched road")

    # The first check, in this order, that calls for action is the one that decided.
    next((c for c in out if c["level"] == "act"), out[-1])["decides"] = True
    return out


def step(text, status, detail=None, command=None, phase=None, label=None):
    action = {"command": command, "phase": phase, "label": label} if command else None
    return {"text": text, "status": status, "detail": detail, "action": action}


def _following(rows, phase):
    return next((r["phase"] for r in rows if r["rank"] and r["phase"] != phase), None)


def planned_steps(plan_step, later, config, t, hold, rows):
    """While the system is only suggesting: where the suggestion on screen has got to."""
    plan = config.plan
    kind, elapsed = plan_step["type"], max(0.0, t - plan_step["start_s"])
    left = lambda end: f"{max(1, math.ceil(end - elapsed))} s left"
    first = rows[0]["phase"] if rows and rows[0]["rank"] else None

    if kind == "clearance" or (hold and kind in ("vehicle", "hold")):
        where = _where(hold, config)
        out = [step("Stop all vehicles", "now", "Every road shows red"),
               step(f"Wait until {where} is clear", "next",
                    _count(hold["count"], "person there now", "people there now") if hold else None)]
        if first:
            out.append(step(f"Then green for {road(config, first)}", "next"))
        return out

    def after():
        if not later:
            return None
        if later["type"] == "vehicle":
            again = kind == "vehicle" and later["phase"] == plan_step["phase"]
            return f"Next: {road(config, later['phase'])}{' gets another turn' if again else ' gets green'}"
        return {"pedestrian": "Next: people cross", "clearance": "Next: stop all vehicles",
                "hold": "Next: no change"}[later["type"]]

    def timed(parts):
        """parts: (text, seconds, detail). The one containing `elapsed` is current."""
        out, start = [], 0.0
        for n, (text, seconds, detail) in enumerate(parts):
            end = start + seconds
            current = start <= elapsed < end or (n == len(parts) - 1 and elapsed >= end)
            status = "now" if current else "done" if elapsed >= end else "next"
            out.append(step(text, status, left(end) if current else detail))
            start = end
        if after():
            out.append(step(after(), "next"))
        return out

    if kind == "vehicle":
        name = road(config, plan_step["phase"])
        return timed([(f"Green for {name}", plan_step["green_s"], f"{plan_step['green_s']} s"),
                      (f"Amber for {name}", plan.amber_s, f"{plan.amber_s:g} s"),
                      ("All roads red", plan_step["all_red_s"], f"{plan_step['all_red_s']:g} s")])
    if kind == "pedestrian":
        return timed([("People cross, all vehicles stopped", plan_step["walk_s"], f"{plan_step['walk_s']} s"),
                      ("Wait for them to finish", plan_step["clearance_s"] + plan_step["all_red_s"],
                       f"{plan_step['clearance_s'] + plan_step['all_red_s']:g} s")])
    out = [step("No change needed", "now", "Nobody is waiting")]
    if after():
        out.append(step(after(), "next"))
    return out


def _executing(advice, signals, now):
    """Is the advised action under way and not yet finished?"""
    decision = advice["decision"]
    if decision["type"] == "vehicle":
        if signals.target == ("go", decision["phase"]):
            return True
        if signals.stage == "green" and signals.phase == decision["phase"]:
            if advice["started"] is None:
                advice["started"] = max(signals.since, advice["at"])
            return now < advice["started"] + decision["green_s"]
        return False
    if decision["type"] == "pedestrian":
        if signals.stage in ("walk", "walk_clear"):
            advice["started"] = signals.since
            return True
        return signals.target == WALK
    return False


def advise(signals, config, snapshot, hold, now):
    """The advice for an officer in control. It stays put while it can still be followed."""
    snapshot = _with_hold(snapshot, hold)
    since = {key: max(0.0, now - when) for key, when in signals.served.items()}
    if signals.stage == "green":
        since[signals.phase] = 0.0
    if signals.stage in ("walk", "walk_clear"):
        since["PED"] = 0.0
    old = signals.advice
    if old and bool(hold) == old["held"]:
        if _executing(old, signals, now):
            return old
        finished = old["started"] is not None
        overruled = signals.requested > old["at"]  # the officer has asked for something since
        if not finished and not overruled and now - old["at"] < REFRESH_S:
            return old
    advice = {"decision": decide(snapshot, config, since), "snapshot": snapshot, "at": now, "started": None,
              "held": bool(hold)}
    signals.advice = advice
    _executing(advice, signals, now)
    return advice


def live_steps(signals, config, advice, hold, rows, now):
    """What the officer should press or watch, given what the simulated lights are doing."""
    plan, decision = config.plan, advice["decision"]
    stage, kind = signals.stage, decision["type"]
    lit = signals.phase if stage in ("green", "amber") else None
    change = f"Amber {plan.amber_s:g} s, then all roads red {plan.all_red_s:g} s"
    walking = stage in ("walk", "walk_clear")

    if signals.ambulance:
        name = road(config, signals.ambulance)
        green = stage == "green" and signals.phase == signals.ambulance
        if green:
            return [step("Other roads stopped", "done"),
                    step(f"Keep {name} green", "now", "Watch for the ambulance to go through"),
                    step("Mark the ambulance as passed", "next", None, "passed", None, "Ambulance has passed")]
        wait = ("Wait for people to finish crossing" if walking or hold else "Stopping the other roads")
        return [step(wait, "now", None if walking or hold else change), step(f"Green for {name}", "next"),
                step("Mark the ambulance as passed", "next")]

    if kind == "clearance":
        where = _where(hold, config)
        green = stage == "green"
        detail = change if green else "Turning red now" if stage == "amber" else "Every road is red"
        out = [step("Stop all vehicles", "now" if green or stage == "amber" else "done",
                    detail, "stop" if green else None, None, "Stop all vehicles"),
               step(f"Wait until {where} is clear", "next" if green or stage == "amber" else "now",
                    _count(hold["count"], "person there now", "people there now") if hold else None)]
        if rows and rows[0]["rank"]:
            out.append(step(f"Then green for {road(config, rows[0]['phase'])}", "next"))
        return out

    if kind == "pedestrian":
        first = rows[0]["phase"] if rows and rows[0]["rank"] else None
        then = [step(f"Then green for {road(config, first)}", "next")] if first else []
        if walking:
            crossing = stage == "walk"
            seconds = max(1, math.ceil((signals.walk_s if crossing else signals.clear_s) - (now - signals.since)))
            return [step("People cross", "now" if crossing else "done", f"{seconds} s left" if crossing else None),
                    step("Wait for them to finish", "next" if crossing else "now",
                         None if crossing else f"{seconds} s left")] + then
        asked = signals.target == WALK
        return [step("Stop all vehicles", "now", change if asked else "One press stops vehicles in the safe order",
                     None if asked else "walk", None, "Let people cross"),
                step("People cross", "next", f"{decision['walk_s']} s"),
                step("Wait for them to finish", "next", f"{decision['clearance_s']} s")] + then

    if kind == "hold":
        if stage == "green":
            return [step(f"Leave {road(config, signals.phase)} green", "now", "No other road has vehicles")]
        return [step("Nothing to release", "now", "No vehicles or people are waiting")]

    phase, green_s = decision["phase"], decision["green_s"]
    name = road(config, phase)
    following = _following(rows, phase)
    then = step(f"Then check again: {road(config, following)} is next in line" if following
                else "Then check again", "next")
    if stage == "green" and signals.phase == phase:
        started = advice["started"] if advice["started"] is not None else now
        left = min(started + green_s, signals.since + plan.max_green_s) - now
        return [step(f"{name} is green", "now", f"About {max(1, math.ceil(left))} s more"), then]
    pressed = signals.target == ("go", phase)
    command = None if pressed else "go"
    if walking:
        return [step("Wait for people to finish crossing", "now",
                     f"{name} turns green afterwards" if pressed else "You can ask for the next green already",
                     command, phase, f"Give green to {name}"),
                step(f"Green for {name}", "next", f"About {green_s} s"), then]
    wait = math.ceil(signals.since + plan.min_green_s - now) if stage == "green" else 0
    if pressed:
        busy = lit and lit != phase
        if wait > 0:
            first = step(f"{road(config, lit)} keeps green for {wait} s more", "now", "Minimum green time")
        else:
            first = step(f"Stopping {road(config, lit)}" if busy else "All-red pause", "now", change if busy else None)
        return [first, step(f"Green for {name}", "next", f"About {green_s} s"), then]
    if stage == "green":
        other = road(config, signals.phase)
        first = ([step(f"{other} keeps green for {wait} s more", "now", "Minimum green time"),
                  step(f"Give green to {name}", "next", "You can press it now; it waits for the minimum",
                       "go", phase, f"Give green to {name}")] if wait > 0 else
                 [step(f"Give green to {name}", "now", f"{other} turns amber, then all red, first",
                       "go", phase, f"Give green to {name}")])
        return first + [step(f"Keep it green about {green_s} s", "next"), then]
    return [step(f"Give green to {name}", "now", "The all-red pause runs first if needed",
                 "go", phase, f"Give green to {name}"),
            step(f"Keep it green about {green_s} s", "next"), then]


def headline(config, decision, rows, signals):
    """What to do, and the one fact that decided it."""
    if signals and signals.ambulance:
        return (f"Clear the way on {road(config, signals.ambulance)}",
                "An ambulance goes before everything except people who are crossing")
    kind = decision["type"]
    if kind == "vehicle":
        phase = decision["phase"]
        name = road(config, phase)
        green = signals and signals.stage == "green" and signals.phase == phase
        why = next(r["why"] for r in rows if r["phase"] == phase)
        return (f"Keep {name} green" if green else f"Release {name} first"), why
    if kind == "pedestrian":
        ped = decision["pedestrians"]
        return ("Stop vehicles and let people cross",
                f"{_count(ped['waiting'], 'person is', 'people are')} waiting to cross")
    if kind == "clearance":
        return "Stop all vehicles", "People are in the way of traffic"
    return "No change needed", "No vehicles or people are waiting"


def build(config, plan_steps, live, t, hold, signals=None, now=0.0):
    """Everything the screen needs about the current decision. None when there is no plan to explain."""
    if not plan_steps:
        return None
    snapshot = next((s for s in reversed(live) if s["t"] <= t + 0.05), live[0])
    if signals:
        advice = advise(signals, config, snapshot, hold, now)
        decision, seen, ambulance = advice["decision"], advice["snapshot"], signals.ambulance
        rows = release_order(decision, config, seen, ambulance)
        steps = live_steps(signals, config, advice, hold, rows, now)
    else:
        at = max((i for i, s in enumerate(plan_steps) if s["start_s"] <= t + 0.05), default=0)
        current = plan_steps[at]
        interrupted = bool(hold) and current["type"] in ("vehicle", "hold")
        # Explain the moment the suggestion was made, unless people have since stepped in the way.
        when = t if interrupted else current["start_s"]
        seen = next((s for s in reversed(live) if s["t"] <= when + 0.05), live[0])
        if interrupted:
            seen = _with_hold(seen, hold)
        decision = decide(seen, config, history(plan_steps, config.plan.phases, when))
        ambulance = None
        rows = release_order(decision, config, seen)
        later = plan_steps[at + 1] if at + 1 < len(plan_steps) else None
        steps = planned_steps(current, later, config, t, hold, rows)
    shown_hold = hold if signals or decision["type"] == "clearance" else None
    if not shown_hold and decision["type"] == "clearance":
        ped = seen["pedestrians"]
        count = ped.get("on_crossing") or ped.get("on_road") or 0
        shown_hold = {"count": count, "where": "a crossing" if ped.get("on_crossing") else "the road"}
    title, why = headline(config, decision, rows, signals)
    return {"decision": decision["type"], "headline": title, "why": why, "checked_at_s": seen["t"], "steps": steps,
            "checks": checks(decision, config, seen, shown_hold, ambulance), "order": rows,
            "rules": decision["constraints"]}
