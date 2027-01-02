"""Queue one local analysis at a time. Publish only fully validated scores."""

import json
import logging
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import imageio_ffmpeg
import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile

from . import audio, recognition, studio
from .ensemble import Measure, uid

router = APIRouter(prefix="/api/ensemble")
worker = ThreadPoolExecutor(max_workers=1)
jobs = {}
samples = {}
stops = {}
finishing = set()
job_lock = threading.Lock()
LIMIT = 1024**3


@router.get("/decoders")
def available():
    from .profiles import INSTRUMENTS

    return {
        "extras": [INSTRUMENTS["lead"], INSTRUMENTS["kit"]],
        "profiles": recognition.PROFILES,
        "split": recognition.SPLIT,
        "demucs": audio.MODEL.is_file(),
    }


def pcm(folder, *, preserve=False, selection=None, limit_seconds=1800, test=False, stem=False):
    target = folder / "recording.f32"
    if test and (not selection or selection[1] - selection[0] > 20 + 1e-7):
        raise ValueError("Choose up to 20 seconds to test your settings.")
    trim = ["-t", str(limit_seconds + 1)]
    if selection:
        start, end = selection
        if not 0 <= start < end <= 1800 or end - start < 0.25:
            raise ValueError("Select at least 0.25 seconds within the recording.")
        trim = ["-ss", str(start), "-t", str(end - start)]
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
            *trim,
            "-ar",
            str(audio.SR),
            "-ac",
            "2",
            "-f",
            "f32le",
            str(target),
            # No video, container metadata or attached images in the local audio master.
            *(
                [
                    "-map",
                    "0:a:0",
                    "-map_metadata",
                    "-1",
                    "-vn",
                    *trim,
                    "-ac",
                    "2",
                    "-c:a",
                    "flac",
                    "-compression_level",
                    "2",
                    str(folder / "source.flac"),
                ]
                if preserve
                else []
            ),
        ],
        check=True,
        stderr=subprocess.DEVNULL,
        timeout=240,
    )
    seconds = target.stat().st_size / (audio.SR * 8)
    if seconds > limit_seconds and limit_seconds < 1800:
        raise ValueError("Select up to five minutes for Astra or use Local for longer recordings.")
    if not 0.25 <= seconds <= 1800:
        raise ValueError("Choose a recording between 0.25 seconds and 30 minutes.")
    stereo = np.fromfile(target, dtype="float32").reshape(-1, 2)
    target.unlink()
    if selection:
        difference = len(stereo) - round((end - start) * audio.SR)
        if difference > 1 or (not test and difference < -1):
            raise ValueError("Select an interval entirely inside the recording.")
    y = stereo.mean(axis=1)
    if np.max(abs(y)) < 0.05 * np.max(abs(stereo)):
        # Identical, polarity-inverted channels can cancel in a simple downmix.
        y = stereo[:, int(np.argmax(np.mean(stereo**2, axis=0)))]
    if not np.isfinite(stereo).all() or (not (test and stem) and np.max(abs(y)) < 1e-5):
        raise ValueError("No audible signal found.")
    return np.clip(y, -1, 1), stereo


def render_sample(score, y):
    """Use the editor's performance clock and tie handling, ending exactly at the clip boundary."""
    from .astra import render
    from .audition import plan

    duration = len(y) / audio.SR
    staffs = {track.id: i for i, track in enumerate(score.tracks)}
    flagged = {
        n.id
        for bar in score.bars
        for n in bar.notes
        if n.confidence is not None and n.confidence < 0.65
    }
    notes = []
    for event in plan(score, identities=True)["events"]:
        if event["start"] < duration:
            event["end"] = min(event["end"], duration)
            notes.append(SimpleNamespace(**event, staff=staffs[event["track"]]))
    if not notes:
        raise ValueError("No notes in this excerpt. Try another start time.")
    original, draft = BytesIO(), BytesIO()
    audio.save_wav(original, y)
    render(SimpleNamespace(notes=notes, tuning=score.tuning), score.tracks, duration, draft)
    info = dict(duration=duration, notes=len(notes), flagged=sum(n.id in flagged for n in notes))
    return info, dict(original=original.getvalue(), draft=draft.getvalue())


def analyze(pid, tmp, opts):
    deadline = time.monotonic() + opts.pop("local_minutes", 60) * 60

    def update(percent, message):
        if pid in stops and stops[pid].is_set():
            raise ValueError("Local transcription stopped. No draft was published.")
        if time.monotonic() >= deadline:
            raise ValueError("Local time limit reached. Try a shorter passage.")
        jobs[pid] = dict(percent=percent, message=message)

    try:
        folder = Path(tmp.name)
        update(2, "Reading audio")
        selection = opts.pop("selection", None)
        test = opts.pop("test", False)
        y, stereo = pcm(folder, preserve=not test, selection=selection, test=test)

        def read_track(part_id):
            signal, _ = pcm(folder / part_id, selection=selection, test=test, stem=True)
            return signal

        if opts.pop("multitrack", False):
            opts["isolated"] = read_track
            stereo = None
        update(5, "Locating measures")
        p = recognition.decode(
            y, **opts, folder=None if test else folder, stereo=stereo, progress=update
        )
        if not any(b.notes for b in p.bars):
            raise ValueError("No events detected. Check the instrument and first beat.")
        if test:
            update(95, "Preparing comparison")
            info, pair = render_sample(p, y)
            with job_lock:
                update(99, "Finishing comparison")
                finishing.add(pid)
                # Keep only four short WAV pairs in memory. No library or on-disk preview.
                if len(samples) >= 4:
                    samples.pop(next(iter(samples)))
                samples[pid] = pair
                jobs[pid] = dict(percent=100, message="Ready", sample=info)
            return
        update(95, "Rendering spectrogram")
        audio.save_wav(folder / "audio.wav", y)
        audio.spectrogram(folder, y, p.tuning)
        with job_lock:
            update(99, "Saving local draft")
            finishing.add(pid)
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
        with job_lock:
            stops.pop(pid, None)
            finishing.discard(pid)
        tmp.cleanup()


@router.post("/import")
def upload(
    file: UploadFile,
    profile: str = Form(...),
    section_mode: str = Form("mix", pattern="^(mix|listen|sections|fused)$"),
    instrument_model: str = Form("learned", pattern="^(learned|classic|phrases)$"),
    title: str = Form("Recording", max_length=140),
    bpm: float = Form(0, ge=0, le=240),
    meter: str = Form("4/4"),
    key: str = Form("C major"),
    tuning: float = Form(440, ge=0, le=550),
    later_time: float = Form(0, ge=0, le=1800),
    later_bar: int = Form(0, ge=0, le=4001),
    subdivision: int = Form(4, ge=1, le=32),
    first: float = Form(0, ge=0, le=1800),
    align: bool = Form(False),
    split: bool = Form(False),
    parts: str = Form("", max_length=1024),
    isolated: list[UploadFile] | None = File(None),
    clip_start: float = Form(0, ge=0, le=1800),
    clip_end: float = Form(0, ge=0, le=1800),
    test: bool = Form(False),
    local_minutes: int = Form(60, ge=1, le=480),
):
    try:
        Measure(meter=meter, key=key)
    except ValueError:
        raise HTTPException(422, "Invalid key or meter.") from None
    if (clip_start or clip_end) and not 0.25 <= clip_end - clip_start <= 1800:
        raise HTTPException(422, "Choose at least 0.25 seconds of recording.")
    if test and not 0.25 <= clip_end - clip_start <= 20 + 1e-7:
        raise HTTPException(422, "Choose 0.25 to 20 seconds to test your settings.")
    if (
        profile not in recognition.PROFILES
        or (section_mode != "mix" and (profile != "orchestra" or isolated))
        or (bpm and bpm < 25)
        or (tuning and tuning < 300)
        or (bool(later_time) != bool(later_bar))
        or (later_bar and (later_bar < 2 or later_time <= first))
        or (split and (profile not in recognition.SPLIT or not audio.MODEL.is_file()))
    ):
        raise HTTPException(422, "Check the selected profile, tempo and separation model.")
    try:
        selection = json.loads(parts) if parts else None
        if parts and selection is None:
            raise ValueError
        recognition.instrumentation(profile, selection)
    except ValueError:
        raise HTTPException(422, "Check the orchestral instrumentation.") from None
    if isolated and (not selection or len(isolated) != len(selection)):
        raise HTTPException(422, "Include one aligned recording for every selected part.")
    if (file.size or 0) + sum(f.size or 0 for f in isolated or []) > LIMIT:
        raise HTTPException(413, "Choose up to 1 GiB of audio in total.")
    tmp = TemporaryDirectory(prefix="scora-import-")
    try:
        with (Path(tmp.name) / "upload").open("wb") as f:
            shutil.copyfileobj(file.file, f)
        if isolated:
            for part_id, recording in zip(selection, isolated, strict=True):
                # Canonical IDs have already been checked against the profile.
                directory = Path(tmp.name) / part_id
                directory.mkdir()
                with (directory / "upload").open("wb") as f:
                    shutil.copyfileobj(recording.file, f)
        pid = uid()
        for old in list(jobs)[:-63]:
            if "saved" in jobs[old] or "error" in jobs[old] or "sample" in jobs[old]:
                jobs.pop(old, None)
        jobs[pid] = dict(percent=0, message="Waiting for the local engine")
        stops[pid] = threading.Event()
        worker.submit(
            analyze,
            pid,
            tmp,
            dict(
                profile=profile,
                section_mode=section_mode,
                instrument_model=instrument_model,
                title=title.strip() or "Recording",
                bpm=bpm,
                meter=meter,
                key=key,
                tuning=tuning,
                subdivision=subdivision,
                first=first,
                later=(later_bar, later_time) if later_bar else None,
                align=align,
                split=split,
                parts=selection,
                multitrack=bool(isolated),
                selection=(clip_start, clip_end) if clip_end else None,
                test=test,
                local_minutes=local_minutes,
            ),
        )
    except Exception:
        tmp.cleanup()
        raise
    return dict(id=pid)


@router.post("/jobs/{pid}/stop")
def stop_local(pid: str):
    with job_lock:
        if pid not in stops or pid in finishing:
            return dict(stopping=False)
        stops[pid].set()
        return dict(stopping=True)


@router.get("/jobs/{pid}")
def status(pid: str):
    result = jobs.get(pid)
    if not result:
        raise HTTPException(404, "Recording analysis expired. Check your library.")
    if "saved" in result:
        return dict(percent=100, message="Ready", score=studio.load(result["saved"]))
    return result


@router.get("/jobs/{pid}/listen/{kind}")
def listen(pid: str, kind: str, request: Request):
    if request.headers.get("sec-fetch-site") in {"same-site", "cross-site"}:
        raise HTTPException(403, "Play this passage in Scora.")
    content = samples.get(pid, {}).get(kind)
    if not content:
        raise HTTPException(404, "Preview unavailable. Test your settings again.")
    return Response(
        content,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"},
    )


def clocks(y):
    """Rank possible downbeats using accent repetition across bars of the opening minute."""
    from . import alignment

    x = y[: audio.SR * 60]
    _, _, attacks, strengths, _ = alignment._features(x, audio.SR)
    if len(attacks) < 2:
        return []
    results = []
    for bpm in alignment.tempo_candidates(x, audio.SR):
        for meter in ("4/4", "3/4", "6/8", "2/4"):
            n, d = map(int, meter.split("/"))
            beat = 60 / bpm * 4 / d
            best = (-1, 0)
            for start in np.r_[0, attacks[:12]]:
                if start > min(len(x) / audio.SR - 0.25, n * beat):
                    break
                phase = (attacks - start) / beat
                residual = abs(phase - np.rint(phase))
                pulse = np.exp(-0.5 * (residual / 0.12) ** 2)
                # Prefer strong bar accents and, in compound time, the secondary accent.
                pos = np.rint(phase) % n
                weight = 0.5 + 0.5 * (pos == 0) + 0.25 * ((meter == "6/8") & (pos == 3))
                fit = float(strengths @ (pulse * weight) / max(strengths.sum(), 1e-6))
                fit *= 1 - 0.05 * float(start) / (n * beat)
                if fit > best[0]:
                    best = fit, float(start)
            results.append((best[0], dict(bpm=bpm, meter=meter, first=round(best[1], 3))))
    ranked = sorted(results, key=lambda x: -x[0])
    picks = []
    for _, guess in ranked:
        if all(p["bpm"] != guess["bpm"] for p in picks) or all(
            p["meter"] != guess["meter"] for p in picks
        ):
            picks.append(guess)
    return picks[:6]


@router.post("/clocks/{pid}")
def alternatives(pid: str):
    from scipy.io import wavfile

    path = studio.directory(pid) / "audio.wav"
    if not path.is_file():
        raise HTTPException(404, "Recording unavailable.")
    rate, pcm = wavfile.read(path, mmap=True)
    return clocks(pcm[: 60 * rate].astype(np.float32) / 32768)
