"""Queue one local analysis at a time. Publish only fully validated scores."""

import logging
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import imageio_ffmpeg
import numpy as np
from fastapi import APIRouter, Form, HTTPException, UploadFile

from . import audio, recognition, studio
from .ensemble import Measure, uid

router = APIRouter(prefix="/api/ensemble")
worker = ThreadPoolExecutor(max_workers=1)
jobs = {}
LIMIT = 1024**3


@router.get("/decoders")
def available():
    return {
        "profiles": recognition.PROFILES,
        "split": recognition.SPLIT,
        "demucs": audio.MODEL.is_file(),
    }


def pcm(folder):
    target = folder / "recording.f32"
    subprocess.run(
        [
            shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(folder / "upload"),
            "-vn",
            "-t",
            "1801",
            "-ar",
            str(audio.SR),
            "-ac",
            "2",
            "-f",
            "f32le",
            str(target),
        ],
        check=True,
        stderr=subprocess.DEVNULL,
        timeout=240,
    )
    if not 0.25 <= target.stat().st_size / (audio.SR * 8) <= 1800:
        raise ValueError("Choose a recording between 0.25 seconds and 30 minutes.")
    stereo = np.fromfile(target, dtype="float32").reshape(-1, 2)
    y = stereo.mean(axis=1)
    if not np.isfinite(stereo).all() or np.max(abs(y)) < 1e-5:
        raise ValueError("No audible signal found.")
    return np.clip(y, -1, 1), stereo


def analyze(pid, tmp, opts):
    def update(percent, message):
        jobs[pid] = dict(percent=percent, message=message)

    try:
        folder = Path(tmp.name)
        update(2, "Reading audio")
        y, stereo = pcm(folder)
        update(5, "Locating measures")
        p = recognition.decode(y, **opts, folder=folder, stereo=stereo, progress=update)
        if not any(b.notes for b in p.bars):
            raise ValueError("No events detected. Check the instrument and first beat.")
        update(95, "Rendering spectrogram")
        audio.save_wav(folder / "audio.wav", y)
        audio.spectrogram(folder, y, p.tuning)
        saved = studio.create(p, folder)
        jobs[pid] = dict(percent=100, message="Ready", saved=saved.id)
    except ValueError as e:
        jobs[pid] = dict(error=str(e).splitlines()[0])
    except (OSError, subprocess.SubprocessError):
        jobs[pid] = dict(error="Unable to decode or save this recording. Try a local WAV.")
    except Exception:
        logging.exception("Ensemble analysis failed")
        jobs[pid] = dict(error="Local analysis failed. Check the model and recording.")
    finally:
        tmp.cleanup()


@router.post("/import")
def upload(
    file: UploadFile,
    profile: str = Form(...),
    title: str = Form("Recording", max_length=140),
    bpm: float = Form(0, ge=0, le=240),
    meter: str = Form("4/4"),
    key: str = Form("C major"),
    tuning: float = Form(440, ge=300, le=550),
    subdivision: int = Form(4, ge=1, le=32),
    first: float = Form(0, ge=0, le=1800),
    align: bool = Form(False),
    split: bool = Form(False),
):
    try:
        Measure(meter=meter, key=key)
    except ValueError:
        raise HTTPException(422, "Invalid key or meter.") from None
    if (
        profile not in recognition.PROFILES
        or (bpm and bpm < 25)
        or (split and (profile not in recognition.SPLIT or not audio.MODEL.is_file()))
    ):
        raise HTTPException(422, "Check the selected profile, tempo and separation model.")
    if file.size and file.size > LIMIT:
        raise HTTPException(413, "Choose a file up to 1 GiB.")
    tmp = TemporaryDirectory(prefix="scora-import-")
    try:
        with (Path(tmp.name) / "upload").open("wb") as f:
            shutil.copyfileobj(file.file, f)
        pid = uid()
        for old in list(jobs)[:-63]:
            if "saved" in jobs[old] or "error" in jobs[old]:
                jobs.pop(old, None)
        jobs[pid] = dict(percent=0, message="Waiting for the local engine")
        worker.submit(
            analyze,
            pid,
            tmp,
            dict(
                profile=profile,
                title=title.strip() or "Recording",
                bpm=bpm,
                meter=meter,
                key=key,
                tuning=tuning,
                subdivision=subdivision,
                first=first,
                align=align,
                split=split,
            ),
        )
    except Exception:
        tmp.cleanup()
        raise
    return dict(id=pid)


@router.get("/jobs/{pid}")
def status(pid: str):
    result = jobs.get(pid)
    if not result:
        raise HTTPException(404, "Recording analysis expired. Check your library.")
    if "saved" in result:
        return dict(percent=100, message="Ready", score=studio.load(result["saved"]))
    return result
