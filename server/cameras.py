"""A fixed camera only needs to be marked once. Recognise it again from its static background."""
import json

import cv2
import numpy as np

SIZE = (96, 72)
MATCH = 0.9


def fingerprint(video_path):
    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frames = []
    for k in range(9):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / 9))
        ok, frame = cap.read()
        if ok:
            aspect = frame.shape[1] / frame.shape[0]
            frames.append(cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), SIZE, interpolation=cv2.INTER_AREA))
    cap.release()
    if not frames:
        return None
    return {"pixels": np.median(frames, axis=0).astype(np.uint8).ravel().tolist(), "aspect": round(aspect, 3)}


def similarity(a, b):
    if abs(a["aspect"] - b["aspect"]) > 0.03:
        return 0.0
    x, y = (np.array(v["pixels"], float) for v in (a, b))
    x, y = x - x.mean(), y - y.mean()
    scale = np.linalg.norm(x) * np.linalg.norm(y)
    return float(x @ y / scale) if scale else 0.0


def match(print_, folders):
    """Best known camera as (name, config, score), or None. Later folders and newer files win ties."""
    best = None
    for folder in folders:
        for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime):
            camera = json.loads(path.read_text(encoding="utf-8"))
            score = similarity(print_, camera["fingerprint"])
            if score >= MATCH and (best is None or score >= best[2] - 0.005):
                best = (camera["name"], camera["config"], score)
    return best


def remember(folder, key, name, config, print_):
    folder.mkdir(parents=True, exist_ok=True)
    data = {"name": name, "config": config, "fingerprint": print_}
    (folder / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")
