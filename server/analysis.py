"""Turns tracked boxes into junction measurements. No model or video code, so it is testable."""
from collections import defaultdict
from statistics import mean, median
from types import SimpleNamespace

import cv2
import numpy as np

from .geometry import inside, polygon, segments_cross
from .risk import LEVELS, RiskDetector
from .signals import simulate
from .tracks import Track, VEHICLES

BUCKET_S = 10
MIN_WAIT_S = 2.0
CONDITIONS = ["Light", "Moderate", "Heavy", "Severe"]


def condition(queue, density):
    """Mostly the number of waiting vehicles. A crowded view moves it up one step, never for a lone vehicle:
    on a small road area one large vehicle already covers much of it."""
    level = 0 if queue < 2 else 1 if queue < 5 else 2 if queue < 10 else 3
    if queue >= 2 and density >= 0.5:
        level = min(3, level + 1)
    return ("Light", "Moderate", "Heavy", "Severe")[level]


def turn_type(origin_direction, exit_direction):
    """Turn seen by the driver. Directions name the side of the junction a road is on."""
    if not origin_direction or not exit_direction:
        return None
    order = "NESW"
    step = (order.index(exit_direction) - order.index(origin_direction)) % 4
    return {1: "left", 2: "straight", 3: "right"}.get(step)


def avg(values, digits=1):
    return round(mean(values), digits) if values else None


class JunctionAnalyzer:
    def __init__(self, config, size, settings, hints=None):
        self.config, self.size, self.settings = config, size, settings
        self.hints = hints or {}  # vehicle id -> approach, when approaches were learned from movement
        self.tracks = {}
        self.homography = None
        if config.calibration:
            c = config.calibration
            ground = np.array([[0, 0], [c.width_m, 0], [c.width_m, c.length_m], [0, c.length_m]], np.float32)
            self.homography = cv2.getPerspectiveTransform(polygon(c.points, size), ground)

        self.approaches = []
        for a in config.approaches:
            region = polygon(a.region, size)
            queue = polygon(a.queue, size)
            if region is None and queue is None:
                continue
            area = region if region is not None else queue
            scale = 0.25
            mask = np.zeros((int(size[1] * scale) + 1, int(size[0] * scale) + 1), np.uint8)
            cv2.fillPoly(mask, [(area * scale).astype(np.int32)], 1)
            self.approaches.append(SimpleNamespace(
                id=a.id, name=a.name, direction=a.direction, area=area, queue=queue if queue is not None else area,
                label=np.array(a.label_at) * size if a.label_at else area.mean(axis=0),
                has_queue=queue is not None, stop=polygon(a.stop_line, size), entry=polygon(a.entry, size),
                exit=polygon(a.exit, size), mask=mask, mask_area=max(1, int(mask.sum()))))
        zone = lambda z: SimpleNamespace(id=z.id, approach=z.approach, poly=polygon(z.polygon, size))
        self.crossings = [zone(z) for z in config.crossings]
        self.waiting = [zone(z) for z in config.waiting_zones]
        self.conflict = [zone(z) for z in config.conflict_zones]
        self.risk = RiskDetector(self)

        ids = [a.id for a in self.approaches]
        self.origin, self.exit_of = {}, {}
        self.exit_only = set()
        self.queue_state = {}  # vehicle id -> {approach, since, last}
        self.vehicle_wait = {a: defaultdict(float) for a in ids}
        self.crossed_stop = {a: set() for a in ids}
        self.last_foot = {}
        self.ped_wait = defaultdict(float)  # total waiting per pedestrian
        self.ped_episode = {}  # id -> (start, last)
        self.ped_crossing = {}  # id -> (start, last, zone)
        self.crossing_durations = []
        self.outside_since = {}
        self.series = []  # one row per processed frame
        self.snapshots = []
        self.next_snapshot = 0.0

    # ----- zone helpers -----
    def crossing_at(self, point):
        return next((z for z in self.crossings if inside(z.poly, point)), None)

    def waiting_at(self, point):
        return next((z for z in self.waiting if inside(z.poly, point)), None)

    def on_road(self, point):
        """On the carriageway outside any waiting zone."""
        if self.waiting_at(point):
            return False
        return any(inside(a.area, point) for a in self.approaches) or any(inside(z.poly, point) for z in self.conflict)

    def location(self, point):
        for zone in (self.crossing_at(point), self.waiting_at(point)):
            if zone and zone.approach:
                return zone.approach
        for a in self.approaches:
            if inside(a.area, point) or inside(a.queue, point):
                return a.id
        return "Junction"

    # ----- per frame -----
    def update(self, t, detections):
        """detections: [(track_id, class, [x1,y1,x2,y2])]. Returns ids involved in an active event."""
        current = []
        for track_id, cls, box in detections:
            track = self.tracks.get(track_id)
            if track is None:
                track = self.tracks[track_id] = Track(track_id, t)
            track.update(t, cls, box, self.homography)
            current.append(track)
        pedestrians = [k for k in current if k.cls == "person"]
        vehicles = [k for k in current if k.cls in VEHICLES]
        row = {"t": t, "pedestrians": len(pedestrians), "vehicles": len(vehicles), "approaches": {}}
        for a in self.approaches:
            row["approaches"][a.id] = self._approach(t, a, vehicles)
        self._pedestrians(t, pedestrians, vehicles, row)
        self.risk.update(t, pedestrians, vehicles)
        row["blocked_crossings"] = self.risk.currently_blocked
        for v in vehicles:
            self.last_foot[v.id] = v.foot
        self.series.append(row)
        if t >= self.next_snapshot:
            self.snapshots.append(self._snapshot(t))
            self.next_snapshot = int(t) + 1
        return {o["id"] for e in self.risk.events.values() if t - e["end_t"] < 0.5 and e["level"] != "Low"
                for o in e["objects"]}

    def _approach(self, t, a, vehicles):
        present = moving = waiting = 0
        occupied = np.zeros_like(a.mask)
        longest = 0.0
        waits, queue_distance = [], None
        for v in vehicles:
            foot = v.foot
            hint = self.hints.get(v.id)
            if hint:
                if hint != a.id:
                    continue  # learned regions can overlap; keep each vehicle on its own approach
                self.origin.setdefault(v.id, (a.id, t))
            if v.id not in self.origin and v.id not in self.exit_only:
                if inside(a.exit, foot):
                    self.exit_only.add(v.id)  # first seen leaving the junction: not inbound demand
                elif inside(a.entry, foot) or (a.entry is None and inside(a.area, foot)):
                    self.origin[v.id] = (a.id, t)
            if inside(a.exit, foot) and v.id in self.origin and self.origin[v.id][0] != a.id:
                self.exit_of.setdefault(v.id, a.id)
            previous = self.last_foot.get(v.id)
            if a.stop is not None and previous is not None and self.origin.get(v.id, ("",))[0] == a.id \
                    and segments_cross(previous, foot, a.stop[0], a.stop[1]):
                self.crossed_stop[a.id].add(v.id)
            in_area = inside(a.area, foot)
            in_queue = inside(a.queue, foot)
            if not (in_area or in_queue) or v.id in self.exit_only:
                continue
            present += 1
            x1, y1, x2, y2 = v.box
            cv2.rectangle(occupied, (int(x1 / 4), int((y1 + y2) / 8)), (int(x2 / 4), int(y2 / 4)), 1, -1)
            if v.state == "moving":
                moving += 1
            state = self.queue_state.get(v.id)
            if in_queue and v.state in ("stopped", "slow"):
                if state is None or state["approach"] != a.id or t - state["last"] > 1.5:
                    state = self.queue_state[v.id] = {"approach": a.id, "since": t, "last": t, "counted": False}
                state["last"] = t
                held = t - state["since"]
                if held >= MIN_WAIT_S:
                    # Count the whole stop once it qualifies, then add each new interval.
                    increment = held if not state["counted"] else t - state["counted"]
                    state["counted"] = t
                    self.vehicle_wait[a.id][v.id] += increment
                    waiting += 1
                    longest = max(longest, self.vehicle_wait[a.id][v.id])
                    waits.append(self.vehicle_wait[a.id][v.id])
                    if v.ground is not None and a.stop is not None:
                        middle = np.array([[a.stop.mean(axis=0)]], np.float32)
                        origin = cv2.perspectiveTransform(middle, self.homography)[0][0]
                        d = float(np.linalg.norm(v.ground - origin))
                        queue_distance = max(queue_distance or 0, d)
        density = float((occupied & a.mask).sum()) / a.mask_area
        return {"present": present, "moving": moving, "waiting": waiting, "density": density,
                "longest_wait": longest, "mean_wait": mean(waits) if waits else 0, "queue_m": queue_distance}

    def _pedestrians(self, t, pedestrians, vehicles, row):
        waiting = on_crossing = 0
        longest = 0.0
        for p in pedestrians:
            crossing = self.crossing_at(p.foot)
            zone = self.waiting_at(p.foot)
            if zone and not crossing:
                start, last = self.ped_episode.get(p.id, (t, t))
                if t - last > 1.5:
                    start = last = t
                self.ped_wait[p.id] += t - last
                self.ped_episode[p.id] = (start, t)
                waited = t - start
                waiting += 1
                longest = max(longest, waited)
                if waited >= self.settings.long_wait_s:
                    self.risk.add(("long_wait", p.id, round(start)), t, "Long pedestrian wait",
                                  "Medium" if waited >= 2 * self.settings.long_wait_s else "Low", "pedestrian",
                                  p.foot, [{"id": p.id, "type": "pedestrian"}],
                                  f"Waited {waited:.0f} s in waiting zone {zone.id} (threshold "
                                  f"{self.settings.long_wait_s:.0f} s).", "observed", {"wait_s": round(waited, 1)})
            if crossing:
                on_crossing += 1
                start, last, zone_id = self.ped_crossing.get(p.id, (t, t, crossing.id))
                if t - last > 1.5:
                    self._end_crossing(p.id)
                    start, zone_id = t, crossing.id
                self.ped_crossing[p.id] = (start, t, zone_id)
            if self.crossings and not crossing and self.on_road(p.foot) and p.state in ("moving", "slow"):
                since, last = self.outside_since.get(p.id, (t, t))
                if t - last > 0.6:
                    since = t
                self.outside_since[p.id] = (since, t)
                if t - since >= 1.5:
                    near = any(v.state == "moving" and np.hypot(v.foot[0] - p.foot[0], v.foot[1] - p.foot[1])
                               < 3 * (p.box[3] - p.box[1]) for v in vehicles)
                    self.risk.add(("outside", p.id), t, "Crossing outside marked crossing",
                                  "Medium" if near else "Low", "pedestrian", p.foot,
                                  [{"id": p.id, "type": "pedestrian"}],
                                  "A walking pedestrian was on the road outside every marked crossing"
                                  + (", with moving traffic nearby." if near else ".")
                                  + " This may be a police officer or road worker.", "observed")
        on_road = sum(1 for p in pedestrians if not self.crossing_at(p.foot) and self.on_road(p.foot))
        row.update(ped_on_road=on_road, ped_waiting=waiting, ped_longest_wait=longest, ped_on_crossing=on_crossing)

    def _end_crossing(self, pid):
        start, last, zone = self.ped_crossing.pop(pid)
        if last - start >= 1.0:
            self.crossing_durations.append({"id": pid, "zone": zone, "duration_s": round(last - start, 1)})

    def _snapshot(self, t):
        """Demand over the last few seconds, smoothed against flicker."""
        recent = [r for r in self.series[-100:] if t - r["t"] <= 4.0] or self.series[-1:]
        approaches = {}
        for a in self.approaches:
            rows = [r["approaches"][a.id] for r in recent]
            approaches[a.id] = {
                "queue": int(round(median(r["waiting"] for r in rows))),
                "vehicles": int(round(median(r["present"] for r in rows))),
                "wait_s": round(rows[-1]["longest_wait"], 1),
                "density": round(mean(r["density"] for r in rows), 3)}
        newest = [r for r in recent if t - r["t"] <= 1.0] or recent
        for data in approaches.values():
            data["condition"] = condition(data["queue"], data["density"])
        now = self.series[-1]
        return {"t": round(t, 1), "approaches": approaches, "vehicles": now["vehicles"],
                "total_pedestrians": now["pedestrians"], "pedestrians": {
            "on_road": int(round(median(r["ped_on_road"] for r in newest))),
            "measured": bool(self.crossings or self.waiting),
            "waiting": int(round(median(r["ped_waiting"] for r in recent))),
            "longest_wait_s": round(newest[-1]["ped_longest_wait"], 1),
            "on_crossing": max(r["ped_on_crossing"] for r in newest),
            "blocked_crossings": self.series[-1]["blocked_crossings"]}}

    # ----- results -----
    def report(self, duration, fps):
        for pid in list(self.ped_crossing):
            self._end_crossing(pid)
        minimum = max(3, int(fps * 0.5))
        stable = {i: k for i, k in self.tracks.items() if k.frames >= minimum}
        vehicles = {i: k for i, k in stable.items() if k.is_vehicle}
        people = {i for i, k in stable.items() if k.cls == "person"}
        events = sorted((e for e in self.risk.events.values() if all(o["id"] in stable for o in e["objects"])),
                        key=lambda e: e["t"])
        for number, event in enumerate(events, 1):
            event["id"] = number

        final = [r for r in self.series if duration - r["t"] <= 10]
        table = []
        for letter in "ABCD":
            a = next((x for x in self.approaches if x.id == letter), None)
            if a is None:
                table.append({"id": letter, "configured": False})
                continue
            rows = [r["approaches"][letter] for r in self.series]
            ids = [i for i, (o, _) in self.origin.items() if o == letter and i in vehicles]
            waits = [w for i, w in self.vehicle_wait[letter].items() if i in vehicles]
            mean_queue = mean(r["waiting"] for r in rows) if rows else 0
            mean_density = mean(r["density"] for r in rows) if rows else 0
            queue_m = [r["queue_m"] for r in rows if r["queue_m"] is not None]
            turns = defaultdict(int)
            for i in ids:
                out = self.exit_of.get(i)
                if out:
                    other = next(x for x in self.approaches if x.id == out)
                    turns[turn_type(a.direction, other.direction) or f"to {out}"] += 1
            through = len(self.crossed_stop[letter] & set(vehicles)) if a.stop is not None else None
            recent = [r["approaches"][letter] for r in final]
            table.append({
                "id": letter, "configured": True, "name": a.name, "direction": a.direction,
                "vehicle_count": len(ids),
                "by_type": {c: sum(vehicles[i].cls == c for i in ids) for c in VEHICLES},
                "waiting_at_end": self.snapshots[-1]["approaches"][letter]["queue"] if self.snapshots else 0,
                "moving_average": round(mean(r["moving"] for r in rows), 1) if rows else 0,
                "average_queue": round(mean_queue, 1),
                "peak_queue": max((r["waiting"] for r in rows), default=0),
                "peak_queue_m": round(max(queue_m), 1) if queue_m else None,
                "vehicles_that_waited": len(waits),
                "average_wait_s": avg(waits),
                "longest_wait_s": round(max(waits), 1) if waits else None,
                "density": round(mean_density, 3),
                "peak_density": round(max((r["density"] for r in rows), default=0), 3),
                "throughput": through,
                "throughput_per_hour": round(through * 3600 / duration) if through is not None and duration >= 30 else None,
                "turns": dict(turns) if any(x.exit is not None for x in self.approaches if x.id != letter) else None,
                "condition": condition(mean_queue, mean_density),
                "current_condition": condition(mean(r["waiting"] for r in recent) if recent else 0,
                                               mean(r["density"] for r in recent) if recent else 0)})

        timeline = []
        for n in range(int(duration // BUCKET_S) + 1):
            start = n * BUCKET_S
            rows = [r for r in self.series if start <= r["t"] < start + BUCKET_S]
            if not rows:
                continue
            entry = {"start_s": start,
                     "vehicles": max(r["vehicles"] for r in rows),
                     "pedestrians": max(r["pedestrians"] for r in rows),
                     "ped_waiting": max(r["ped_waiting"] for r in rows),
                     "ped_on_crossing": max(r["ped_on_crossing"] for r in rows),
                     "events": sum(start <= e["t"] < start + BUCKET_S for e in events)}
            for a in self.approaches:
                entry[f"queue_{a.id}"] = max(r["approaches"][a.id]["waiting"] for r in rows)
                entry[f"density_{a.id}"] = round(mean(r["approaches"][a.id]["density"] for r in rows), 3)
                entry[f"arrivals_{a.id}"] = sum(1 for i, (o, at) in self.origin.items()
                                                if o == a.id and i in vehicles and start <= at < start + BUCKET_S)
            timeline.append(entry)

        waits = [w for i, w in self.ped_wait.items() if i in people and w >= MIN_WAIT_S]
        measured_waits = bool(self.waiting)
        count = lambda category: sum(e["category"] == category for e in events)
        safety = [e for e in events if e["category"] != "Long pedestrian wait"]
        hotspots = defaultdict(int)
        for e in safety:
            if e["kind"] == "pedestrian" or "crossing" in e["category"].lower():
                hotspots[e["approach"]] += 1
        pedestrian = {
            "total": len(people),
            "peak_waiting": max((r["ped_waiting"] for r in self.series), default=0) if measured_waits else None,
            "waiting_at_end": self.snapshots[-1]["pedestrians"]["waiting"] if measured_waits and self.snapshots else None,
            "average_wait_s": avg(waits) if measured_waits else None,
            "longest_wait_s": round(max(waits), 1) if waits else None,
            "used_crossing": len({c["id"] for c in self.crossing_durations if c["id"] in people}) if self.crossings else None,
            "average_crossing_s": avg([c["duration_s"] for c in self.crossing_durations if c["id"] in people]),
            "outside_crossing": count("Crossing outside marked crossing") if self.crossings else None,
            "blocked_crossings": count("Blocked pedestrian crossing") if self.crossings else None,
            "conflicts": sum("(PET)" in e["category"] or "(TTC)" in e["category"] for e in events),
            "hotspots": dict(sorted(hotspots.items(), key=lambda kv: -kv[1]))}

        configured = [a for a in table if a["configured"]]
        all_waits = [w for a in self.vehicle_wait.values() for i, w in a.items() if i in vehicles]
        worst = max((a["current_condition"] for a in configured), key=CONDITIONS.index, default="Unknown")
        overview = {
            "duration_s": round(duration, 1), "vehicles": len(vehicles), "pedestrians": len(people),
            "by_type": {c: sum(k.cls == c for k in vehicles.values()) for c in VEHICLES},
            "congestion": worst, "average_vehicle_wait_s": avg(all_waits),
            "alerts": len(safety), "high_risk": sum(e["level"] in ("High", "Critical") for e in safety),
            "by_level": {level: sum(e["level"] == level for e in safety) for level in LEVELS}}

        dependencies = []
        if not self.approaches:
            dependencies.append("Detection only: there was not enough vehicle movement to work out the approaches, "
                                "so approach, queue, waiting and signal results were not produced.")
        if self.homography is None:
            dependencies.append("No calibration: speed, TTC, braking and queue length in metres were not measured.")
        if not self.crossings:
            dependencies.append("No crossing is marked for this camera: crossing use, blocking and outside-crossing checks were "
                                "not run.")
        if not self.waiting:
            dependencies.append("No pedestrian waiting area is marked for this camera: waiting time was not measured.")
        if any(a.stop is None for a in self.approaches):
            dependencies.append("Vehicles passing through were not counted on roads without a marked stop line.")
        if self.approaches and all(a.exit is None for a in self.approaches):
            dependencies.append("Turning movements were not measured: no exit areas are marked for this camera.")
        elif any(not a.direction for a in self.approaches):
            dependencies.append("Left, straight and right need a compass direction on both approaches.")
        if 0 < len(self.approaches) < 4:
            dependencies.append(f"Only {len(self.approaches)} of 4 roads were identified in this view.")
        dependencies.append("Signal state is unknown: signal lights are not read and no controller is connected.")

        plan = simulate(self.snapshots, self.config) if self.approaches else []
        return {"overview": overview, "approaches": table, "pedestrians": pedestrian, "events": events,
                "timeline": timeline, "plan": plan, "dependencies": dependencies, "live": self.snapshots,
                "observations": observations(table, pedestrian, events),
                "crossings": self.crossing_durations}


def observations(table, ped, events):
    """Plain findings and suggested interventions, each tied to a measured value."""
    out = []
    label = lambda a: a.get("name") or f"Approach {a['id']}"
    configured = [a for a in table if a["configured"]]
    busiest = max(configured, key=lambda a: (a["average_queue"], a["vehicle_count"]), default=None)
    if busiest and (busiest["average_queue"] > 0 or busiest["vehicle_count"]):
        out.append({"finding": f"{label(busiest)} had the most waiting traffic: {busiest['vehicle_count']} vehicles "
                               f"in all, up to {busiest['peak_queue']} waiting at once.",
                    "intervention": f"Check that {label(busiest)} gets enough green time."})
    for a in configured:
        if a["condition"] in ("Heavy", "Severe"):
            out.append({"finding": f"{label(a)} stayed {'jammed' if a['condition'] == 'Severe' else 'very busy'}.",
                        "intervention": f"Watch {label(a)} at peak hours and consider posting an officer."})
    if ped["longest_wait_s"] and ped["longest_wait_s"] >= 45:
        out.append({"finding": f"Someone waited {ped['longest_wait_s']:.0f} seconds to cross.",
                    "intervention": "Give people a chance to cross more often."})
    if ped["blocked_crossings"]:
        out.append({"finding": f"Vehicles stopped on a crossing {ped['blocked_crossings']} time(s).",
                    "intervention": "Enforce the stop line and check that it can be clearly seen."})
    if ped["outside_crossing"]:
        out.append({"finding": f"People crossed away from the crossing {ped['outside_crossing']} time(s).",
                    "intervention": "Check whether the crossing is where people actually walk."})
    high = [e for e in events if e["level"] in ("High", "Critical")]
    if high:
        out.append({"finding": f"{len(high)} serious moment(s) were flagged.",
                    "intervention": "Watch each clip before acting, because these are estimates."})
    if not configured:
        out.append({"finding": "Vehicles and people were counted, but the roads could not be worked out.",
                    "intervention": "Use at least one minute from a fixed camera with traffic moving through "
                                    "the junction."})
    if not out:
        out.append({"finding": "Nothing unusual was measured.",
                    "intervention": "This does not prove the junction is safe. Check a busier time of day."})
    return out
