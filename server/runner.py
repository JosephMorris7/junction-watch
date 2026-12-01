"""Runs one analysis job with pause, resume and cancel."""
import json
import threading
import time
from collections import defaultdict

import cv2
import numpy as np

from . import ambulance, autozones, cameras, ground, video
from .analysis import JunctionAnalyzer
from .detector import Detector
from .risk import LEVELS
from .schemas import JunctionConfig, Settings

MAX_CLIPS = 80


class Cancelled(Exception):
    pass


class Control:
    def __init__(self):
        self.cancel = threading.Event()
        self.pause = threading.Event()

    def checkpoint(self, on_pause=None, on_resume=None):
        if self.pause.is_set() and not self.cancel.is_set():
            if on_pause:
                on_pause()
            while self.pause.is_set() and not self.cancel.is_set():
                time.sleep(0.2)
            if on_resume and not self.cancel.is_set():
                on_resume()
        if self.cancel.is_set():
            raise Cancelled()


def sampled_frames(source, stride):
    """Yields (frame index, frame) for every analysed frame."""
    cap = cv2.VideoCapture(str(source))
    index = 0
    try:
        while cap.grab():
            current, index = index, index + 1
            if current % stride == 0:
                ok, frame = cap.retrieve()
                if ok:
                    yield current, frame
    finally:
        cap.release()


def publish_live(folder, frame, detections, t):
    """A picture and counts the dashboard can watch while detection is still running."""
    view = frame.copy()
    for _, cls, box in detections:
        x1, y1, x2, y2 = (int(v) for v in box)
        colour = video.PERSON if cls == "person" else video.ROAD_COLOURS["A"]
        cv2.rectangle(view, (x1, y1), (x2, y2), colour, 2)
        video.text(view, cls.replace("_", " "), (x1, y1 - 4), colour, 0.4)
    counts = defaultdict(int)
    for _, cls, _ in detections:
        counts[cls] += 1
    try:
        cv2.imwrite(str(folder / "live.tmp.jpg"), view)
        (folder / "live.tmp.jpg").replace(folder / "live.jpg")
        (folder / "live.tmp.json").write_text(json.dumps({"t": round(t, 1), "counts": counts}))
        (folder / "live.tmp.json").replace(folder / "live.json")
    except OSError:
        pass  # being read at this moment; the next update replaces it


def process(source, folder, config_data, settings_data, control, update, model_path, vehicle_model_path=None,
            camera_folders=()):
    """source: constant-frame-rate proxy video. config_data None means set up automatically."""
    settings = Settings.model_validate(settings_data)
    folder.mkdir(parents=True, exist_ok=True)
    checkpoint = lambda: control.checkpoint(lambda: update(state="paused"), lambda: update(state="running"))

    setup = {"mode": "manual", "camera": None}
    if config_data is None:
        update(stage="Checking whether this camera is known", progress=0.01)
        known = cameras.match(cameras.fingerprint(source), camera_folders)
        if known:
            setup, config_data = {"mode": "known", "camera": known[0]}, known[1]

    update(stage="Loading the detection model", progress=0.02)
    detector = Detector(model_path, vehicle_model_path, settings.image_size, settings.confidence)
    cap = cv2.VideoCapture(str(source))
    source_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    cap.release()
    stride = max(1, round(source_fps / settings.analysis_fps))
    fps = source_fps / stride
    started = time.time()

    # Pass 1: detect and track.
    detected = []  # (frame index, detections, person boxes)
    for index, frame in sampled_frames(source, stride):
        checkpoint()
        detections, people = detector(frame)
        detected.append((index, detections, people))
        if len(detected) % max(1, round(fps / 2)) == 1 or fps < 2:
            video.blur_heads(frame, people)
            publish_live(folder, frame, detections, index / source_fps)
            done = min(1.0, (index + 1) / max(total, 1))
            remaining = (time.time() - started) * (1 - done) / max(done, 0.01)
            update(stage="Detecting vehicles and people", progress=round(0.03 + 0.72 * done, 3),
                   eta_s=round(remaining * 1.2))
    if not detected:
        raise ValueError("No frames could be read from the video.")

    hints, parked = {}, set()
    if config_data is None:
        update(stage="Working out the junction from vehicle movement", progress=0.76)
        frames = [(i / source_fps, d) for i, d, _ in detected]
        config_data, hints, parked = autozones.learn(frames, size)
        setup["mode"] = "auto" if config_data["approaches"] else "detection"
        if setup["mode"] == "detection":
            parked = set()  # counting only: every vehicle in the picture counts
    config = JunctionConfig.model_validate(config_data)

    # Pass 2: measure and draw.
    analyzer = JunctionAnalyzer(config, size, settings, hints)
    heat = np.zeros((size[1], size[0]), np.float32)
    spotter = ambulance.load()
    encoder = video.Encoder(folder / "processed.mp4", size, fps)
    background, t, position = None, 0.0, 0
    history, stills, every = [], [], max(1, len(detected) // 40)
    try:
        for index, frame in sampled_frames(source, stride):
            checkpoint()
            if position >= len(detected):
                break
            _, found, people = detected[position]
            position += 1
            t = index / source_fps
            video.blur_heads(frame, people)
            if background is None:
                background = frame.copy()
            detections = [d for d in found if d[0] not in parked]
            alerts = analyzer.update(t, detections)
            if spotter:
                spotter.update(t, frame, detections)  # before anything is drawn on the picture
            for _, cls, box in found:
                if cls == "person":
                    x, y = int((box[0] + box[2]) / 2), int(box[3])
                    if 0 <= x < size[0] and 0 <= y < size[1]:
                        heat[y, x] += 1 / fps
            if (position - 1) % every == 0:
                stills.append(frame.copy())  # taken before anything is drawn on it
            waiting = {i for i, q in analyzer.queue_state.items() if q["last"] == t and q["counted"]}
            history.append((t, found, alerts, waiting))
            video.annotate(frame, analyzer, found, alerts, parked)
            encoder.write(frame)
            if position % 10 == 0:
                update(stage="Measuring traffic and safety", progress=round(0.77 + 0.11 * position / len(detected), 3),
                       eta_s=None)
        encoder.close()
    except BaseException:
        encoder.abort()
        raise

    duration = t + 1 / fps
    result = analyzer.report(duration, fps)
    if parked:
        seen = {i: c for _, d, _ in detected for i, c, _ in d if i in parked}
        result["dependencies"].insert(0, f"{len(seen)} vehicle(s) that stayed in one place were treated as parked "
                                         "and left out of counts and queues.")
    if setup["mode"] == "auto":
        result["dependencies"].insert(0, "Approach areas were estimated from vehicle movement. They are not surveyed "
                                         "lanes. Crossings, stop lines and waiting areas were not identified, and "
                                         "each approach is treated as conflicting with the others.")
    result["setup"] = setup
    result["ambulance_check"] = "ran" if spotter else "unavailable"
    result["ambulances"] = []
    if spotter:
        (folder / "ambulance").mkdir(exist_ok=True)
        for found in spotter.tally.sightings(lambda i: analyzer.origin.get(i, (None,))[0]):
            cv2.imwrite(str(folder / "ambulance" / f"{found['id']}.jpg"), found.pop("picture"))
            result["ambulances"].append({**found, "image": f"ambulance/{found['id']}.jpg"})
    result["config"] = config.model_dump()
    result["meta"] = {"analysis_fps": round(fps, 2), "frame_size": size, "detector_classes": detector.classes,
                      "auto_rickshaw_supported": "auto_rickshaw" in detector.classes,
                      "settings": settings.model_dump(), "calibrated": config.calibration is not None,
                      "processing_s": round(time.time() - started)}

    update(stage="Saving the 3D view", progress=0.88, eta_s=None)
    scene = ground.build_scene(history, size, fps, config, analyzer.origin, parked)
    (folder / "scene.json").write_text(json.dumps(scene, separators=(",", ":")), encoding="utf-8")
    cv2.imwrite(str(folder / "ground.jpg"), ground.background(stills))

    update(stage="Saving the heatmap", progress=0.885, eta_s=None)
    smooth = cv2.GaussianBlur(heat, (0, 0), 12)
    if smooth.max() > 0:
        norm = np.sqrt(smooth / smooth.max())
        colours = cv2.applyColorMap((norm * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        alpha = (norm * 0.75)[..., None]
        background = (background * (1 - alpha) + colours * alpha).astype(np.uint8)
    cv2.imwrite(str(folder / "heatmap.jpg"), background)

    evidence(folder, result["events"], duration, size, control, update)
    (folder / "config.json").write_text(json.dumps(config.model_dump(), indent=2), encoding="utf-8")
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")


def evidence(folder, events, duration, size, control, update):
    """A frame for every event and a short clip for the most severe ones."""
    target = folder / "evidence"
    target.mkdir(exist_ok=True)
    ranked = sorted(events, key=lambda e: (-LEVELS.index(e["level"]), e["t"]))
    clipped = {e["id"] for e in ranked[:MAX_CLIPS]}
    source = folder / "processed.mp4"
    cap = cv2.VideoCapture(str(source))
    try:
        for number, event in enumerate(events):
            control.checkpoint(lambda: update(state="paused"), lambda: update(state="running"))
            cap.set(cv2.CAP_PROP_POS_MSEC, event["t"] * 1000)
            ok, frame = cap.read()
            event["frame"] = f"evidence/{event['id']}.jpg" if ok else None
            if ok:
                cv2.imwrite(str(target / f"{event['id']}.jpg"), frame)
            event["clip"] = None
            if event["id"] in clipped:
                start = max(0, event["t"] - 3)
                video.cut_clip(source, target / f"{event['id']}.mp4", start, min(6, duration - start))
                event["clip"] = f"evidence/{event['id']}.mp4"
            update(stage="Cutting evidence clips", progress=round(0.89 + 0.1 * (number + 1) / len(events), 3))
    finally:
        cap.release()
