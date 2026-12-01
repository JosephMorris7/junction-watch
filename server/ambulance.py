"""Spot POSSIBLE ambulances so that an officer can check and decide. It never changes a signal.

Each tracked car, bus or truck is cut out of the picture a few times and compared with short descriptions
("a photo of an ambulance", "a photo of a van", ...) by a general image model (CLIP ViT-B/32, DataComp).
The model was not trained or measured for Indian ambulances. It runs on this computer.

Download the model once with:  python -m server.ambulance
"""
import hashlib
import os
import sys
import urllib.request
import warnings
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL = Path(os.getenv("AMBULANCE_MODEL_PATH", ROOT / "models" / "clip_b32_datacomp.ts"))
URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/clip_b32_datacomp.ts"
SHA256 = "ffd6ea9ca4cd53831eae55a60168eb5cf97ddbb8d53bed17d8bf063d42c1d8b1"
# One row per description; the first row is the ambulance. Made once from the same model's text half.
TEXT = ROOT / "models" / "ambulance_text.npy"

VEHICLES = ("car", "bus", "truck")
MIN_WIDTH, MIN_HEIGHT = 56, 40  # smaller cut-outs carry too little to judge
EVERY_S = 0.5  # time between looks at the same vehicle
MAX_LOOKS = 20
SURE = 0.8  # a look counts only at or above this score
NEEDED = 3  # and this many looks at one vehicle must count
SAME_VEHICLE_S = 4.0  # sightings closer than this on one road are one ambulance whose track was lost


class Tally:
    """Which vehicles to look at, and when enough looks agree. No model needed, so the rules can be tested."""

    def __init__(self):
        self.tracks = {}

    def wants(self, track_id, t, box):
        width, height = box[2] - box[0], box[3] - box[1]
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            return False
        track = self.tracks.get(track_id)
        if not track:
            return True
        if track["confirmed"] is not None or t - track["last"] < EVERY_S - 1e-6:
            return False
        # After many looks, look again only if it has come much closer.
        return track["looks"] < MAX_LOOKS or width * height > 1.5 * track["area"]

    def add(self, track_id, t, box, score, picture):
        track = self.tracks.setdefault(track_id, {"looks": 0, "area": 0, "last": t, "scores": [], "best": 0,
                                                   "picture": None, "confirmed": None, "seen": t})
        track["looks"] += 1
        track["last"] = t
        track["area"] = max(track["area"], (box[2] - box[0]) * (box[3] - box[1]))
        if score >= SURE:
            track["scores"].append(score)
            if score > track["best"]:
                track["best"], track["picture"] = score, picture
            if len(track["scores"]) >= NEEDED:
                track["confirmed"] = t

    def seen(self, track_id, t):
        if track_id in self.tracks:
            self.tracks[track_id]["seen"] = t

    def sightings(self, road_of):
        """road_of(track id) -> approach letter or None. Returns sightings in time order, pictures included."""
        out = []
        confirmed = sorted((v["confirmed"], k) for k, v in self.tracks.items() if v["confirmed"] is not None)
        for at, track_id in confirmed:
            track, road = self.tracks[track_id], road_of(track_id)
            found = {"t": round(at, 1), "end_t": round(max(track["seen"], at), 1), "approach": road,
                     "score": round(float(np.median(track["scores"])), 2), "picture": track["picture"],
                     "best": track["best"]}
            same = next((s for s in reversed(out) if at <= s["end_t"] + SAME_VEHICLE_S
                         and (s["approach"] == road or None in (s["approach"], road))), None)
            if not same:
                out.append(found)
                continue
            same["end_t"] = max(same["end_t"], found["end_t"])
            same["approach"] = same["approach"] or road
            if found["best"] > same["best"]:
                same.update({k: found[k] for k in ("score", "picture", "best")})
        return [{**{k: v for k, v in s.items() if k != "best"}, "id": n} for n, s in enumerate(out, 1)]


class Spotter:
    def __init__(self, path=MODEL):
        import torch

        self.torch = torch
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)  # this file format is marked for later replacement
            self.net = torch.jit.load(str(path), map_location="cpu").float()
        self.text = torch.from_numpy(np.load(TEXT))
        self.tally = Tally()

    def scores(self, pictures):
        torch = self.torch
        batch = np.stack([cv2.resize(p, (224, 224), interpolation=cv2.INTER_AREA if p.shape[0] > 224
                                     else cv2.INTER_CUBIC) for p in pictures])
        batch = torch.from_numpy(batch[..., ::-1].copy()).permute(0, 3, 1, 2).float() / 255
        with torch.inference_mode():
            features = self.net.encode_image(batch)
            features = features / features.norm(dim=-1, keepdim=True)
            return (100 * features @ self.text.T).softmax(-1)[:, 0].tolist()

    def update(self, t, frame, detections):
        wanted = []
        for track_id, cls, box in detections:
            if cls not in VEHICLES:
                continue
            self.tally.seen(track_id, t)
            x1, y1, x2, y2 = (int(max(0, v)) for v in box)
            x2, y2 = min(x2, frame.shape[1]), min(y2, frame.shape[0])
            if self.tally.wants(track_id, t, (x1, y1, x2, y2)):
                wanted.append((track_id, (x1, y1, x2, y2), frame[y1:y2, x1:x2].copy()))
        if wanted:
            for (track_id, box, picture), score in zip(wanted, self.scores([p for _, _, p in wanted])):
                self.tally.add(track_id, t, box, score, picture)


def load():
    """The spotter, or None when its model has not been downloaded or cannot be used."""
    if not MODEL.exists():
        return None
    try:
        return Spotter()
    except Exception as error:  # a damaged file must not stop the rest of the analysis
        print(f"Ambulance spotting is off: {error!r}", flush=True)
        return None


def download():
    if MODEL.exists():
        print("The ambulance model is already here.")
        return True
    part = MODEL.with_suffix(".part")
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    print("Downloading the ambulance model (about 303 MB, once)...", flush=True)
    try:
        digest, done, shown = hashlib.sha256(), 0, 0
        with urllib.request.urlopen(URL, timeout=60) as reply, open(part, "wb") as out:
            while block := reply.read(1 << 20):
                out.write(block)
                digest.update(block)
                done += len(block)
                if done - shown >= 30 << 20:
                    shown = done
                    print(f"  {done >> 20} MB", flush=True)
        if digest.hexdigest() != SHA256:
            raise ValueError("the file is incomplete or not the expected one")
        part.replace(MODEL)
    except Exception as error:
        part.unlink(missing_ok=True)
        print(f"Download failed: {error}. The app still works; ambulances must be reported by hand.")
        return False
    print("Done.")
    return True


if __name__ == "__main__":
    sys.exit(0 if download() else 1)
