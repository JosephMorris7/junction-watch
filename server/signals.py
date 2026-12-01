"""Explainable, rule-based signal recommendations. Simulation only: nothing here controls hardware."""
import math

UNKNOWN_STATE = "Unknown: no signal-controller data and signal lights are not read from video"


def pedestrian_timing(plan, crossings, waiting):
    lengths = [c.length_m for c in crossings if c.length_m]
    assumed = len(lengths) < max(1, len(crossings))
    longest = max(lengths + ([plan.default_crossing_m] if assumed else []))
    walk = min(plan.walk_s * 2, plan.walk_s + waiting // 5)
    return math.ceil(walk), math.ceil(longest / plan.walking_speed_mps), assumed, longest


def decide(state, config, since):
    """state: observed demand at one moment. since: seconds since each phase id (and 'PED') was last served."""
    plan = config.plan
    approaches, ped = state["approaches"], state["pedestrians"]
    measured = ped["measured"]
    waiting = ped["waiting"]
    # Nobody still waiting can have waited since before the last pedestrian phase. This matters in
    # simulation, where recorded pedestrians do not react to the simulated walk signal.
    since_ped = since.get("PED")
    longest = ped["longest_wait_s"] if since_ped is None else min(ped["longest_wait_s"], since_ped)
    walk, clearance, assumed, length = pedestrian_timing(plan, config.crossings, waiting)

    scores = []
    for phase in plan.phases:
        data = [approaches[a] for a in phase.approaches]
        queue = sum(d["queue"] for d in data)
        wait = max((d["wait_s"] for d in data), default=0)
        density = max((d["density"] for d in data), default=0)
        flow = sum(d["vehicles"] for d in data)
        score = queue + wait / 15 + 5 * density + 0.3 * flow
        scores.append({"phase": phase.id, "approaches": phase.approaches, "queue": queue,
                       "longest_wait_s": round(wait, 1), "density": round(density, 2), "vehicles": flow,
                       "score": round(score, 2), "unserved_s": round(since.get(phase.id, 0), 1)})

    constraints = [
        "Only approaches marked compatible share a phase; all other pairs are treated as conflicting",
        f"Green kept between {plan.min_green_s:g} and {plan.max_green_s:g} s",
        f"{plan.amber_s:g} s amber and {plan.all_red_s:g} s all-red after each vehicle phase",
        f"Pedestrian phase is exclusive: walk {walk} s plus clearance {clearance} s "
        f"({length:g} m at {plan.walking_speed_mps:g} m/s{', assumed length' if assumed else ''})",
    ]
    if not measured:
        constraints.append("Pedestrian demand is UNKNOWN: no crossing or waiting area is marked for this camera")
    reasons = []

    names = {a.id: a.name or f"approach {a.id}" for a in config.approaches}
    road = lambda ids: " and ".join(names[a] for a in ids)

    def result(kind, action, phase=None, green=None):
        return {"type": kind, "action": action, "phase": phase.id if phase else None,
                "approaches": phase.approaches if phase else [], "green_s": green,
                "amber_s": plan.amber_s if kind == "vehicle" else None, "all_red_s": plan.all_red_s,
                "walk_s": walk if kind == "pedestrian" else None,
                "clearance_s": clearance if kind in ("pedestrian", "clearance") else None,
                "reasons": reasons, "constraints": constraints, "scores": scores, "pedestrians": dict(ped),
                "signal_state": UNKNOWN_STATE}

    if ped.get("on_road") and not ped["on_crossing"]:
        reasons.append(f"{ped['on_road']} pedestrian(s) seen on the road: confirm they are clear before any change")
    if ped["blocked_crossings"]:
        reasons.append(f"{ped['blocked_crossings']} crossing(s) blocked by stopped vehicles: send an officer to clear them")
    if ped["on_crossing"]:
        reasons.append(f"{ped['on_crossing']} pedestrian(s) on a crossing: keep conflicting traffic stopped until clear")
        return result("clearance", "Hold all vehicle approaches red until the crossing is clear")

    if ped.get("on_road") and not config.crossings:
        reasons.append("Crossings are not marked for this camera, so anyone on the road is treated as at risk")
        return result("clearance", "Hold traffic until the road is clear of people")

    queued = [s for s in scores if s["queue"] > 0 or s["vehicles"] > 0]
    ped_score = waiting + 8 * longest / plan.ped_max_wait_s if waiting else 0
    starving = sorted((s for s in queued if s["unserved_s"] >= plan.vehicle_max_red_s),
                      key=lambda s: -s["unserved_s"])
    ped_due = waiting and (longest >= plan.ped_max_wait_s
                           or (since_ped is not None and since_ped >= plan.vehicle_max_red_s))
    best = max(queued, key=lambda s: (s["score"], s["unserved_s"]), default=None)

    just_walked = since_ped is not None and since_ped < plan.min_green_s and best is not None
    if not just_walked and (ped_due or (waiting and not starving
                                        and (best is None or ped_score >= best["score"]))):
        reasons.append(f"{waiting} pedestrian(s) waiting, longest {longest:.0f} s"
                       + (f" (limit {plan.ped_max_wait_s:g} s)" if ped_due else ""))
        return result("pedestrian", "Run the exclusive pedestrian phase (all vehicle approaches red)")
    if best is None:
        reasons.append("No waiting or approaching demand was detected")
        return result("hold", "No change suggested")

    chosen = starving[0] if starving else best
    phase = next(p for p in plan.phases if p.id == chosen["phase"])
    if starving:
        reasons.append(f"{road(phase.approaches)} has not had green for {chosen['unserved_s']:.0f} s")
    else:
        waited = f", longest wait {chosen['longest_wait_s']:.0f} s" if chosen["queue"] else ""
        reasons.append(f"Most demand now: {chosen['vehicles']} vehicle(s) on this road, "
                       f"{chosen['queue']} queued{waited}")
    largest = max(approaches[a]["queue"] for a in phase.approaches)
    green = max(plan.min_green_s, min(plan.max_green_s, math.ceil(4 + largest * plan.headway_s)))
    if waiting:
        # Do not let this green push waiting pedestrians past their limit.
        allowed = max(plan.min_green_s, plan.ped_max_wait_s - longest - plan.amber_s - plan.all_red_s)
        if allowed < green:
            green = math.floor(allowed)
            reasons.append("Green shortened because pedestrians are waiting")
        reasons.append(f"{waiting} pedestrian(s) waiting: schedule the pedestrian phase soon")
    return result("vehicle", f"Give green to {road(phase.approaches)}", phase, green)


def duration(decision, plan):
    if decision["type"] == "vehicle":
        return decision["green_s"] + plan.amber_s + plan.all_red_s
    if decision["type"] == "pedestrian":
        return decision["walk_s"] + decision["clearance_s"] + plan.all_red_s
    return 5.0


def simulate(snapshots, config):
    """Walk through the observed clip, choosing one action after another.

    Open loop: observed traffic does not react to the simulated signals.
    """
    if not snapshots:
        return []
    plan, out = config.plan, []
    t, end = snapshots[0]["t"], snapshots[-1]["t"]
    served = {p.id: t for p in plan.phases}
    index = 0
    while t <= end and len(out) < 5000:
        while index + 1 < len(snapshots) and snapshots[index + 1]["t"] <= t:
            index += 1
        decision = decide(snapshots[index], config, {k: t - v for k, v in served.items()})
        length = duration(decision, plan)
        out.append({"index": len(out), "start_s": round(t, 1), "end_s": round(t + length, 1), **decision})
        t += length
        if decision["type"] == "vehicle":
            served[decision["phase"]] = t
        elif decision["type"] == "pedestrian":
            served["PED"] = t
    return out
