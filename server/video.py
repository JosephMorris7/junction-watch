"""ffmpeg helpers and frame drawing."""
import shutil
import subprocess

import cv2
import numpy as np


def ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg  # bundled binary, so no system install is needed

    return imageio_ffmpeg.get_ffmpeg_exe()


def probe(path):
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError("That file is not a readable video.")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        info = {"width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                "fps": round(fps, 3) if 0 < fps <= 240 else None,
                "duration_s": round(frames / fps, 2) if 0 < fps <= 240 and frames > 0 else None}
        if not cap.read()[0] or info["width"] < 16:
            raise ValueError("That file is not a readable video.")
        return info
    finally:
        cap.release()


def run(args):
    result = subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-nostdin", *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("Video conversion failed: " + result.stderr.strip()[-300:])


H264 = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]


def make_proxy(source, target, fps):
    """Constant frame rate H.264 copy (max 1280 wide): plays in browsers and keeps timestamps consistent."""
    rate = min(30, max(1, fps or 25))
    run(["-i", str(source), "-an", "-sn", "-vf", "scale='trunc(min(1280,iw)/2)*2':-2", "-r", f"{rate:.3f}",
         *H264, "-crf", "23", str(target)])


class Encoder:
    """Pipes BGR frames straight into ffmpeg."""

    def __init__(self, path, size, fps):
        self.process = subprocess.Popen(
            [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s",
             f"{size[0]}x{size[1]}", "-r", f"{fps:.5f}", "-i", "-", *H264, "-crf", "25", str(path)],
            stdin=subprocess.PIPE)

    def write(self, frame):
        self.process.stdin.write(frame.tobytes())

    def close(self):
        self.process.stdin.close()
        if self.process.wait():
            raise RuntimeError("Could not encode the processed video.")

    def abort(self):
        self.process.kill()
        self.process.wait()


def cut_clip(source, target, start, length):
    run(["-ss", f"{start:.2f}", "-i", str(source), "-t", f"{length:.2f}", *H264, "-crf", "26", str(target)])


def blur_heads(frame, boxes):
    """Pixelate the top of each person box. Approximate, not guaranteed anonymisation."""
    h, w = frame.shape[:2]
    for x1, y1, x2, y2 in boxes:
        x1, x2 = max(0, int(x1)), min(w, int(x2))
        y1, y2 = max(0, int(y1)), min(h, int(y1 + 0.25 * (y2 - y1)) + 1)
        if x2 - x1 > 1 and y2 - y1 > 1:
            small = cv2.resize(frame[y1:y2, x1:x2], (4, 4), interpolation=cv2.INTER_AREA)
            frame[y1:y2, x1:x2] = cv2.resize(small, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST)


def text(frame, label, point, colour, scale=0.45):
    origin = (int(point[0]), max(12, int(point[1])))
    cv2.putText(frame, label, origin, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(frame, label, origin, cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 1, cv2.LINE_AA)


# Blue, pink, violet, cyan: the same as on screen, and never the red, amber or green of a signal.
ROAD_COLOURS = {"A": (214, 120, 42), "B": (129, 81, 213), "C": (167, 58, 74), "D": (178, 145, 8)}
PERSON = (0, 200, 255)
DANGER = (30, 30, 225)


def tag(frame, label, centre, colour, ink=(255, 255, 255), scale=0.55):
    """A filled name plate, kept inside the picture."""
    (w, h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x = int(np.clip(centre[0] - w / 2, 6, max(6, frame.shape[1] - w - 6)))
    y = int(np.clip(centre[1] + h / 2, h + 8, frame.shape[0] - 8))
    cv2.rectangle(frame, (x - 6, y - h - 6), (x + w + 6, y + 6), colour, -1)
    cv2.putText(frame, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, ink, 1, cv2.LINE_AA)


def annotate(frame, analyzer, detections, alert_ids, parked=()):
    """Deliberately sparse: coloured boxes, road names and crossings. Numbers live on the dashboard."""
    scale = max(0.5, frame.shape[1] / 1500)
    for z in analyzer.crossings:
        cv2.polylines(frame, [z.poly.astype(np.int32)], True, (255, 255, 255), 1, cv2.LINE_AA)
    for track_id, cls, box in detections:
        x1, y1, x2, y2 = (int(v) for v in box)
        if track_id in alert_ids:
            cv2.rectangle(frame, (x1, y1), (x2, y2), DANGER, 3)
            tag(frame, "CHECK", ((x1 + x2) / 2, y1 - 12), DANGER, scale=scale)
        elif cls == "person":
            cv2.rectangle(frame, (x1, y1), (x2, y2), PERSON, 2)
            tag(frame, "person", ((x1 + x2) / 2, y1 - 11), PERSON, (0, 0, 0), scale * 0.8)
        else:  # vehicles take the colour of the road they came from
            road = analyzer.origin.get(track_id)
            colour = ROAD_COLOURS[road[0]] if road and track_id not in parked else (215, 215, 215)
            cv2.rectangle(frame, (x1, y1), (x2, y2), colour, 2 if road else 1)
    for a in analyzer.approaches:
        tag(frame, a.name or f"Road {a.id}", a.label, ROAD_COLOURS[a.id], scale=scale * 1.15)
