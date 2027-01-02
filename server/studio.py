"""Ensemble projects have separate storage, optimistic locking and a safe import boundary."""

import json
import re
import shutil
import threading
import wave
from io import BytesIO
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import Field, ValidationError

from . import audio
from .arrangement import Arrangement, arrange
from .ensemble import EnsembleScore, Record, from_aria, uid
from .music import Project
from .passage_review import Opinion, Passage
from .profiles import orchestra_desks
from .reading import Reading, rewrite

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


def _snapshot(folder, score, name):
    temporary = folder / (name + ".tmp")
    temporary.write_text(score.model_dump_json(), encoding="utf-8")
    temporary.replace(folder / (name + ".json"))


@router.get("/draft/{pid}/{which}")
def draft(pid: str, which: Literal["first", "previous"]):
    with lock:
        folder = directory(pid)
        current = read(folder)
        try:
            if which == "first" and current.captured:
                # The detection sidecar predates assignment of the project ID.
                data = json.loads((folder / "detections.json").read_bytes())["original"]
                original = EnsembleScore.model_validate(data)
            else:
                path = folder / (which + ".json")
                if which == "first" and not path.exists():
                    return current
                original = EnsembleScore.model_validate_json(path.read_bytes())
        except (KeyError, ValueError, TypeError, OSError):
            raise HTTPException(404, "No saved draft is available for this choice.") from None
        return original.model_copy(
            update=dict(
                id=current.id,
                revision=current.revision,
                audio=current.audio,
                captured=current.captured,
                assisted=current.assisted,
            )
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
        # Keep bounded local recovery points, without copying any media or
        # changing the portable document schema. Save only on explicit Save.
        if not (folder / "first.json").exists() and not old.captured:
            _snapshot(folder, old, "first")
        _snapshot(folder, old, "previous")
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
def performance_plan(score: EnsembleScore, start: float | None = None, end: float | None = None):
    from .audition import plan

    if start is None and end is None:
        return plan(score)
    if start is None or end is None or not (0 <= start < end and end - start <= 12.000001):
        raise HTTPException(422, "Choose a comparison interval of up to twelve seconds.")
    # Filter after resolving the complete chains and pedal spans, otherwise a
    # window can lose notes still sounding from an earlier bar.
    events = [e for e in plan(score)["events"] if e["start"] < end and e["end"] > start]
    if len(events) > 512:
        raise HTTPException(422, "Choose a passage with at most 512 sounding notes.")
    return dict(events=events, duration=end - start)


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


@router.post("/reading")
def preview_reading(request: Reading):
    try:
        return rewrite(request)
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"]) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/excerpt/{pid}")
def excerpt(pid: str, start: float, end: float):
    """Read a bounded interval of the local analysis mix for Web Audio comparison."""
    if not (0 <= start < end <= 86400 and end - start <= 12.000001):
        raise HTTPException(422, "Select up to twelve seconds of recording.")
    try:
        with wave.open(str(directory(pid) / "audio.wav"), "rb") as source:
            rate = source.getframerate()
            if source.getnchannels() != 1 or source.getsampwidth() != 2 or rate != audio.SR:
                raise ValueError
            first = round(rate * start)
            source.setpos(first)
            data = source.readframes(round(rate * end) - first)
            if not data:
                raise ValueError
        result = BytesIO()
        with wave.open(result, "wb") as clip:
            clip.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            clip.writeframes(data)
        return Response(
            result.getvalue(), media_type="audio/wav", headers={"Cache-Control": "no-store"}
        )
    except (ValueError, EOFError, OSError, wave.Error):
        raise HTTPException(422, "No local recording in this interval.") from None


@router.post("/listen-again")
async def listen_again(payload: Passage, request: Request):
    from .passage_review import proposals

    rows = []
    try:
        for suggestion in proposals(payload, directory(payload.score.id)):
            if await request.is_disconnected():
                return Response(status_code=499)
            if suggestion:
                rows.append(suggestion)
    except (ValueError, OSError, EOFError):
        raise HTTPException(422, "The local mix is unavailable for this passage.") from None
    return rows


@router.post("/second-draft")
def second_draft(payload: Opinion):
    from .passage_review import compare as compare_drafts

    try:
        return compare_drafts(payload)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/raw-draft")
def raw_recording_draft(payload: Passage):
    from .passage_review import raw_draft

    try:
        return raw_draft(payload, directory(payload.score.id))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
