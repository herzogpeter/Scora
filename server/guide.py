"""Local rehearsal score alignment. The original transcription stays independent."""

import re
import threading

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import Field, StrictInt, ValidationError
from scipy.io import wavfile

from . import audio, music, studio
from .ensemble import EnsembleScore, Record

router = APIRouter(prefix="/api/ensemble/guide")
capacity = threading.BoundedSemaphore(1)
LIMIT = 12 * 1024**2


class Options(Record):
    score: EnsembleScore | None = None
    order: list[StrictInt] | None = Field(None, min_length=1, max_length=4000)
    transpose: StrictInt = Field(0, ge=-24, le=24)
    anchors: dict[int, float] = Field(default_factory=dict, max_length=4001)


class Copy(Record):
    source: str = Field(pattern=r"^[0-9a-f]{32}$")
    aligned: EnsembleScore


def move_key(key, shift):
    if shift % 12 == 0:
        return key
    tonic, mode = key.split()
    pc = (music.midi(tonic + "4") + shift) % 12
    names = music.MINOR if mode == "minor" else music.MAJOR
    choices = [n + " " + mode for n in names if music.midi(n + "4") % 12 == pc]
    return min(choices, key=lambda k: (abs(music.fifths(k)), abs(music.fifths(key) - music.fifths(k))))


def transpose(score, amount):
    if not amount:
        return score
    pitched = {t.id for t in score.tracks if t.family != "drums" and t.clef != "percussion"}
    out = score.model_copy(deep=True)
    for bar in out.bars:
        bar.key = move_key(bar.key, amount)
        for n in bar.notes:
            if n.track in pitched:
                n.pitch += amount
                if not 0 <= n.pitch <= 127:
                    raise ValueError("The transposition moves notes outside the MIDI range.")
                n.fret = n.string = None
        if amount % 12:

            def rename(match):
                val = music.midi(match.group(2) + "4") + amount
                return match.group(1) + music.spell(60 + val % 12, bar.key)[:-1]

            for chord in bar.chords:
                chord.symbol = re.sub(r"(^|/)([A-G][b#]?)", rename, chord.symbol)
    return out


def limited(file, limit):
    if (file.size or 0) > limit or len(raw := file.file.read(limit + 1)) > limit:
        raise HTTPException(413, "Choose a guide under 12 MiB and a draft under 96 MiB.")
    return raw


def recording(folder):
    if not (folder / "audio.wav").is_file():
        raise ValueError("Choose an ensemble score linked to a recording.")
    rate, samples = wavfile.read(folder / "audio.wav", mmap=True)
    if rate != audio.SR or samples.ndim != 1 or samples.dtype != np.int16:
        raise ValueError("The original analysis recording is unavailable.")
    return samples


@router.post("")
def preview(
    file: UploadFile = File(...), options: str = Form(...), draft: UploadFile | None = File(None)
):
    from . import ensemble_alignment, ensemble_import

    if not capacity.acquire(blocking=False):
        raise HTTPException(409, "An alignment is already in progress.")
    try:
        params = Options.model_validate_json(options)
        score = EnsembleScore.model_validate_json(limited(draft, 8 * LIMIT)) if draft else params.score
        if score is None or not score.audio or (draft and params.score):
            raise ValueError("Select one draft with recorded audio.")
        samples = recording(studio.directory(score.id))
        reference = ensemble_import.read_score(limited(file, LIMIT), params.order)
        guide = transpose(reference, params.transpose)
        guide.tuning = score.tuning
        guide.title = score.title[:141] + " · Score guide"
        guide.id = score.id
        guide.assisted = True
        guide.audio = True
        guide.captured = False
        guide.profile = score.profile
        aligned = ensemble_alignment.align(guide, samples.astype(np.float32) / 32768, params.anchors)
        rows = ensemble_alignment.differences(aligned, score)
        return dict(aligned=aligned, total=len(rows), differences=rows[:1000])
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"]) from None
    except (OSError, EOFError, OverflowError, IndexError, ArithmeticError) as e:
        raise HTTPException(422, "Check the file, selected measures and recording length.") from e
    except ValueError as e:
        raise HTTPException(422, str(e)[:220] or "Check the guide score.") from None
    finally:
        capacity.release()


@router.post("/copy")
def copy(request: Copy):
    p = request.aligned
    folder = studio.directory(request.source)
    try:
        pcm = recording(folder)
        if (
            p.id != request.source
            or not p.assisted
            or p.captured
            or not p.audio
            or p.bars[-1].end > len(pcm) / audio.SR + 0.001
        ):
            raise ValueError("Align this guide against the selected recording first.")
    except (ValueError, OSError):
        raise HTTPException(422, "This alignment does not match the source recording.") from None
    return studio.create(p, folder, copy_detections=False)
