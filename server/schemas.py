"""Validated junction configuration and processing settings. Points are fractions of the frame (0-1)."""
from itertools import combinations
from typing import List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, model_validator

Point = Tuple[float, float]
ApproachId = Literal["A", "B", "C", "D"]


def _check(points, minimum, label, exact=None):
    if points is None:
        return
    if len(points) < minimum or len(points) > 60 or (exact and len(points) != exact):
        raise ValueError(f"{label} needs {'exactly ' + str(exact) if exact else 'at least ' + str(minimum)} points")
    if any(not (0 <= x <= 1 and 0 <= y <= 1) for x, y in points):
        raise ValueError(f"{label} has points outside the frame")


class Approach(BaseModel):
    id: ApproachId
    name: str = Field("", max_length=60)
    direction: Optional[Literal["N", "E", "S", "W"]] = None
    region: Optional[List[Point]] = None
    queue: Optional[List[Point]] = None
    stop_line: Optional[List[Point]] = None
    entry: Optional[List[Point]] = None
    exit: Optional[List[Point]] = None
    label_at: Optional[Point] = None  # where the road's name is written on the video

    @model_validator(mode="after")
    def valid(self):
        for name in ("region", "queue", "entry", "exit"):
            _check(getattr(self, name), 3, f"Approach {self.id} {name}")
        _check(self.stop_line, 2, f"Approach {self.id} stop line", exact=2)
        return self


class Zone(BaseModel):
    id: str = Field(..., min_length=1, max_length=20)
    approach: Optional[ApproachId] = None
    polygon: List[Point]
    length_m: Optional[float] = Field(None, gt=0, le=100)

    @model_validator(mode="after")
    def valid(self):
        _check(self.polygon, 3, f"Zone {self.id}")
        return self


class SignalMarker(BaseModel):
    approach: ApproachId
    point: Point


class Calibration(BaseModel):
    points: List[Point]
    width_m: float = Field(..., gt=0, le=500)
    length_m: float = Field(..., gt=0, le=500)

    @model_validator(mode="after")
    def valid(self):
        _check(self.points, 4, "Calibration", exact=4)
        signs = set()
        for i in range(4):
            (ax, ay), (bx, by), (cx, cy) = (self.points[(i + k) % 4] for k in range(3))
            cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
            if abs(cross) < 1e-6:
                raise ValueError("Calibration corners must not be in a straight line")
            signs.add(cross > 0)
        if len(signs) != 1:
            raise ValueError("Click the calibration corners in order around the rectangle")
        return self


class Phase(BaseModel):
    id: str = Field(..., min_length=1, max_length=20)
    name: str = Field("", max_length=60)
    approaches: List[ApproachId] = Field(..., min_length=1)


class SignalPlan(BaseModel):
    """Vehicle phases plus one exclusive (all vehicles red) pedestrian phase.

    Every pair of approaches is treated as conflicting unless listed in compatible_pairs.
    """
    phases: List[Phase] = []
    compatible_pairs: List[Tuple[ApproachId, ApproachId]] = []
    min_green_s: float = Field(10, ge=5, le=60)
    max_green_s: float = Field(60, ge=10, le=180)
    amber_s: float = Field(4, ge=3, le=8)
    all_red_s: float = Field(2, ge=1, le=10)
    walk_s: float = Field(7, ge=4, le=40)
    walking_speed_mps: float = Field(1.0, ge=0.5, le=1.5)
    default_crossing_m: float = Field(15, ge=3, le=60)
    ped_max_wait_s: float = Field(60, ge=20, le=180)
    vehicle_max_red_s: float = Field(120, ge=40, le=300)
    headway_s: float = Field(2.0, ge=1, le=5)

    @model_validator(mode="after")
    def valid(self):
        if self.min_green_s > self.max_green_s:
            raise ValueError("Minimum green cannot exceed maximum green")
        if len({p.id for p in self.phases}) != len(self.phases):
            raise ValueError("Phase ids must be unique")
        compatible = {frozenset(p) for p in self.compatible_pairs}
        for phase in self.phases:
            for a, b in combinations(sorted(set(phase.approaches)), 2):
                if frozenset((a, b)) not in compatible:
                    raise ValueError(f"Phase '{phase.id}' puts conflicting approaches {a} and {b} on green together")
        return self


class JunctionConfig(BaseModel):
    approaches: List[Approach] = []
    crossings: List[Zone] = []
    waiting_zones: List[Zone] = []
    conflict_zones: List[Zone] = []
    signals: List[SignalMarker] = []
    calibration: Optional[Calibration] = None
    plan: SignalPlan = SignalPlan()

    @model_validator(mode="after")
    def valid(self):
        ids = [a.id for a in self.approaches]
        if len(set(ids)) != len(ids):
            raise ValueError("Each approach may appear once")
        directions = [a.direction for a in self.approaches if a.direction]
        if len(set(directions)) != len(directions):
            raise ValueError("Two approaches have the same compass direction")
        for group in (self.crossings, self.waiting_zones, self.conflict_zones):
            if len({z.id for z in group}) != len(group):
                raise ValueError("Zone ids must be unique")
        drawn = [a.id for a in self.approaches if a.region or a.queue]
        # With no approach drawn the run is detection only: no queue or signal results.
        if not self.plan.phases:  # safest default: one approach on green at a time
            self.plan.phases = [Phase(id=f"P{i}", name=f"Approach {i} only", approaches=[i]) for i in sorted(drawn)]
        covered = {a for p in self.plan.phases for a in p.approaches}
        missing = set(drawn) - covered
        if missing:
            raise ValueError(f"No signal phase serves approach {', '.join(sorted(missing))}")
        unknown = covered - set(drawn)
        if unknown:
            raise ValueError(f"A phase uses approach {', '.join(sorted(unknown))}, which has no region")
        return self


class Settings(BaseModel):
    analysis_fps: float = Field(6, ge=2, le=15)
    image_size: Literal[640, 960, 1280] = 640
    confidence: float = Field(0.25, ge=0.1, le=0.8)
    long_wait_s: float = Field(45, ge=10, le=300)


class JobRequest(BaseModel):
    video_id: str
    config: Optional[JunctionConfig] = None  # None: set up automatically
    settings: Settings = Settings()


class ConfigSave(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    config: JunctionConfig
