"""Estimate approach regions from how vehicles actually moved. No drawing needed.

These are estimates. Marked crossings, stop lines and waiting areas cannot be learned this way,
so checks that need them are left out instead of guessed.
"""
from collections import defaultdict

import cv2
import numpy as np

from .tracks import VEHICLES

LETTERS = "ABCD"
SAME_DIRECTION_DEG = 40


def _paths(frames):
    paths = defaultdict(list)
    classes = defaultdict(list)
    for t, detections in frames:
        for track_id, cls, box in detections:
            paths[track_id].append((t, (box[0] + box[2]) / 2, box[3], box[2] - box[0], box[3] - box[1]))
            classes[track_id].append(cls)
    return {i: np.array(p, float) for i, p in paths.items()
            if max(set(classes[i]), key=classes[i].count) in VEHICLES}


def _angle(a, b):
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b), -1, 1))))


def _entry_heading(p, box_size):
    """Direction a vehicle was travelling when first seen, so turning vehicles stay with the road they came from."""
    start = p[0, 1:3]
    away = np.linalg.norm(p[:, 1:3] - start, axis=1)
    reach = max(1.5 * box_size, 0.45 * away.max())
    k = int(np.argmax(away >= reach)) if (away >= reach).any() else len(p) - 1
    move = p[k, 1:3] - start
    length = np.linalg.norm(move)
    return move / length if length else None


def _is_parked(p, box_size, duration):
    """Never moved for a long time, or sat where first seen for most of the clip."""
    if duration <= 20:
        return False
    if np.ptp(p[:, 1:3], axis=0).max() < box_size and p[-1, 0] - p[0, 0] >= 20:
        return True
    moved = np.linalg.norm(p[:, 1:3] - p[0, 1:3], axis=1) > box_size
    still_until = p[int(np.argmax(moved)), 0] if moved.any() else p[-1, 0]
    return still_until - p[0, 0] > 0.75 * duration


def _merge_same_road(groups, diagonal):
    """Vehicles that appear at the same place heading broadly the same way share one approach."""
    merged = []
    for group in groups:
        start = np.median([p[0, 1:3] for _, p in group["tracks"]], axis=0)
        mean = group["sum"] / np.linalg.norm(group["sum"])
        for other in merged:
            if np.linalg.norm(start - other["start"]) < 0.1 * diagonal \
                    and _angle(mean, other["sum"] / np.linalg.norm(other["sum"])) < 75:
                other["sum"] = other["sum"] + group["sum"]
                other["tracks"] += group["tracks"]
                break
        else:
            merged.append({**group, "start": start})
    return merged


def _corridor(paths, size, share):
    """Outline of the road surface actually covered by the first `share` of each path."""
    mask = np.zeros((size[1], size[0]), np.uint8)
    for p in paths:
        part = p[:max(2, int(np.ceil(len(p) * share)))]
        previous = None
        for _, x, y, w, h in part:
            cv2.rectangle(mask, (int(x - 0.45 * w), int(y - 0.3 * h)), (int(x + 0.45 * w), int(y + 0.05 * h)), 255, -1)
            if previous:
                cv2.line(mask, previous[0], (int(x), int(y - 0.1 * h)), 255, max(3, int(0.6 * min(w, previous[1]))))
            previous = ((int(x), int(y - 0.1 * h)), w)
    k = max(3, int(0.012 * np.hypot(*size))) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    if cv2.contourArea(contour) < 100:
        return None
    epsilon = 3.0
    outline = cv2.approxPolyDP(contour, epsilon, True)
    while len(outline) > 60:
        epsilon *= 1.4
        outline = cv2.approxPolyDP(contour, epsilon, True)
    if len(outline) < 3:
        return None
    return [[round(float(np.clip(x / size[0], 0, 1)), 4), round(float(np.clip(y / size[1], 0, 1)), 4)]
            for x, y in outline.reshape(-1, 2)]


def _name(heading):
    dx, dy = heading
    if abs(dx) > abs(dy):
        return "Left side" if dx > 0 else "Right side"
    return "Far side" if dy > 0 else "Near side"


def learn(frames, size):
    """Returns (config dict, {track id: approach letter}, ids of parked vehicles)."""
    paths = _paths(frames)
    diagonal = float(np.hypot(*size))
    duration = frames[-1][0] - frames[0][0] if frames else 0
    moving, parked = [], set()
    for track_id, p in paths.items():
        span = p[-1, 0] - p[0, 0]
        move = p[-1, 1:3] - p[0, 1:3]
        distance = float(np.linalg.norm(move))
        box_size = float(np.median(np.sqrt(p[:, 3] * p[:, 4])))
        if _is_parked(p, box_size, duration):
            parked.add(track_id)
            continue
        heading = _entry_heading(p, box_size)
        if span >= 1.0 and distance > max(0.04 * diagonal, 1.5 * box_size) and heading is not None:
            moving.append((distance, track_id, heading, p))

    groups = []
    for distance, track_id, heading, p in sorted(moving, key=lambda m: -m[0]):
        best = None
        for group in groups:
            mean = group["sum"] / np.linalg.norm(group["sum"])
            gap = np.min(np.linalg.norm(group["points"][::3] - p[0, 1:3], axis=1))
            angle = _angle(heading, mean)
            if angle < SAME_DIRECTION_DEG and gap < 0.2 * diagonal and (best is None or angle < best[0]):
                best = (angle, group)
        if best is None:
            groups.append({"sum": heading * distance, "points": p[:, 1:3], "tracks": [(track_id, p)]})
        else:
            group = best[1]
            group["sum"] = group["sum"] + heading * distance
            group["points"] = np.vstack([group["points"], p[:, 1:3]])
            group["tracks"].append((track_id, p))

    minimum = 2 if len(moving) < 15 else 3
    groups = _merge_same_road(sorted(groups, key=lambda g: -len(g["tracks"])), diagonal)
    groups = sorted((g for g in groups if len(g["tracks"]) >= minimum), key=lambda g: -len(g["tracks"]))[:4]
    approaches, roads, members, used = [], [], {}, defaultdict(int)
    for group in groups:
        tracks = [p for _, p in group["tracks"]]
        region, road = _corridor(tracks, size, 0.6), _corridor(tracks, size, 1.0)
        if region is None:
            continue
        letter = LETTERS[len(approaches)]
        name = _name(group["sum"] / np.linalg.norm(group["sum"]))
        used[name] += 1
        entry = np.median([p[int(0.15 * (len(p) - 1)), 1:3] for p in tracks], axis=0) / size
        approaches.append({"id": letter, "name": name if used[name] == 1 else f"{name} {used[name]}", "region": region,
                           "label_at": [round(float(np.clip(v, 0, 1)), 4) for v in entry]})
        if road:
            roads.append({"id": f"R{letter}", "approach": letter, "polygon": road})
        members.update({track_id: letter for track_id, _ in group["tracks"]})
    return {"approaches": approaches, "conflict_zones": roads}, members, parked
