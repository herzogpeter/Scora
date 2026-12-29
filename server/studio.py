"""Ensemble projects have separate storage, optimistic locking and a safe import boundary."""

import re
import shutil
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import Field, ValidationError

from . import audio
from .arrangement import Arrangement, arrange
from .ensemble import EnsembleScore, Record, from_aria, uid
from .music import Project
from .profiles import orchestra_desks

router = APIRouter(prefix="/api/ensemble")
lock = threading.Lock()
AUDIO = ("audio.wav", "source.flac", "drums.wav", "bass.wav", "other.wav", "vocals.wav") + tuple(
    f"part-{t.id}.wav" for t in orchestra_desks()
)
AUDIO += tuple(
    f"section-{name}.wav"
    for name in ("strings", "woodwinds", "brass", "percussion", "voices", "residual")
)
MEDIA = (*AUDIO, "spectrum.png", "peaks.json")


def root():
    return audio.DATA / "ensembles"


def directory(pid):
    if not re.fullmatch("[a-f0-9]{32}", pid) or not (root() / pid / "score.json").is_file():
        raise HTTPException(404, "Ensemble score unavailable.")
    return root() / pid


def read(folder: Path):
    return EnsembleScore.model_validate_json((folder / "score.json").read_bytes())


def persist(folder, p):
    tmp = folder / "score.tmp"
    tmp.write_text(p.model_dump_json(), encoding="utf-8")
    tmp.replace(folder / "score.json")


def create(p, source=None, *, copy_detections=True):
    p = p.model_copy(update=dict(id=uid(), revision=1, audio=False, captured=False))
    folder = root() / p.id
    folder.mkdir(parents=True)
    try:
        if source and (source / "audio.wav").is_file():
            for name in (*MEDIA, "detections.json"):
                if not copy_detections and (name == "detections.json" or name.startswith("part-")):
                    continue
                if (source / name).is_file():
                    shutil.copyfile(source / name, folder / name)
            p.audio = True
            p.captured = (folder / "detections.json").is_file()
        persist(folder, p)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return p


@router.get("/scores")
def scores():
    result = []
    for path in sorted(root().glob("*/score.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            p = read(path.parent)
        except (ValidationError, OSError):
            continue
        result.append(
            dict(id=p.id, title=p.title, profile=p.profile, bars=len(p.bars), tracks=len(p.tracks))
        )
    return result


@router.get("/scores/{pid}")
def load(pid: str):
    return read(directory(pid))


@router.post("/scores")
def import_score(p: EnsembleScore):
    return create(p)


@router.post("/copy/{pid}")
def copy_aria(pid: str):
    if not re.fullmatch("study|[a-f0-9]{32}", pid):
        raise HTTPException(404)
    folder = audio.DATA / pid
    if not (folder / "project.json").is_file():
        raise HTTPException(404)
    return create(
        from_aria(Project.model_validate_json((folder / "project.json").read_bytes())), folder
    )


@router.put("/scores/{pid}")
def update(pid: str, p: EnsembleScore):
    with lock:
        folder = directory(pid)
        old = read(folder)
        if (
            pid != p.id
            or old.revision != p.revision
            or old.audio != p.audio
            or old.captured != p.captured
            or old.assisted != p.assisted
        ):
            raise HTTPException(409, "This score changed elsewhere. Export your JSON before reopening.")
        p.revision += 1
        persist(folder, p)
        return p


@router.get("/sources/{pid}")
def sources(pid: str):
    folder = directory(pid)
    return [name for name in AUDIO if (folder / name).is_file()]


@router.get("/media/{pid}/{name}")
def media(pid: str, name: str):
    if name not in MEDIA:
        raise HTTPException(404)
    file = directory(pid) / name
    if not file.is_file():
        raise HTTPException(404)
    return FileResponse(file)


@router.post("/export/{fmt}")
def export(fmt: str, p: EnsembleScore):
    from .ensemble_export import lily_bytes, midi_bytes, xml_bytes

    types = {
        "mid": (midi_bytes, "audio/midi"),
        "musicxml": (xml_bytes, "application/vnd.recordare.musicxml+xml"),
        "ly": (lily_bytes, "text/plain"),
    }
    if fmt not in types:
        raise HTTPException(404)
    fn, mime = types[fmt]
    try:
        return Response(fn(p), media_type=mime)
    except (ValueError, OverflowError) as e:
        raise HTTPException(422, str(e)) from None


@router.get("/profiles")
def profiles():
    from .profiles import catalog

    return catalog()


@router.post("/assess")
def assess(score: EnsembleScore, reference: EnsembleScore | None = None):
    from .ensemble_metrics import compare, recording_agreement
    from .style_rules import assess as evaluate

    try:
        result = evaluate(score)
        comparison = compare(score, reference) if reference else None
        agreement = recording_agreement(score, directory(score.id)) if score.audio else None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    f1 = comparison["f1"] if comparison else None
    return dict(
        **result,
        comparison=comparison,
        accuracy=round(100 * f1, 2) if f1 is not None else None,
        agreement=agreement,
        scope="Supplied notation was used. This comparison cannot independently establish transcription accuracy."
        if score.assisted or (reference and reference.assisted)
        else "Exact written events use staff order, bar, onset, sounding pitch and duration. Only an independently checked reference measures accuracy. Audio agreement estimates spectral support and cannot identify a player.",
    )


@router.post("/arrange")
def arrange_score(changes: Arrangement):
    try:
        return arrange(changes)
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"]) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/plan")
def performance_plan(score: EnsembleScore):
    from .audition import plan

    return plan(score)


class Evidence(Record):
    score: EnsembleScore
    index: int = Field(ge=0)
    count: int = Field(ge=1, le=8)


@router.post("/evidence")
def inspect_phrase(payload: Evidence):
    from .phrase_evidence import evidence

    p, i, count = payload.score, payload.index, payload.count
    if not p.audio or i + count > len(p.bars):
        raise HTTPException(422, "Choose recorded bars within the current score.")
    if sum(len(b.notes) for b in p.bars[i : i + count]) > 2048:
        raise HTTPException(422, "Check up to 2,048 notes at a time.")
    return evidence(p, directory(p.id), i, count)
