"""Per-object motion state derived from tracked boxes."""
from collections import Counter, deque

import cv2
import numpy as np

VEHICLES = ("car", "motorcycle", "bus", "truck", "auto_rickshaw", "bicycle")
STOPPED = 0.12  # box-sizes per second
SLOW = 0.40
MAX_GAP_S = 1.0


class Track:
    def __init__(self, track_id, t):
        self.id = track_id
        self.first_t = t
        self.last_t = t
        self.frames = 0
        self.votes = Counter()
        self.history = deque()  # (t, foot, ground or None)
        self.box = None
        self.foot = (0.0, 0.0)
        self.velocity = np.zeros(2)  # pixels per second
        self.speed = None  # box-sizes per second; None until enough history
        self.ground = None
        self.ground_velocity = None  # metres per second, only when calibrated
        self.speed_log = deque()  # (t, m/s)

    @property
    def cls(self):
        return self.votes.most_common(1)[0][0]

    @property
    def is_vehicle(self):
        return self.cls in VEHICLES

    @property
    def state(self):
        if self.speed is None:
            return "unknown"
        return "stopped" if self.speed < STOPPED else "slow" if self.speed < SLOW else "moving"

    def update(self, t, cls, box, homography):
        if self.history and t - self.history[-1][0] > MAX_GAP_S:
            self.history.clear()
            self.speed_log.clear()
        self.votes[cls] += 1
        self.frames += 1
        self.last_t = t
        self.box = [float(v) for v in box]
        self.foot = ((self.box[0] + self.box[2]) / 2, self.box[3])
        ground = None
        if homography is not None:
            ground = cv2.perspectiveTransform(np.array([[self.foot]], np.float32), homography)[0][0]
        self.ground = ground
        self.history.append((t, self.foot, ground))
        while t - self.history[0][0] > 1.2:
            self.history.popleft()
        t0, foot0, ground0 = self.history[0]
        span = t - t0
        if span < 0.45:
            self.speed, self.ground_velocity, self.velocity = None, None, np.zeros(2)
            return
        self.velocity = (np.array(self.foot) - np.array(foot0)) / span
        size = max(8.0, ((self.box[2] - self.box[0]) * (self.box[3] - self.box[1])) ** 0.5)
        self.speed = float(np.linalg.norm(self.velocity)) / size
        if ground is not None and ground0 is not None:
            self.ground_velocity = (ground - ground0) / span
            self.speed_log.append((t, float(np.linalg.norm(self.ground_velocity))))
            while t - self.speed_log[0][0] > 1.0:
                self.speed_log.popleft()
