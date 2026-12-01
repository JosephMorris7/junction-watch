"""HTTP and WebSocket API, and the built dashboard."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import urlparse

import cv2
from fastapi import (APIRouter, Body, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile,
                     WebSocket)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from . import cameras, controller, guide, reports, runner, video
from .db import Database
from .schemas import ConfigSave, JobRequest, JunctionConfig, Settings

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("DATA_DIR", ROOT / "data"))
MODEL = Path(os.getenv("MODEL_PATH", ROOT / "models" / "yolo11n.pt"))
VEHICLE_MODEL = os.getenv("VEHICLE_MODEL_PATH") or None
MAX_BYTES = int(os.getenv("MAX_UPLOAD_MB", "1024")) * 1024 * 1024
USER = os.getenv("APP_USER", "officer")
PASSWORD = os.getenv("APP_PASSWORD", "")
NO_AUTH = os.getenv("ALLOW_NO_AUTH") == "1" and not PASSWORD
if not PASSWORD and not NO_AUTH:
    raise RuntimeError("Set APP_PASSWORD, or ALLOW_NO_AUTH=1 for local testing only.")
EXTENSIONS = {".mp4", ".avi", ".mov"}
ACTIVE = ("queued", "running", "paused")
CAMERAS = [ROOT / "server" / "cameras", DATA / "cameras"]  # built in, then learned from manual setups
SESSION_S = 12 * 3600
SECRET = secrets.token_bytes(32)  # sessions end when the server restarts

DATA.mkdir(parents=True, exist_ok=True)
db = Database(DATA / "app.db")
analysis_pool = ThreadPoolExecutor(max_workers=1)
prepare_pool = ThreadPoolExecutor(max_workers=1)
controls = {}
signal_controllers = {}  # job id -> simulated signal under officer control
failures = {}
lock = threading.RLock()

# A restart kills running work; say so.
db.query("UPDATE jobs SET state='failed', error='Server restarted during processing. Start it again.' "
         "WHERE state IN ('queued','running','paused')")
db.query("UPDATE videos SET state='failed', error='Server restarted while preparing. Upload again.' "
         "WHERE state='preparing'")


def sign(expiry):
    return hmac.new(SECRET, f"{USER}:{expiry}".encode(), hashlib.sha256).hexdigest()


def valid_session(token):
    if NO_AUTH:
        return True
    expiry, _, mac = (token or "").partition(".")
    return expiry.isdigit() and int(expiry) > time.time() and hmac.compare_digest(mac.encode(), sign(expiry).encode())


def same_origin(headers):
    origin = headers.get("origin")
    return not origin or urlparse(origin).netloc == headers.get("host")


def require_user(request: Request):
    if request.method not in ("GET", "HEAD") and not same_origin(request.headers):
        raise HTTPException(403, "Cross-site request refused.")
    if not valid_session(request.cookies.get("session")):
        raise HTTPException(401, "Please log in.")


app = FastAPI(title="Junction traffic intelligence (prototype)", docs_url=None, redoc_url=None, openapi_url=None)
api = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


@app.post("/api/login")
def login(request: Request, response: Response, username: str = Body(...), password: str = Body(...)):
    ip = request.client.host if request.client else "?"
    recent = [t for t in failures.get(ip, []) if time.time() - t < 60]
    if len(recent) >= 5:
        raise HTTPException(429, "Too many attempts. Wait a minute.")
    ok = hmac.compare_digest(username.encode(), USER.encode()) & hmac.compare_digest(password.encode(), PASSWORD.encode())
    if not (NO_AUTH or ok):
        failures[ip] = recent + [time.time()]
        raise HTTPException(401, "Wrong username or password.")
    expiry = str(int(time.time()) + SESSION_S)
    response.set_cookie("session", f"{expiry}.{sign(expiry)}", max_age=SESSION_S, httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")
    return {"user": USER}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("session")
    return {}


@api.get("/me")
def me():
    return {"user": USER, "auth": not NO_AUTH, "max_upload_mb": MAX_BYTES // 1024 // 1024}


# ----- videos -----
def get_video(video_id):
    row = db.one("SELECT * FROM videos WHERE id=?", (video_id,))
    if not row:
        raise HTTPException(404, "Video not found.")
    return row


def video_dir(video_id):
    return DATA / "videos" / video_id


@api.get("/videos")
def list_videos():
    return db.query("SELECT * FROM videos ORDER BY created DESC")


@api.get("/videos/{video_id}")
def one_video(video_id: str):
    return get_video(video_id)


@api.post("/videos")
def upload(file: UploadFile = File(...), auto: bool = True):
    name = Path((file.filename or "video").replace("\\", "/")).name[:120]
    suffix = Path(name).suffix.lower()
    if suffix not in EXTENSIONS:
        raise HTTPException(415, "Upload an MP4, AVI or MOV file.")
    video_id = secrets.token_hex(16)
    folder = video_dir(video_id)
    folder.mkdir(parents=True)
    source = folder / f"source{suffix}"
    try:
        size = 0
        with open(source, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, f"File exceeds {MAX_BYTES // 1024 // 1024} MB.")
                out.write(chunk)
        try:
            info = video.probe(source)
        except ValueError as error:
            raise HTTPException(400, str(error))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    db.insert("videos", id=video_id, name=name, size=size, state="preparing", info=info)

    def prepare():
        try:
            proxy = folder / "preview.mp4"
            video.make_proxy(source, proxy, info["fps"])
            made = video.probe(proxy)
            source.unlink()  # keep one copy of the footage
            info["duration_s"] = info["duration_s"] or made["duration_s"]
            info.update(preview_width=made["width"], preview_height=made["height"])
            db.update("videos", video_id, state="ready", info=info)
            if auto:
                start_job(video_id, None, Settings().model_dump())
        except Exception as error:
            print(f"Preparing {video_id} failed: {error!r}", flush=True)
            db.update("videos", video_id, state="failed", error=str(error)[:300])

    prepare_pool.submit(prepare)
    return get_video(video_id)


@api.delete("/videos/{video_id}")
def delete_video(video_id: str):
    with lock:
        row = get_video(video_id)
        jobs = db.query("SELECT id, state FROM jobs WHERE video_id=?", (video_id,))
        if row["state"] == "preparing" or any(j["state"] in ACTIVE or j["id"] in controls for j in jobs):
            raise HTTPException(409, "Wait for processing to finish, or cancel it first.")
        for job in jobs:
            remove_job(job["id"])
        db.query("DELETE FROM videos WHERE id=?", (video_id,))
    shutil.rmtree(video_dir(video_id), ignore_errors=True)
    return {}


def ready_preview(video_id):
    if get_video(video_id)["state"] != "ready":
        raise HTTPException(409, "The video is still being prepared.")
    return video_dir(video_id) / "preview.mp4"


@api.get("/videos/{video_id}/preview.mp4")
def preview(video_id: str):
    return FileResponse(ready_preview(video_id), media_type="video/mp4")


@api.get("/videos/{video_id}/frame.jpg")
def frame(video_id: str, t: float = 0):
    cap = cv2.VideoCapture(str(ready_preview(video_id)))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0, t) * 1000)
    ok, image = cap.read()
    cap.release()
    if not ok:
        raise HTTPException(404, "No frame at that time.")
    return Response(cv2.imencode(".jpg", image)[1].tobytes(), media_type="image/jpeg")


# ----- saved junction configurations -----
@api.get("/configs")
def list_configs():
    return db.query("SELECT * FROM configs ORDER BY name")


@api.post("/configs")
def save_config(body: ConfigSave):
    data = body.config.model_dump()
    with lock:
        row = db.one("SELECT id FROM configs WHERE name=?", (body.name,))
        if row:
            db.update("configs", row["id"], data=data)
            return {"id": row["id"], "replaced": True}
        return {"id": db.insert("configs", name=body.name, data=data), "replaced": False}


@api.delete("/configs/{config_id}")
def delete_config(config_id: str):
    db.query("DELETE FROM configs WHERE id=?", (config_id,))
    return {}


# ----- jobs -----
def job_dir(job_id):
    return DATA / "jobs" / job_id


def get_job(job_id):
    row = db.one("SELECT jobs.*, videos.name AS video_name FROM jobs JOIN videos ON videos.id=jobs.video_id "
                 "WHERE jobs.id=?", (job_id,))
    if not row:
        raise HTTPException(404, "Analysis not found.")
    return row


@api.get("/jobs")
def list_jobs():
    return db.query("SELECT jobs.id, video_id, jobs.created, jobs.state, progress, stage, jobs.error, "
                    "videos.name AS video_name FROM jobs JOIN videos ON videos.id=jobs.video_id "
                    "ORDER BY jobs.created DESC")


@api.post("/jobs")
def create_job(body: JobRequest):
    config = body.config
    if config and not (config.approaches or config.crossings or config.waiting_zones):
        config = None
    return start_job(body.video_id, config.model_dump() if config else None, body.settings.model_dump())


def start_job(video_id, config, settings):
    """config None means automatic setup."""
    source = ready_preview(video_id)
    with lock:
        job_id = db.insert("jobs", video_id=video_id, state="queued", progress=0, stage="Waiting in queue",
                           config=config, settings=settings)
        control = controls[job_id] = runner.Control()

    def update(**fields):
        with lock:
            if "state" in fields and control.pause.is_set():
                fields["state"] = "paused"
            db.update("jobs", job_id, **fields)

    def work():
        try:
            control.checkpoint()
            update(state="running")
            runner.process(source, job_dir(job_id), config, settings, control, update, MODEL, VEHICLE_MODEL, CAMERAS)
            control.checkpoint()
            db.update("jobs", job_id, state="done", progress=1, stage="Complete", eta_s=None, finished=time.time())
            if config:  # remember a manual setup so this camera is automatic next time
                try:
                    cameras.remember(DATA / "cameras", job_id, get_video(video_id)["name"], config,
                                     cameras.fingerprint(source))
                except Exception as error:
                    print(f"Could not remember the camera: {error!r}", flush=True)
        except runner.Cancelled:
            shutil.rmtree(job_dir(job_id), ignore_errors=True)
            db.update("jobs", job_id, state="cancelled", stage="Cancelled", eta_s=None, finished=time.time())
        except Exception as error:
            print(f"Job {job_id} failed: {error!r}", flush=True)
            shutil.rmtree(job_dir(job_id), ignore_errors=True)
            db.update("jobs", job_id, state="failed", error=str(error)[:300], eta_s=None, finished=time.time())
        finally:
            controls.pop(job_id, None)

    analysis_pool.submit(work)
    return get_job(job_id)


@api.get("/jobs/{job_id}")
def one_job(job_id: str):
    return get_job(job_id)


# ----- officer control of the simulated signal (registered before the catch-all job actions below) -----
@lru_cache(maxsize=4)
def signal_inputs(job_id):
    """Analysis results never change once written."""
    result = result_of(job_id)
    return JunctionConfig.model_validate(result["config"]), result["live"], result["plan"]


def log_signal(job_id, command, detail, t, user=USER):
    db.query("INSERT INTO signal_log(job_id, at, username, command, detail, video_t) VALUES(?,?,?,?,?,?)",
             (job_id, time.time(), user, command, detail, round(t, 1)))


def signal_state(job_id, t, now):
    config, live, plan = signal_inputs(job_id)
    t = min(t, live[-1]["t"])  # past the end, the last picture still counts: no data must not read as "clear"
    hold = controller.people_in_the_way(live, bool(config.crossings), t)
    signals = signal_controllers.get(job_id)
    state = None
    if signals:
        signals.tick(now, hold)
        for note in signals.events:
            log_signal(job_id, "automatic", note, t, "system")
        signals.events.clear()
        if signals.released:
            del signal_controllers[job_id]
        else:
            state = signals.state(now, hold)
    return {"connected": False, "controlled": state is not None, "state": state, "people": hold,
            "guide": guide.build(config, plan, live, t, hold, signals if state else None, now),
            "phases": [{"id": p.id, "approaches": p.approaches} for p in config.plan.phases],
            "log": db.query("SELECT at, username, command, detail, video_t FROM signal_log WHERE job_id=? "
                            "ORDER BY at DESC, rowid DESC LIMIT 20", (job_id,))}


@api.get("/jobs/{job_id}/signals")
def get_signals(job_id: str, t: float = Query(..., ge=0)):
    get_job(job_id)
    with lock:
        return signal_state(job_id, t, time.monotonic())


@api.post("/jobs/{job_id}/signals")
def command_signals(job_id: str, command: Literal["take", "go", "walk", "stop", "release", "emergency", "passed"] = Body(...),
                    t: float = Body(..., ge=0), phase: Optional[str] = Body(None, max_length=20)):
    get_job(job_id)
    with lock:
        config, live, plan = signal_inputs(job_id)
        if not plan or not config.plan.phases:
            raise HTTPException(409, "No roads were worked out for this video, so there are no signals to control.")
        t = min(t, live[-1]["t"])
        now = time.monotonic()
        before = signal_state(job_id, t, now)
        hold = before["people"]
        signals = signal_controllers.get(job_id)
        chosen = next((p for p in config.plan.phases if p.id == phase), None)
        if command == "emergency" and not chosen:
            raise HTTPException(409, "There is no signal phase for that road.")
        fresh = not signals
        if fresh:
            if command == "release":
                return before
            if command == "passed":
                raise HTTPException(409, "No ambulance priority is on.")
            step = next((s for s in reversed(plan) if s["start_s"] <= t + 0.05), None)
            signals = signal_controllers[job_id] = controller.Controller.take_over(config, step, t, now, hold)
            signals.served = {key: now - ago for key, ago in guide.history(plan, config.plan.phases, t).items()}
            log_signal(job_id, "take", "Took control of the simulated signal", t)
        if command != "take":
            names = {a.id: a.name or f"Road {a.id}" for a in config.approaches}
            road = " and ".join(names[a] for a in chosen.approaches) if chosen else "that road"
            what = {"go": f"Green for {road}", "walk": "Let people cross", "stop": "Stop all vehicles",
                    "release": "Hand back control", "emergency": f"Ambulance priority for {road}",
                    "passed": "Ambulance has passed"}[command]
            snapshot = next((s for s in reversed(live) if s["t"] <= t + 0.05), live[0])
            try:
                signals.command(command, now, hold, phase, snapshot["pedestrians"].get("waiting", 0), fresh)
            except controller.Refused as refusal:
                log_signal(job_id, command, f"Refused. {refusal}", t)
                raise HTTPException(409, str(refusal))
            log_signal(job_id, command, what, t)
        return signal_state(job_id, t, now)


@api.post("/jobs/{job_id}/{action}")
def control_job(job_id: str, action: str):
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(404, "Unknown action.")
    with lock:
        job = get_job(job_id)
        control = controls.get(job_id)
        if not control or job["state"] not in ACTIVE:
            raise HTTPException(409, "This analysis is not running.")
        if action == "pause":
            control.pause.set()
            db.update("jobs", job_id, state="paused")
        elif action == "resume":
            control.pause.clear()
            db.update("jobs", job_id, state="running" if job["progress"] else "queued")
        else:
            control.cancel.set()
            db.update("jobs", job_id, stage="Cancelling")
            if job["progress"] == 0:  # still queued behind another job
                db.update("jobs", job_id, state="cancelled", stage="Cancelled", finished=time.time())
    return get_job(job_id)


def remove_job(job_id):
    db.query("DELETE FROM decisions WHERE job_id=?", (job_id,))
    db.query("DELETE FROM signal_log WHERE job_id=?", (job_id,))
    signal_controllers.pop(job_id, None)
    db.query("DELETE FROM jobs WHERE id=?", (job_id,))
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


@api.delete("/jobs/{job_id}")
def delete_job(job_id: str):
    with lock:
        if get_job(job_id)["state"] in ACTIVE or job_id in controls:
            raise HTTPException(409, "Cancel the analysis first.")
        remove_job(job_id)
    return {}


@app.websocket("/api/jobs/{job_id}/ws")
async def progress_socket(socket: WebSocket, job_id: str):
    if not same_origin(socket.headers) or not valid_session(socket.cookies.get("session")):
        await socket.close(code=4401)
        return
    await socket.accept()
    last = None
    try:
        while True:
            job = db.one("SELECT id, state, progress, stage, eta_s, error FROM jobs WHERE id=?", (job_id,))
            if job != last:
                await socket.send_json(job or {"state": "missing"})
                last = job
            if not job or job["state"] not in ACTIVE or not valid_session(socket.cookies.get("session")):
                break
            await asyncio.sleep(0.5)
        await socket.close()
    except (WebSocketDisconnect, RuntimeError):
        pass


# ----- results -----
def result_of(job_id):
    if get_job(job_id)["state"] != "done":
        raise HTTPException(409, "Results are not ready.")
    return json.loads((job_dir(job_id) / "result.json").read_text(encoding="utf-8"))


def decisions_of(job_id):
    return db.query("SELECT step, decision, username, at FROM decisions WHERE job_id=? ORDER BY step", (job_id,))


@api.get("/jobs/{job_id}/results")
def results(job_id: str):
    return {**result_of(job_id), "decisions": decisions_of(job_id), "job": get_job(job_id)}


@api.post("/jobs/{job_id}/decisions/{step}")
def decide(job_id: str, step: int, decision: str = Body(..., embed=True)):
    if decision not in ("approved", "rejected"):
        raise HTTPException(400, "Decision must be approved or rejected.")
    if not 0 <= step < len(result_of(job_id)["plan"]):
        raise HTTPException(404, "No such recommendation.")
    db.query("INSERT OR REPLACE INTO decisions(job_id, step, decision, username, at) VALUES(?,?,?,?,?)",
             (job_id, step, decision, USER, time.time()))
    return decisions_of(job_id)


@api.get("/jobs/{job_id}/files/{path:path}")
def files(job_id: str, path: str):
    get_job(job_id)
    if not re.fullmatch(r"processed\.mp4|(heatmap|ground)\.jpg|scene\.json|live\.(jpg|json)|evidence/\d+\.(mp4|jpg)|ambulance/\d+\.jpg", path):
        raise HTTPException(404, "File not found.")
    target = job_dir(job_id) / path
    if not target.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(target)


@api.get("/jobs/{job_id}/report.pdf")
def pdf(job_id: str):
    result = result_of(job_id)
    data = reports.to_pdf(result, get_job(job_id)["video_name"], decisions_of(job_id),
                          job_dir(job_id) / "heatmap.jpg")
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="junction-report.pdf"'})


@api.get("/jobs/{job_id}/export/{name}.csv")
def export(job_id: str, name: str):
    tables = reports.tables(result_of(job_id))
    if name not in tables:
        raise HTTPException(404, "Unknown export.")
    return Response(reports.to_csv(tables[name]), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


app.include_router(api)
if (ROOT / "web" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True))
