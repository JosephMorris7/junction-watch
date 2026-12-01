"""Safety events. 'observed' = seen directly in image zones. 'estimated' = inferred from trajectories."""
import numpy as np

from .geometry import footprint_points, inside, overlap

LEVELS = ["Low", "Medium", "High", "Critical"]
TTC_LIMIT_S = 2.0
CONFLICT_DISTANCE_M = 1.5
PET_LIMIT_S = 3.0


def time_to_collision(ped_pos, ped_vel, veh_pos, veh_vel):
    """Seconds to closest approach under constant velocity, only if the paths actually conflict."""
    p = np.subtract(veh_pos, ped_pos)
    v = np.subtract(veh_vel, ped_vel)
    speed_sq = float(v @ v)
    vehicle_speed = float(np.linalg.norm(veh_vel))
    if speed_sq < 1e-6 or not 1.5 <= vehicle_speed <= 35:
        return None
    t = -float(p @ v) / speed_sq
    if not 0 < t <= TTC_LIMIT_S or float(np.linalg.norm(p + v * t)) >= CONFLICT_DISTANCE_M:
        return None
    return t


def crossing_paths(v1, v2, min_degrees=30):
    n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
    if n1 < 1e-6 or n2 < 1e-6:
        return False
    angle = np.degrees(np.arccos(np.clip(np.dot(v1, v2) / (n1 * n2), -1, 1)))
    return min_degrees <= angle <= 180 - min_degrees


class RiskDetector:
    def __init__(self, scene):
        self.scene = scene
        self.events = {}  # key -> event
        self.cell = max(12, scene.size[0] // 48)
        self.occupancy = {"ped": {}, "veh": {}}  # cell -> {id: (last_t, velocity)}
        self.persistence = {}  # key -> (count, last_t)
        self.blocked_since = {}

    def add(self, key, t, category, level, kind, point, objects, explanation, basis, metric=None):
        approach = self.scene.location(point)
        event = self.events.get(key)
        if event is None:
            event = self.events[key] = {
                "id": len(self.events) + 1, "t": round(t, 2), "end_t": round(t, 2), "category": category,
                "level": level, "kind": kind, "approach": approach, "objects": objects,
                "explanation": explanation, "basis": basis, "metric": metric,
                "point": [round(point[0] / self.scene.size[0], 4), round(point[1] / self.scene.size[1], 4)],
            }
        else:
            event["end_t"] = round(t, 2)
            if LEVELS.index(level) > LEVELS.index(event["level"]):
                event.update(level=level, explanation=explanation, metric=metric, t=round(t, 2),
                             approach=approach)
        return event

    def sustained(self, key, t, frames=2):
        count, last = self.persistence.get(key, (0, -9))
        count = count + 1 if t - last <= 0.6 else 1
        self.persistence[key] = (count, t)
        return count >= frames

    @staticmethod
    def _objects(*tracks):
        return [{"id": k.id, "type": "pedestrian" if k.cls == "person" else k.cls} for k in tracks]

    def update(self, t, pedestrians, vehicles):
        scene = self.scene
        self._blocked(t, pedestrians, vehicles)
        for ped in pedestrians:
            crossing = scene.crossing_at(ped.foot)
            on_road = crossing is not None or scene.on_road(ped.foot)
            if not on_road:
                continue
            height = max(10.0, ped.box[3] - ped.box[1])
            nearby = []
            for veh in vehicles:
                offset = np.array(veh.foot) - np.array(ped.foot)
                distance = float(np.linalg.norm(offset))
                if overlap_distance(ped, veh) < 1.5 * height:
                    nearby.append((veh, offset))
                if veh.state not in ("moving", "slow"):
                    continue
                pair = (ped.id, veh.id)
                relative = veh.velocity - ped.velocity
                closing = float(offset @ relative) < 0
                if veh.state == "moving" and closing and overlap_distance(ped, veh) < 1.5 * height \
                        and self.sustained(("near", pair), t):
                    self.add(("exposed", pair), t, "Pedestrian exposed to moving vehicle", "Low", "pedestrian",
                             ped.foot, self._objects(ped, veh),
                             "A moving vehicle was closing on a pedestrian on the road, near in the image. "
                             "Image closeness is not a measured distance.", "estimated")
                # Where will the vehicle's ground point be in the next 1.5 s?
                ahead = [np.array(veh.foot) + veh.velocity * s for s in (0.5, 1.0, 1.5)]
                if veh.state == "moving" and crossing is not None and not inside(crossing.poly, veh.foot) \
                        and any(inside(crossing.poly, p) for p in ahead) \
                        and distance < np.linalg.norm(veh.velocity) * 2 and closing \
                        and self.sustained(("approach", veh.id, crossing.id), t):
                    self.add(("approach", veh.id, crossing.id), t, "Vehicle approaching occupied crossing",
                             "Medium", "vehicle", ped.foot, self._objects(ped, veh),
                             f"Vehicle {veh.id} was heading into crossing {crossing.id} while pedestrian "
                             f"{ped.id} was on it (straight-line projection, 1.5 s).", "estimated")
                if crossing is None and veh.state == "moving" \
                        and any(np.linalg.norm(p - np.array(ped.foot)) < 0.7 * height for p in ahead) \
                        and crossing_paths(ped.velocity, veh.velocity) and self.sustained(("path", pair), t):
                    self.add(("path", pair), t, "Pedestrian entering vehicle path", "Medium", "pedestrian",
                             ped.foot, self._objects(ped, veh),
                             "Projected paths of a moving pedestrian and vehicle intersect within 1.5 s, "
                             "outside a marked crossing.", "estimated")
                self._ttc(t, ped, veh)
                self._braking(t, ped, veh)
            self._between(t, ped, nearby)
        self._pet(t, pedestrians, vehicles)

    def _blocked(self, t, pedestrians, vehicles):
        current = set()
        for crossing in self.scene.crossings:
            for veh in vehicles:
                if veh.state != "stopped" or overlap(crossing.poly, veh.box) < 0.25:
                    continue
                key = (crossing.id, veh.id)
                current.add(key)
                since = self.blocked_since.setdefault(key, t)
                if t - since >= 3:
                    people = any(inside(crossing.poly, p.foot) for p in pedestrians) \
                        or any(self.scene.waiting_at(p.foot) for p in pedestrians)
                    self.add(("blocked", key), t, "Blocked pedestrian crossing", "Medium" if people else "Low",
                             "vehicle", veh.foot, self._objects(veh),
                             f"A {veh.cls.replace('_', ' ')} stayed stopped on crossing {crossing.id} for "
                             f"{t - since:.0f} s" + (" while pedestrians were present." if people else "."),
                             "observed", {"blocked_s": round(t - since, 1)})
        self.blocked_since = {k: v for k, v in self.blocked_since.items() if k in current}
        self.currently_blocked = len({k[0] for k, v in self.blocked_since.items() if t - v >= 3})

    def _between(self, t, ped, nearby):
        for i, (a, da) in enumerate(nearby):
            for b, db in nearby[i + 1:]:
                n = np.linalg.norm(da) * np.linalg.norm(db)
                if n and float(da @ db) / n < -0.7 and ped.state in ("moving", "slow") \
                        and self.sustained(("between", ped.id), t, 3):
                    moving = "moving" in (a.state, b.state)
                    self.add(("between", ped.id), t, "Pedestrian crossing between vehicles",
                             "Medium" if moving else "Low", "pedestrian", ped.foot, self._objects(ped, a, b),
                             "A walking pedestrian had vehicles close on opposite sides in the image"
                             + (", at least one moving." if moving else "."), "estimated")
                    return

    def _ttc(self, t, ped, veh):
        if ped.ground_velocity is None or veh.ground_velocity is None:
            return
        ttc = time_to_collision(ped.ground, ped.ground_velocity, veh.ground, veh.ground_velocity)
        if ttc is None or not self.sustained(("ttc", ped.id, veh.id), t):
            return
        kmh = float(np.linalg.norm(veh.ground_velocity)) * 3.6
        level = "Critical" if ttc < 1.0 and kmh >= 15 else "High" if ttc < 1.5 else "Medium"
        self.add(("conflict", ped.id, veh.id), t, "Collision-course conflict (TTC)", level, "pedestrian", ped.foot,
                 self._objects(ped, veh),
                 f"Estimated time to collision {ttc:.1f} s with the vehicle at about {kmh:.0f} km/h, "
                 "if both had kept their course.", "estimated",
                 {"ttc_s": round(ttc, 2), "speed_kmh": round(kmh, 1)})

    def _braking(self, t, ped, veh):
        log = veh.speed_log
        if len(log) < 3 or log[-1][0] - log[0][0] < 0.6:
            return
        decel = (log[0][1] - log[-1][1]) / (log[-1][0] - log[0][0])
        if 3.5 <= decel <= 10 and np.linalg.norm(veh.ground - ped.ground) < 10 \
                and self.sustained(("brake", ped.id, veh.id), t):
            self.add(("brake", ped.id, veh.id), t, "Possible hard braking near pedestrian", "Medium", "vehicle",
                     ped.foot, self._objects(ped, veh),
                     f"Estimated deceleration {decel:.1f} m/s² within 10 m of a pedestrian.", "estimated",
                     {"deceleration_mps2": round(decel, 1)})

    def _cells(self, points):
        return {(int(x // self.cell), int(y // self.cell)) for x, y in points}

    def _pet(self, t, pedestrians, vehicles):
        """Post-encroachment time: gap between one user leaving a spot and the other arriving."""
        current = {"ped": {}, "veh": {}}
        for kind, tracks in (("ped", pedestrians), ("veh", vehicles)):
            for track in tracks:
                points = [track.foot] if kind == "ped" else footprint_points(track.box, 0.25, 7, 3)
                for cell in self._cells(points):
                    centre = ((cell[0] + 0.5) * self.cell, (cell[1] + 0.5) * self.cell)
                    if self.scene.on_road(centre) or self.scene.crossing_at(centre):
                        current[kind].setdefault(cell, []).append(track)
        for arriving, other in (("ped", "veh"), ("veh", "ped")):
            for cell, tracks in current[arriving].items():
                for track in tracks:
                    # Only the moment of first arrival counts.
                    if track.id in self.occupancy[arriving].get(cell, {}):
                        continue
                    for other_id, (last_t, velocity, speed_state) in self.occupancy[other].get(cell, {}).items():
                        pet = t - last_t
                        if not 0 < pet <= PET_LIMIT_S or any(o.id == other_id for o in current[other].get(cell, [])):
                            continue
                        vehicle_state = speed_state if other == "veh" else track.state
                        if vehicle_state != "moving" or not crossing_paths(velocity, track.velocity):
                            continue
                        ped_id, veh_id = (track.id, other_id) if arriving == "ped" else (other_id, track.id)
                        level = "High" if pet < 1.0 else "Medium" if pet < 2.0 else "Low"
                        key = ("conflict_pet", ped_id, veh_id)
                        old = self.events.get(key)
                        if old and old["metric"]["pet_s"] <= pet:
                            continue
                        veh_cls = self.scene.tracks[veh_id].cls
                        point = ((cell[0] + 0.5) * self.cell, (cell[1] + 0.5) * self.cell)
                        event = self.add(key, t, "Crossing paths with short gap (PET)", level, "pedestrian", point,
                                         [{"id": ped_id, "type": "pedestrian"}, {"id": veh_id, "type": veh_cls}],
                                         "", "estimated", {"pet_s": round(pet, 2)})
                        event.update(metric={"pet_s": round(pet, 2)}, level=level, explanation=(
                            f"The pedestrian and vehicle used the same spot about {pet:.1f} s apart on crossing "
                            "paths. Estimated from image positions, so perspective can distort it."))
        # Remember occupancy, forgetting anything too old to matter.
        for kind in ("ped", "veh"):
            for cell, tracks in current[kind].items():
                store = self.occupancy[kind].setdefault(cell, {})
                for track in tracks:
                    store[track.id] = (t, track.velocity.copy(), track.state)
            for cell in list(self.occupancy[kind]):
                store = {i: v for i, v in self.occupancy[kind][cell].items() if t - v[0] <= PET_LIMIT_S}
                if store:
                    self.occupancy[kind][cell] = store
                else:
                    del self.occupancy[kind][cell]


def overlap_distance(a, b):
    """Gap in pixels between the lower edges of two boxes (0 when they overlap)."""
    dx = max(0.0, max(a.box[0], b.box[0]) - min(a.box[2], b.box[2]))
    dy = abs(a.box[3] - b.box[3])
    return float(np.hypot(dx, dy))
