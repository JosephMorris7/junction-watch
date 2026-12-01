"""YOLO detection with ByteTrack. A second, vehicle-only model can be added for Indian classes."""
import re

CANONICAL = {
    "person": "person", "pedestrian": "person",
    "car": "car", "hatchback": "car", "sedan": "car", "suv": "car", "muv": "car", "van": "car",
    "motorcycle": "motorcycle", "motorbike": "motorcycle", "twowheeler": "motorcycle", "scooter": "motorcycle",
    "bus": "bus", "minibus": "bus",
    "truck": "truck", "lcv": "truck", "tempotraveller": "truck",
    "bicycle": "bicycle",
    "autorickshaw": "auto_rickshaw", "auto": "auto_rickshaw", "threewheeler": "auto_rickshaw",
    "rickshaw": "auto_rickshaw",
}
SECOND_MODEL_OFFSET = 10_000_000


def canonical(name):
    return CANONICAL.get(re.sub(r"[^a-z]", "", name.lower()))


def is_rider(person, two_wheelers):
    px1, py1, px2, py2 = person
    for vx1, vy1, vx2, vy2 in two_wheelers:
        width = max(0, min(px2, vx2) - max(px1, vx1))
        if width > 0.5 * (px2 - px1) and vy1 < py2 < vy2 + 0.15 * (vy2 - vy1) and py1 < vy1:
            return True
    return False


class Detector:
    def __init__(self, model_path, vehicle_model_path=None, image_size=640, confidence=0.25):
        from ultralytics import YOLO

        self.options = dict(imgsz=image_size, conf=confidence, device="cpu", verbose=False)
        self.models = []
        paths = [model_path] + ([vehicle_model_path] if vehicle_model_path else [])
        for index, path in enumerate(paths):
            model = YOLO(str(path))  # new instance per job so tracker state never leaks
            classes = {i: canonical(n) for i, n in model.names.items()}
            if len(paths) == 2:  # first model: people only; second: vehicles only
                classes = {i: c for i, c in classes.items() if c and (c == "person") == (index == 0)}
            else:
                classes = {i: c for i, c in classes.items() if c}
            if not classes:
                raise ValueError(f"Model {path} has no usable classes.")
            self.models.append((model, classes, index * SECOND_MODEL_OFFSET))

    @property
    def classes(self):
        return sorted({c for _, classes, _ in self.models for c in classes.values()})

    def __call__(self, frame):
        """Returns (tracked detections excluding riders, boxes of every person for blurring)."""
        found, people = [], []
        for model, classes, offset in self.models:
            result = model.track(frame, persist=True, tracker="bytetrack.yaml", classes=list(classes),
                                 **self.options)[0]
            boxes = result.boxes
            if boxes is None or not len(boxes):
                continue
            xyxy = boxes.xyxy.cpu().numpy()
            cls = boxes.cls.cpu().numpy().astype(int)
            ids = boxes.id.cpu().numpy().astype(int) if boxes.id is not None else [None] * len(cls)
            for box, c, track_id in zip(xyxy, cls, ids):
                name = classes[int(c)]
                if name == "person":
                    people.append(box)
                found.append((None if track_id is None else int(track_id) + offset, name, box))
        two_wheelers = [b for _, n, b in found if n in ("motorcycle", "bicycle")]
        tracked = [(i, n, b) for i, n, b in found
                   if i is not None and not (n == "person" and is_rider(b, two_wheelers))]
        return tracked, people
