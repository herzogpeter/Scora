import asyncio
import json
import logging
import re
import shutil
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import StrictInt
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    accuracy,
    assignment,
    audio,
    continuo,
    editions,
    ensemble_review,
    phrase_review,
    preview,
    studio,
    ultra,
)
from .audio import DATA, MODEL, ROOT, save_wav, spectrogram, transcribe
from .exports import FORMATS
from .guide import router as guide_router
from .music import Project, fifths
from .recordings import router as recordings_router
from .regrid import router as regrid_router
from .rules import evaluate
from .studio import router as studio_router
from .study import render_reference, study
from .transcription import review_lock
from .transcription import router as transcription_router

pool = ThreadPoolExecutor(max_workers=1)
jobs = {}
write_lock = threading.Lock()


def persist(p):
    with write_lock:
        path = DATA / p.id
        tmp = path / "draft.tmp"
        tmp.write_text(p.model_dump_json())
        tmp.replace(path / "project.json")


def initialize():
    folder = DATA / "study"
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "project.json").exists() or not (folder / "spectrum.png").exists():
        p = study()
        y = render_reference(p)
        save_wav(folder / "audio.wav", y)
        spectrogram(folder, y, p.tuning)
        if not (folder / "project.json").exists():
            persist(p)


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(editions.router)
app.include_router(studio_router)
app.include_router(transcription_router)
app.include_router(recordings_router)
app.include_router(regrid_router)
app.include_router(guide_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def same_host(request: Request, call_next):
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD")
        and origin
        and not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::[0-9]+)?", origin)
    ):
        return Response("Local projects only", status_code=403)
    return await call_next(request)


def directory(pid):
    if not re.fullmatch(r"study|[a-f0-9]{32}", pid) or not (DATA / pid / "project.json").is_file():
        raise HTTPException(404, "Project not found")
    return DATA / pid


@app.get("/api/projects")
def projects():
    files = sorted(DATA.glob("*/project.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    return dict(
        split=MODEL.exists(),
        items=[
            {k: v for k, v in json.loads(f.read_text()).items() if k in ("title", "id", "duration")}
            for f in files
        ],
    )


@app.get("/api/project/{pid}")
def load(pid: str):
    folder = directory(pid)
    p = Project.model_validate_json((folder / "project.json").read_text())
    return dict(project=p, peaks=json.loads((folder / "peaks.json").read_text()), report=evaluate(p))


@app.put("/api/project/{pid}")
def save(pid: str, p: Project):
    directory(pid)
    if pid != p.id:
        raise HTTPException(400, "Project mismatch")
    report = evaluate(p)
    persist(p)
    return report


@app.get("/api/media/{pid}/{name}")
def media(pid: str, name: str):
    folder = directory(pid)
    if (
        name
        not in ("audio.wav", "voice.wav", "ensemble.wav", "violin1.wav", "violin2.wav", "spectrum.png")
        or not (folder / name).is_file()
    ):
        raise HTTPException(404)
    return FileResponse(folder / name)


@app.post("/api/export/{fmt}")
def export(fmt: str, p: Project):
    if fmt == "pdf":
        try:
            return Response(
                preview.pdf(p), media_type="application/pdf", headers={"Cache-Control": "no-store"}
            )
        except preview.PreviewError as e:
            raise HTTPException(503, str(e)) from None
    if fmt not in FORMATS:
        raise HTTPException(404)
    fn, kind = FORMATS[fmt]
    return Response(fn(p), media_type=kind)


@app.post("/api/reassign")
def exchange(payload: assignment.Exchange):
    try:
        return assignment.exchange(payload)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@app.post("/api/reanalyze/{step}")
async def reanalyze(step: int, p: Project):
    if step not in (1, 2, 4):
        raise HTTPException(422, "Choose a valid grid.")
    folder = directory(p.id)
    try:
        estimates = await asyncio.get_running_loop().run_in_executor(
            pool, audio.reassign, folder, p, step
        )
        return assignment.merge(p, estimates)
    except (OSError, ValueError):
        raise HTTPException(422, "Check the recording and bar timing. No changes made.") from None


@app.post("/api/continuo/{index}")
def keyboard(index: int, p: Project):
    if not 0 <= index < len(p.bars):
        raise HTTPException(422, "Choose a bar within the score.")
    return continuo.realized(p, index)


@app.post("/api/figures")
def figures(p: Project):
    from .figure_context import contextual_suggestions

    return [contextual_suggestions(p.bars, p.key, i) for i in range(len(p.bars))]


@app.post("/api/listen")
def listen_queue(p: Project):
    from .listen import check

    return check(directory(p.id), p)


@app.post("/api/accuracy")
def measure(project: Project, reference: Project):
    """No project lookup, writes or external requests are needed to compare two scores."""
    try:
        return accuracy.compare(project, reference)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def analyze(folder, options, first=None, later=None):
    def update(percent, message):
        jobs[folder.name] = dict(percent=percent, message=message)

    try:
        p = transcribe(
            folder, *options[:-1], progress=update, align_beats=options[-1], first=first, later=later
        )
        persist(p)
        update(100, "Ready")
    except Exception as exc:
        logging.exception("Transcription failed")
        message = (
            "Unable to decode the audio file."
            if isinstance(exc, subprocess.CalledProcessError)
            else str(exc)
        )
        jobs[folder.name] = dict(error=message)
        shutil.rmtree(folder, ignore_errors=True)
    finally:
        (folder / "upload").unlink(missing_ok=True)


@app.post("/api/grid-preview")
def preview_grid(file: UploadFile = File(...)):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from .grid_preview import preview

    try:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "upload"
            with path.open("wb") as out:
                shutil.copyfileobj(file.file, out)
            return preview(path)
    except (ValueError, subprocess.SubprocessError):
        raise HTTPException(
            422, "Could not estimate the grid. Set tempo and tuning manually."
        ) from None


@app.post("/api/import")
def ingest(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=120),
    bpm: float = Form(0, ge=0, le=240),
    meter: str = Form("4/4", pattern=r"^(2/4|3/4|4/4|6/8)$"),
    key: str = Form("D minor"),
    tuning: float = Form(440, ge=390, le=466),
    split: bool = Form(False),
    align: bool = Form(True),
    first: float | None = Form(None, ge=0, le=7200),
    checkpoint: int | None = Form(None, ge=2, le=4000),
    seconds: float | None = Form(None, ge=0, le=7200),
    step: int = Form(2),
    video: str = Form("", pattern=r"^([a-zA-Z0-9_-]{11})?$"),
    offset: float = Form(0, ge=-7200, le=86400),
):
    try:
        fifths(key)
    except (ValueError, KeyError):
        raise HTTPException(422, "Choose a key")
    if step not in (1, 2, 4) or (bpm and bpm < 25) or (split and not MODEL.exists()):
        raise HTTPException(422, "Check tempo, quantization and separation settings.")
    if (checkpoint is None) != (seconds is None) or (
        not align and (first is not None or checkpoint is not None)
    ):
        raise HTTPException(422, "Enable beat alignment and enter a bar and time together.")
    pid = uuid.uuid4().hex
    folder = DATA / pid
    folder.mkdir()
    with (folder / "upload").open("wb") as f:
        shutil.copyfileobj(file.file, f)
    jobs[pid] = dict(percent=0, message="Waiting for local engine")
    pool.submit(
        analyze,
        folder,
        (title, bpm, meter, key, tuning, split, step, video, offset, align),
        first,
        (checkpoint, seconds) if checkpoint else None,
    )
    return dict(id=pid)


@app.get("/api/jobs/{pid}")
def status(pid: str):
    if pid not in jobs:
        raise HTTPException(404, "Analysis session expired.")
    return jobs[pid]


@app.post("/api/ultra/stage")
def stage_review(payload: ultra.ReviewRequest, review: ultra.Review, selected: list[StrictInt]):
    """Validate against the submitted snapshot. Normal editor Save commits the result."""
    try:
        return ultra.stage(payload, review, selected)
    except (ultra.ReviewError, ValueError) as error:
        raise HTTPException(422, str(error)) from None


@app.get("/api/ultra/status")
async def ultra_status():
    return await ultra.status()


@app.post("/api/ultra/review", response_model=ultra.Review, response_model_exclude_unset=True)
async def ultra_review(request: Request, payload: ultra.ReviewRequest):
    return await run_review(request, lambda: ultra.review(payload, directory(payload.project.id)))


@app.post("/api/ensemble/review")
async def assist_ensemble(request: Request, payload: ensemble_review.Request):
    return await run_review(
        request, lambda: ensemble_review.review(payload, studio.directory(payload.score.id))
    )


@app.post("/api/ensemble/phrases")
async def assist_phrase(request: Request, payload: phrase_review.Request):
    return await run_review(
        request, lambda: phrase_review.review(payload, studio.directory(payload.score.id))
    )


async def run_review(request, generate):
    # Custom header forces cross-origin browser requests to preflight. No CORS
    # access is offered and the normal studio never starts a turn automatically.
    if request.headers.get("x-scora-review") != "1" or request.headers.get("sec-fetch-site") in {
        "cross-site",
        "same-site",
    }:
        raise HTTPException(403, "Start a review from Scora.")
    if review_lock.locked():
        raise HTTPException(
            409, "An Ultra review is already running. Wait or cancel it before retrying."
        )
    async with review_lock:
        task = asyncio.create_task(generate())
        try:
            while not task.done():
                if await request.is_disconnected():
                    raise HTTPException(499, "Review cancelled.")
                await asyncio.wait({task}, timeout=0.25)
            return task.result()
        except ultra.ReviewError as exc:
            raise HTTPException(503, str(exc)) from None
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


if (ROOT / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="ui")
