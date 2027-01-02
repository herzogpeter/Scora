"""Re-quantize cached acoustic events without analyzing the recording again."""

import hashlib
import json
from collections import defaultdict, deque

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import Field
from scipy.io import wavfile

from . import audio, recognition, studio
from .ensemble import EnsembleScore, Measure, Record
from .performance import Hit

router = APIRouter(prefix="/api/ensemble")


class Regrid(Record):
    score: EnsembleScore
    meter: str | None = None
    bpm: float = Field(ge=0, le=240)
    first: float = Field(ge=0, le=1800)
    align: bool
    subdivision: int = Field(ge=1, le=32)
    later_bar: int = Field(0, ge=0, le=4001)
    later_time: float = Field(0, ge=0, le=1800)


def _digest(score):
    # An import is assigned a new document ID. Regenerating notes also gives them
    # fresh IDs. All editable musical data, including locks, must still match.
    music = score.model_dump(
        include={"bars", "tracks", "profile", "tuning"},
        exclude={"bars": {"__all__": {"notes": {"__all__": {"id"}}}}},
    )
    return hashlib.sha256(json.dumps(music, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _unchanged_ids(before, after):
    # Preserve accepted findings where the original written symbol still exists.
    for old, new in zip(before, after):
        ids = defaultdict(deque)
        for n in old.notes:
            ids[n.model_dump_json(exclude={"id"})].append(n.id)
        for n in new.notes:
            key = n.model_dump_json(exclude={"id"})
            if ids[key]:
                n.id = ids[key].popleft()


def _rewrite(request, folder):
    from .concert_clock import fit

    score = request.score
    data = json.loads((folder / "detections.json").read_bytes())
    original = EnsembleScore.model_validate(data["original"])
    # Permit repeated previews and undo without modifying the source detections,
    # the stored document, or the user's save revision.
    log = folder / "regrids.txt"
    current = _digest(score)
    if current != _digest(original):
        with studio.lock:
            known = log.exists() and current in log.read_text().splitlines()
        if not known:
            raise HTTPException(
                409,
                "Regridding would replace editorial changes. Undo the changes or start a new import.",
            )
    rate, samples = wavfile.read(folder / "audio.wav", mmap=True)
    if rate != audio.SR or samples.ndim != 1 or samples.dtype != np.int16:
        raise ValueError("The original mix is unavailable.")
    y = samples.astype(np.float32) / 32768
    first = score.bars[0]
    template = Measure(bpm=request.bpm or 120, meter=request.meter or first.meter, key=first.key)
    later = (request.later_bar, request.later_time) if request.later_bar else None
    bars = fit(
        y, template, bpm_auto=not request.bpm, first=request.first, align=request.align, later=later
    )
    hits = [Hit(**item) for item in data["hits"]]
    if data.get("shape"):
        from .notation_time import refine

        hits = refine(hits, bars, score.tracks, score.profile, y, score.tuning, request.subdivision)
    recognition.write_events(bars, hits, request.subdivision)
    if not any(b.notes for b in bars):
        raise ValueError("No notes remain on this grid. Check the first beat and tempo.")
    if score.profile in recognition.BAND:
        from .ensemble_harmony import infer
        from .frets import positions

        positions(bars, score.tracks)
        for b in bars:
            b.chords = infer(b, score.tracks)
    _unchanged_ids(score.bars, bars)
    result = EnsembleScore.model_validate(
        dict(score.model_dump(exclude={"bars"}), bars=[b.model_dump() for b in bars])
    )
    with studio.lock:
        history = log.read_text().splitlines() if log.exists() else []
        fingerprint = _digest(result)
        if fingerprint not in history:
            with log.open("a", encoding="ascii") as stream:
                stream.write(fingerprint + "\n")
    return result


@router.post("/regrid")
def regrid(request: Regrid):
    score = request.score
    if not score.audio or not score.captured:
        raise HTTPException(422, "Choose a recording imported with saved detections.")
    if request.bpm and request.bpm < 25:
        raise HTTPException(422, "Use 25–240 BPM or zero for automatic tempo.")
    if request.later_bar or request.later_time:
        if request.later_bar < 2 or request.later_time <= request.first:
            raise HTTPException(422, "Place a second anchor at bar 2 or later, after the first beat.")
    if any(b.protected for b in score.bars):
        raise HTTPException(409, "Remove bar protection before rebuilding the recording grid.")
    if any(n.locked for b in score.bars for n in b.notes):
        raise HTTPException(409, "Regridding would replace pinned notes. Undo changes or import again.")
    folder = studio.directory(score.id)
    if studio.read(folder).revision != score.revision:
        raise HTTPException(409, "This score changed elsewhere. Reopen it before regridding.")
    try:
        return _rewrite(request, folder)
    except (OSError, TypeError, KeyError, EOFError, json.JSONDecodeError):
        raise HTTPException(
            422, "Original detections unavailable. Import the recording again."
        ) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc).splitlines()[0]) from None
