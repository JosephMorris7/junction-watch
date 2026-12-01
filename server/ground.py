"""Places what one camera saw onto a flat ground plane, for the 3D view.

Everything here is an estimate. The camera's horizon and height are worked out from how tall vehicles and people
look at different places in the picture, and the lens angle is assumed. Positions are good enough to show where
things are in relation to each other. They are not survey measurements and nothing else in the system uses them.
"""
from collections import Counter

import cv2
import numpy as np

# Typical height of the box a detector draws, in metres. Vehicles seen from above look taller than they are,
# because the roof and bonnet are in the box too.
BOX_HEIGHT = {"person": 1.7, "car": 2.3, "truck": 3.8, "bus": 4.0, "motorcycle": 1.7, "bicycle": 1.7,
              "auto_rickshaw": 2.2}
# Length and width in metres.
SIZE = {"car": (4.4, 1.8), "truck": (7.0, 2.5), "bus": (11.0, 2.6), "motorcycle": (2.0, 0.8),
        "bicycle": (1.8, 0.6), "auto_rickshaw": (2.7, 1.4), "person": (0.0, 0.0)}
LENS_DEG = 65.0  # assumed horizontal field of view of a typical CCTV camera
FAR_M = 120.0  # nothing further than this is placed
WAITING, ALERT = 1, 2


class Camera:
    """Pinhole camera `height` metres above flat ground. x is metres to the right, z metres ahead."""

    def __init__(self, size, horizon, height, basis="estimated"):
        self.size, self.horizon, self.height, self.basis = size, float(horizon), float(height), basis
        self.f = size[0] / 2 / np.tan(np.radians(LENS_DEG / 2))
        self.pitch = float(np.arctan((size[1] / 2 - self.horizon) / self.f))
        # The highest picture row that still lands within FAR_M.
        c, s = np.cos(self.pitch), np.sin(self.pitch)
        slope = (self.height * c - FAR_M * s) / (self.height * s + FAR_M * c)
        self.far_row = float(size[1] / 2 + slope * self.f)

    def ground(self, u, v):
        """Ground position under a picture point. Points above the far limit are pulled down to it."""
        c, s = np.cos(self.pitch), np.sin(self.pitch)
        dx = (u - self.size[0] / 2) / self.f
        dy = (max(v, self.far_row) - self.size[1] / 2) / self.f
        scale = self.height / (dy * c + s)
        return float(scale * dx), float(scale * (c - dy * s))

    def picture(self, x, z):
        c, s = np.cos(self.pitch), np.sin(self.pitch)
        forward = z * c + self.height * s
        down = -z * s + self.height * c
        return float(self.size[0] / 2 + self.f * x / forward), float(self.size[1] / 2 + self.f * down / forward)

    def describe(self):
        return {"f": round(float(self.f), 2), "horizon": round(self.horizon, 1), "height_m": round(self.height, 2),
                "pitch": round(self.pitch, 5), "far_row": round(self.far_row, 2), "size": list(self.size),
                "basis": self.basis}


def estimate_camera(frames, size):
    """frames: [(t, [(id, class, box)])]. Objects look shorter the closer they are to the horizon."""
    width, height = size
    seen = {}
    for _, detections in frames:
        for track_id, cls, (x1, y1, x2, y2) in detections:
            if cls not in BOX_HEIGHT or x1 < 3 or y1 < 3 or x2 > width - 3 or y2 > height - 3 or y2 - y1 < 10:
                continue  # cut-off and tiny boxes do not show the true size
            # One sample per object per band of the picture, so a parked car cannot outvote everything else.
            seen.setdefault((track_id, cls, int(y2 * 30 / height)), []).append((y2, y2 - y1))
    classes = {}
    for (_, cls, _), values in seen.items():
        classes.setdefault(cls, []).append(np.median(values, axis=0))
    classes = {c: np.array(v) for c, v in classes.items() if len(v) >= 8}
    assumed = Camera(size, 0.2 * height, 8.0, "assumed")
    if not classes:
        return assumed
    rows = np.concatenate([v[:, 0] for v in classes.values()])
    if len(rows) < 30 or np.percentile(rows, 95) - np.percentile(rows, 5) < 0.15 * height:
        return assumed

    def fit(horizon):
        loss, ratios = 0.0, {}
        for cls, v in classes.items():
            r = v[:, 1] / (v[:, 0] - horizon)
            ratios[cls] = float(np.median(r))
            loss += float(np.minimum(np.abs(np.log(r / ratios[cls])), 1).sum())
        return loss, ratios

    highest = float(np.percentile(rows, 0.5)) - 0.03 * height
    candidates = np.linspace(-height, highest, 300)
    horizon = float(min(candidates, key=lambda h: fit(h)[0]))
    ratios = fit(horizon)[1]
    # People are the most reliable ruler: they stand upright and differ little in height.
    weights = {c: len(v) * (4 if c == "person" else 1) for c, v in classes.items()}
    metres = sum(weights[c] * BOX_HEIGHT[c] / ratios[c] for c in classes) / sum(weights.values())
    return Camera(size, horizon, float(np.clip(metres, 3.0, 30.0)))


def _smooth(points, fps):
    """Average over about a second, longer for distant objects: there one picture row covers metres of road."""
    out = []
    for i, (_, z) in enumerate(points):
        reach = max(1, round(fps / 2 * min(4.0, max(1.0, z / 30))))
        reach = min(reach, i, len(points) - 1 - i)  # even on both sides, so ends are not dragged backwards
        out.append(points[i - reach:i + reach + 1].mean(axis=0))
    return np.array(out)


def _path(camera, times, seen, fps):
    """Smoothed ground positions of one object, with short gaps filled in. seen: {frame: (box, flags)}."""
    known = sorted(seen)
    runs, start = [], 0
    for i in range(1, len(known) + 1):
        if i == len(known) or times[known[i]] - times[known[i - 1]] > 1.0:
            runs.append(known[start:i])
            start = i
    for run in runs:
        frames = np.arange(run[0], run[-1] + 1)
        feet = np.array([camera.ground((seen[i][0][0] + seen[i][0][2]) / 2, seen[i][0][3]) for i in run])
        points = np.column_stack([np.interp(frames, run, feet[:, 0]), np.interp(frames, run, feet[:, 1])])
        flags = [seen[i][1] if i in seen else 0 for i in frames]
        for j in range(1, len(flags)):
            if frames[j] not in seen:
                flags[j] = flags[j - 1]
        yield frames, _smooth(points, fps), flags


def _headings(points, fps):
    """Direction of travel in radians (0 = away from the camera). None while the direction is not known."""
    reach = max(1, round(fps))
    out, current = [], None
    for i, (_, z) in enumerate(points):
        move = points[min(len(points) - 1, i + reach)] - points[max(0, i - reach)]
        if np.linalg.norm(move) > max(1.5, 0.05 * z):  # distant positions wobble more
            current = float(np.arctan2(move[0], move[1]))
        out.append(current)
    first = next((h for h in out if h is not None), None)
    return [first if h is None else h for h in out]


def _clip(shape, outline):
    """The part of a shape inside a convex outline (Sutherland-Hodgman)."""
    middle = outline.mean(axis=0)
    for a, b in zip(outline, np.roll(outline, -1, axis=0)):
        normal = np.array([a[1] - b[1], b[0] - a[0]])
        if np.dot(middle - a, normal) < 0:
            normal = -normal
        kept = []
        for p, q in zip(shape, shape[1:] + shape[:1]):
            dp, dq = np.dot(p - a, normal), np.dot(q - a, normal)
            if dp >= 0:
                kept.append(p)
            if (dp >= 0) != (dq >= 0):
                kept.append(p + (q - p) * dp / (dp - dq))
        shape = kept
        if not shape:
            break
    return shape


def _stripes(corners, gap=0.6):
    """Zebra stripes filling a crossing outline."""
    corners = cv2.convexHull(np.array(corners, np.float32)).reshape(-1, 2)
    centre, (a, b), angle = cv2.minAreaRect(corners)
    if a < b:
        a, b, angle = b, a, angle + 90
    along = np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))])
    across = np.array([-along[1], along[0]])
    out = []
    for offset in np.arange(-a / 2, a / 2, 2 * gap):
        bar = [np.array(centre) + along * u + across * v for u, v in
               ((offset, -b / 2), (offset + gap, -b / 2), (offset + gap, b / 2), (offset, b / 2))]
        cut = _clip(bar, corners)
        if len(cut) > 2 and cv2.contourArea(np.array(cut, np.float32)) > 0.05:
            out.append(_round(cut))
    return out


def _round(points):
    return [[round(float(x), 2), round(float(z), 2)] for x, z in points]


def _outline(camera, polygon):
    """A zone drawn on the picture, laid on the ground. Edges are subdivided so they follow the far limit."""
    pixels = np.array(polygon, float) * camera.size
    dense = []
    for a, b in zip(pixels, np.roll(pixels, -1, axis=0)):
        dense += [a + (b - a) * k / 8 for k in range(8)]
    return _round([camera.ground(u, v) for u, v in dense])


def _road_surface(paths, areas=(), cell=0.5):
    """Ground that vehicles drove over, joined with the marked road areas and crossings, as outlines."""
    points = [p for _, p in paths] + [np.array(a) for a in areas]
    if not points:
        return []
    every = np.concatenate(points)
    low = every.min(axis=0) - 6
    shape = np.ceil((every.max(axis=0) + 6 - low) / cell).astype(int)
    mask = np.zeros((shape[1], shape[0]), np.uint8)
    for kind, path in paths:
        width = SIZE.get(kind, SIZE["car"])[1] + 2.0
        cv2.polylines(mask, [((path - low) / cell).astype(np.int32)], False, 255, int(width / cell))
    for area in areas:
        cv2.fillPoly(mask, [((np.array(area) - low) / cell).astype(np.int32)], 255)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(5 / cell) | 1,) * 2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    found, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    shapes = []
    for i, contour in enumerate(found):
        if tree[0][i][3] >= 0 or cv2.contourArea(contour) * cell * cell < 12:
            continue  # holes are listed with their outer shape
        ring = lambda c: _round(cv2.approxPolyDP(c, 0.8, True).reshape(-1, 2) * cell + low)
        holes = [ring(h) for j, h in enumerate(found)
                 if tree[0][j][3] == i and cv2.contourArea(h) * cell * cell > 15]
        shapes.append({"outline": ring(contour), "holes": [h for h in holes if len(h) > 2]})
    return shapes


def build_scene(history, size, fps, config, origin, parked):
    """history: [(t, detections, alert ids, waiting ids)] for every analysed frame."""
    camera = estimate_camera([(t, d) for t, d, _, _ in history], size)
    times = [t for t, _, _, _ in history]
    objects, classes = {}, {}
    for frame, (_, detections, alerts, waiting) in enumerate(history):
        for track_id, cls, box in detections:
            flags = (WAITING if track_id in waiting else 0) | (ALERT if track_id in alerts else 0)
            objects.setdefault(track_id, {})[frame] = (box, flags)
            classes.setdefault(track_id, Counter())[cls] += 1

    minimum = max(3, int(fps * 0.5))  # same rule as the report: ignore flickers
    tracks, driven = [], []
    for track_id, seen in objects.items():
        kind = classes[track_id].most_common(1)[0][0]
        if len(seen) < minimum or kind not in SIZE:
            continue
        rows = []
        for frames, points, flags in _path(camera, times, seen, fps):
            if track_id in parked:
                points = np.tile(np.median(points, axis=0), (len(points), 1))  # it did not move; neither should this
            headings = _headings(points, fps)
            if kind != "person" and track_id not in parked and np.ptp(points, axis=0).max() > 3:
                driven.append((kind, points[points[:, 1] < FAR_M * 0.9]))
            rows += [[int(f), p, h, g] for f, p, h, g in zip(frames, points, headings, flags)]
        tracks.append((track_id, kind, rows))

    # Vehicles that never moved line up with whatever drove nearest to them.
    moving = [(p, r[2]) for _, kind, rows in tracks if kind != "person" for r in rows[::3]
              if r[2] is not None for p in [r[1]]]
    where = np.array([p for p, _ in moving]) if moving else None

    out = []
    for track_id, kind, rows in tracks:
        if kind != "person" and rows and rows[0][2] is None and all(r[2] is None for r in rows):
            heading = 0.0
            if where is not None:
                heading = moving[int(np.argmin(np.linalg.norm(where - rows[0][1], axis=1)))][1]
            for r in rows:
                r[2] = heading
        length, width = SIZE[kind]
        placed, heading = [], 0.0
        for frame, (x, z), h, flags in rows:
            heading = h if h is not None else heading
            # The bottom of the box is the side nearest the camera. Step back to the middle of the object.
            distance = np.hypot(x, z) or 1.0
            angle = heading - np.arctan2(x, z)
            back = abs(np.cos(angle)) * length / 2 + abs(np.sin(angle)) * width / 2
            x, z = x + x / distance * back, z + z / distance * back
            if z <= FAR_M:
                placed.append([frame, round(float(x), 2), round(float(z), 2), round(float(heading), 3), flags])
        if placed:
            out.append({"id": int(track_id), "kind": kind, "parked": track_id in parked,
                        "road": origin[track_id][0] if track_id in origin and track_id not in parked else None,
                        "frames": placed})

    roads = []
    for a in config.approaches:
        area = a.region or a.queue
        if area is None:
            continue
        label = a.label_at or np.mean(area, axis=0)
        roads.append({"id": a.id, "name": a.name or f"Road {a.id}", "area": _outline(camera, area),
                      "label": _round([camera.ground(label[0] * size[0], label[1] * size[1])])[0],
                      "stop_line": None if not a.stop_line else
                      _round([camera.ground(u * size[0], v * size[1]) for u, v in a.stop_line])})
    outlines = [_outline(camera, z.polygon) for z in config.crossings]
    crossings = [_stripes(o) for o in outlines]
    junction = []
    if len(outlines) > 1:  # the space enclosed by the crossings is the middle of the junction
        corners = np.array([p for o in outlines for p in o], np.float32)
        junction = [cv2.convexHull(corners).reshape(-1, 2).tolist()]
    surface = _road_surface([(k, p) for k, p in driven if len(p) > 1],
                            [r["area"] for r in roads] + outlines + junction)
    return {"camera": camera.describe(), "times": [round(t, 3) for t in times], "objects": out, "roads": roads,
            "surface": surface, "crossings": crossings,
            "waiting_areas": [_outline(camera, z.polygon) for z in config.waiting_zones]}


def background(frames):
    """The empty junction: the middle value of frames spread over the clip, so moving traffic drops out."""
    return np.median(np.stack(frames), axis=0).astype(np.uint8) if frames else None
