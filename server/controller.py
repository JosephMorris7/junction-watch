"""Officer control of a SIMULATED traffic signal. Nothing here talks to any hardware.

The dashboard only asks for changes. This module decides when they happen, so the safety rules cannot be
skipped from the screen:
  - only a configured phase can be green, so conflicting roads are never green together
  - every green ends with amber, then a pause with every road red, before anything else starts
  - a green lasts at least the minimum and never longer than the maximum. An officer's Stop ends it sooner
    (after 3 s), a person in the way ends it at once, and both still go through amber
  - the walk signal and the time to finish crossing are never cut short
  - no green starts, and a running green ends, while people are seen in the way
  - ambulance priority only changes the order and how soon another green may end (after 3 s, like Stop). Amber,
    the all-red pause, the walk signal, the maximum green and the check for people all still apply

Times are passed in, which keeps the rules testable.
"""
import math

from .signals import pedestrian_timing

STOP, WALK, RELEASE = ("stop",), ("walk",), ("release",)
SHORTEST_GREEN_S = 3.0  # even a Stop lets a green that has only just lit stay on long enough to be seen


class Refused(Exception):
    """A request the safety rules do not allow."""


def people_in_the_way(live, has_crossings, t):
    """People seen in the last 2 s who make a green unsafe. Same rule as the dashboard's suggestion."""
    recent = [s["pedestrians"] for s in live if t - 2 <= s["t"] <= t + 0.05]
    count = max((p.get("on_crossing", 0) for p in recent), default=0)
    if count:
        return {"count": count, "where": "a crossing"}
    # With no crossings marked, nobody on the road can be assumed safe.
    count = 0 if has_crossings else max((p.get("on_road", 0) for p in recent), default=0)
    return {"count": count, "where": "the road"} if count else None


def _people(hold):
    return f"{hold['count']} {'person is' if hold['count'] == 1 else 'people are'} on {hold['where']}"


class Controller:
    def __init__(self, config, now):
        self.config, self.plan = config, config.plan
        self.phases = {p.id: p for p in config.plan.phases}
        # Start with every road red for the full pause: what was showing before is not trusted.
        self.stage, self.since, self.phase = "clearing", now, None
        self.target, self.requested, self.blocked, self.released = None, now, False, False
        self.walk_s = self.clear_s = 0
        self.next_walk = (0, 0)  # timing for a walk that has been asked for but has not started
        self.note, self.events = None, []
        self.ambulance = None  # phase being cleared for an ambulance
        self.ambulance_over = False  # lets the green given to an ambulance end as soon as it has passed
        self.hand_back_after = False  # priority was asked for while the system was in charge
        self.served = {}  # phase id (and 'PED') -> when it last had its turn
        self.advice = None  # kept here by the decision guide, so its steps stay put while being followed

    @classmethod
    def take_over(cls, config, step, video_t, now, hold):
        """Carry on from the suggestion on screen, so taking control does not itself change the lights."""
        c = cls(config, now)
        if not step:
            return c
        elapsed = max(0.0, video_t - step["start_s"])
        if step["type"] == "vehicle" and not hold and step["phase"] in c.phases:
            green, amber = step["green_s"], c.plan.amber_s
            if elapsed < green:
                c.stage, c.phase, c.since = "green", step["phase"], now - elapsed
            elif elapsed < green + amber:
                c.stage, c.phase, c.since = "amber", step["phase"], now - (elapsed - green)
        elif step["type"] == "pedestrian":
            walk, clear = step["walk_s"], step["clearance_s"]
            if elapsed < walk + clear:
                c.walk_s, c.clear_s = walk, clear
                c.stage = "walk" if elapsed < walk else "walk_clear"
                c.since = now - (elapsed if elapsed < walk else elapsed - walk)
        return c

    def _enter(self, stage, at):
        self.stage, self.since = stage, at

    def _end_green(self, at):
        self.served[self.phase] = at
        self._enter("amber", at)
        self.target = self.target or STOP

    def _shortest(self):
        """How long a running green must stay before it may end for the pending change."""
        quick = self.target == STOP or self.ambulance or self.ambulance_over
        return SHORTEST_GREEN_S if quick else self.plan.min_green_s

    def tick(self, now, hold):
        """Bring the lights up to `now`."""
        for _ in range(20):
            elapsed = now - self.since
            if self.stage == "green":
                if hold and now < self.since + self.plan.max_green_s:
                    self.note = f"Green ended early: {_people(hold)}."
                    self.events.append(self.note)
                    if self.ambulance == self.phase:
                        self.target = ("go", self.phase)  # green again as soon as the people are clear
                    elif self.target == ("go", self.phase):
                        self.target = None
                    self._end_green(now)
                    continue
                due, why = self.since + self.plan.max_green_s, "maximum"
                if self.target and self.target != ("go", self.phase):
                    asked = max(self.requested, self.since + self._shortest())
                    if asked <= due:
                        due, why = asked, "asked"
                if now < due:
                    return
                if why == "maximum":
                    self.note = f"Green ended: it reached the {self.plan.max_green_s:g} s maximum."
                    self.events.append(self.note)
                    if self.target == ("go", self.phase):
                        self.target = None
                    if self.ambulance == self.phase:  # stay in the officer's hands so this is seen
                        self.ambulance, self.target = None, STOP
                        self.note = (f"Ambulance priority ended: green reached the {self.plan.max_green_s:g} s maximum. "
                                     "Ask again if it is still coming.")
                        self.events[-1] = self.note
                self._end_green(due)
            elif self.stage == "amber":
                if elapsed < self.plan.amber_s:
                    return
                self._enter("clearing", self.since + self.plan.amber_s)
            elif self.stage == "walk":
                if elapsed < self.walk_s:
                    return
                self._enter("walk_clear", self.since + self.walk_s)
            elif self.stage == "walk_clear":
                if elapsed < self.clear_s:
                    return
                self.served["PED"] = self.since + self.clear_s
                self._enter("clearing", self.since + self.clear_s)
            else:  # every vehicle signal red: "clearing" until the pause is over, then "red"
                if self.stage == "clearing":
                    if elapsed < self.plan.all_red_s:
                        return
                    ready = self.since + self.plan.all_red_s
                else:
                    ready = now
                start = max(ready, self.requested)
                kind = self.target[0] if self.target else None
                if kind == "go":
                    if hold:
                        self.blocked = True
                        return
                    self.phase = self.target[1]
                    self._enter("green", now if self.blocked else start)
                    self.target, self.blocked = None, False
                elif kind == "walk":
                    self.phase, self.target = None, None
                    self.walk_s, self.clear_s = self.next_walk
                    self._enter("walk", start)
                else:
                    self.released = self.released or kind == "release"  # stays set until the caller sees it
                    self.phase, self.target = None, None
                    if self.stage != "red":
                        self._enter("red", ready)
                    return

    def command(self, command, now, hold, phase=None, waiting=0, from_system=False):
        self.tick(now, hold)
        if self.ambulance and command in ("go", "walk"):
            raise Refused("Ambulance priority is on. Mark the ambulance as passed, or stop all vehicles, first.")
        if command in ("emergency", "passed"):
            if command == "emergency":
                if phase not in self.phases:
                    raise Refused("There is no signal phase for that road.")
                if not self.ambulance:
                    self.hand_back_after = from_system
                self.ambulance, self.ambulance_over = phase, False
                target = None if self.stage == "green" and self.phase == phase else ("go", phase)
            else:
                if not self.ambulance:
                    raise Refused("No ambulance priority is on.")
                self.ambulance, self.ambulance_over = None, True
                target = RELEASE if self.hand_back_after else STOP
        elif command == "go":
            if phase not in self.phases:
                raise Refused("There is no signal phase for that road.")
            if hold:
                raise Refused(f"Green not allowed: {_people(hold)}.")
            target = None if self.stage == "green" and self.phase == phase else ("go", phase)
        elif command == "walk":
            target = None if self.stage == "walk" else WALK
            if target:
                walk, clear, _, _ = pedestrian_timing(self.plan, self.config.crossings, waiting)
                self.next_walk = (walk, clear)
        elif command == "stop":
            target = STOP
        elif command == "release":
            target = RELEASE
        else:
            raise Refused("Unknown command.")
        if command not in ("emergency", "passed"):
            self.ambulance, self.ambulance_over, self.hand_back_after = None, False, False
        self.target, self.requested, self.blocked, self.note = target, now, False, None
        self.released = False
        self.tick(now, hold)

    def state(self, now, hold):
        elapsed = now - self.since
        length = {"green": self.plan.max_green_s, "amber": self.plan.amber_s, "clearing": self.plan.all_red_s,
                  "walk": self.walk_s, "walk_clear": self.clear_s, "red": None}[self.stage]
        seconds = None if length is None or self.blocked else max(1, math.ceil(length - elapsed - 1e-6))
        approaches = self.phases[self.phase].approaches if self.stage in ("green", "amber") else []
        pending = None
        if self.target and not (self.target == STOP and self.stage in ("amber", "clearing")):
            kind = self.target[0]
            if self.stage == "green":
                shortest = self._shortest()
                left = math.ceil(self.since + shortest - now - 1e-6)
                reason = ", after the minimum green" if shortest == self.plan.min_green_s else ""
                when = f"in {left} s{reason}" if left > 0 else "after amber and the all-red pause"
            elif self.stage in ("walk", "walk_clear"):
                when = "after people have finished crossing"
            elif self.blocked:
                when = "when the people are clear"
            else:
                when = "after amber and the all-red pause" if self.stage == "amber" else "after the all-red pause"
            pending = {"kind": kind, "phase": self.target[1] if kind == "go" else None, "when": when}
        ambulance = None
        if self.ambulance:
            green = self.stage == "green" and self.phase == self.ambulance
            waiting_for = (None if green else "walk" if self.stage in ("walk", "walk_clear")
                           else "people" if hold else "signals")
            ambulance = {"phase": self.ambulance, "approaches": self.phases[self.ambulance].approaches,
                         "green": green, "waiting_for": waiting_for}
        return {"stage": self.stage, "phase": self.phase if approaches else None, "approaches": approaches,
                "seconds": seconds, "pending": pending, "note": self.note, "ambulance": ambulance}
