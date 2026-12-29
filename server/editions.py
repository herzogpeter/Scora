"""Import an edition locally. Keep the original take and the aligned edition distinct."""

import shutil
import tempfile
import uuid
from pathlib import Path

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from scipy.io import wavfile

from . import audio
from .alignment import edges_for
from .music import Project, grid, midi
from .strings import write_strings

router = APIRouter(prefix="/api/reference")
MAX_FILE = 12 * 1024 * 1024


class ReadOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping: list[str] | None = Field(default=None, min_length=4, max_length=4)
    order: list[int] | None = Field(default=None, min_length=1, max_length=4000)
    tuning: float = Field(default=440, ge=390, le=466)
    bpm: float | None = Field(default=None, ge=25, le=240)
    transpose: int = Field(default=0, ge=-24, le=24)


class Pair(BaseModel):
    project: Project
    reference: Project


class Alignment(Pair):
    anchors: dict[int, float] = Field(default_factory=dict, max_length=4001)


def upload(file):
    data = file.file.read(MAX_FILE + 1)
    if not data or len(data) > MAX_FILE:
        raise HTTPException(422, "Choose a MusicXML file up to 12 MiB.")
    return data


@router.post("/inspect")
def inspect(file: UploadFile = File(...)):
    from .reference import inspect_musicxml

    try:
        return inspect_musicxml(upload(file))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/read")
def read(file: UploadFile = File(...), options: str = Form("{}")):
    from .reference import read_musicxml

    try:
        settings = ReadOptions.model_validate_json(options)
        return read_musicxml(upload(file), **settings.model_dump())
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"]) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def recording(folder, name):
    sr, samples = wavfile.read(folder / name)
    if sr != audio.SR or samples.ndim != 1 or samples.dtype != np.int16:
        raise ValueError("Choose a local recording imported into Scora.")
    return samples.astype("float32") / 32768


def differences(performed, aligned):
    """Compare sounding staff pitches in recording time. Never call this accuracy."""

    def timeline(p):
        edges = edges_for(p.starts, [bar.pulse for bar in p.bars], p.ticks)
        sound = np.asarray([[midi(n) or 0 for n in chord] for b in p.bars for chord in zip(*grid(b))])
        return edges, sound

    x, src = timeline(performed)
    y, dst = timeline(aligned)
    ids = np.searchsorted(x, (y[:-1] + y[1:]) / 2, side="right") - 1
    heard = src[ids.clip(0, len(src) - 1)]
    heard[(ids < 0) | (ids >= len(src))] = 0

    def counts(mask):
        return mask.reshape(len(aligned.bars), -1).sum(axis=1)

    tp = counts((heard == dst) & (dst > 0))
    total = counts(heard > 0) + counts(dst > 0)
    return sorted(
        [
            dict(bar=i + 1, seconds=aligned.starts[i], agreement=float(2 * tp[i] / n) if n else 1.0)
            for i, n in enumerate(total)
        ],
        key=lambda row: row["agreement"],
    )


def folder_for(project):
    folder = audio.DATA / project.id
    if not (folder / "project.json").is_file() or not (folder / "audio.wav").is_file():
        raise HTTPException(404, "Open the audio project before aligning a reference.")
    return folder


@router.post("/align")
def align(payload: Alignment):
    from .score_alignment import align_score

    folder = folder_for(payload.project)
    try:
        y = recording(folder, "audio.wav")
        r = align_score(payload.reference, y, payload.anchors)
        r.edition = payload.reference.title
        return dict(project=r, differences=differences(payload.project, r))
    except (ValueError, OSError) as e:
        raise HTTPException(422, str(e)) from None


@router.post("/copy")
def copy(payload: Pair):
    src = folder_for(payload.project)
    p = payload.reference.model_copy(deep=True)
    origin = Project.model_validate_json((src / "project.json").read_text())
    if p.starts[0] >= origin.duration or p.starts[-1] > origin.duration + 0.01:
        raise HTTPException(422, "Align this edition within the recording before saving.")
    p.id = uuid.uuid4().hex
    p.edition = p.edition or p.title
    p.title = p.edition[:101] + " · Aligned edition"
    p.model = "Aligned edition"
    p.duration = origin.duration
    p.stems = origin.stems
    p.strings = origin.strings
    p.video = origin.video
    p.offset = origin.offset
    p.accepted = []
    p.ignored = []
    # Source notation stays explicit, including intentional omissions in the figured bass.
    for bar in p.bars:
        bar.figures_edited = True
        for part in bar.parts:
            for note in part:
                note.confidence = None
    try:
        p = Project.model_validate(p.model_dump())
        with tempfile.TemporaryDirectory(dir=audio.DATA, prefix=".edition-") as tmp:
            work = Path(tmp)
            for name in ["audio.wav", "spectrum.png", "peaks.json"] + (
                ["voice.wav", "ensemble.wav"] if p.stems else []
            ):
                shutil.copyfile(src / name, work / name)
            for name in ["stereo.wav", "evidence.npz"]:
                if (src / name).is_file() and (name != "evidence.npz" or p.tuning == origin.tuning):
                    shutil.copyfile(src / name, work / name)
            if p.tuning != origin.tuning:
                audio.spectrogram(work, recording(src, "audio.wav"), p.tuning)
            if p.strings:
                write_strings(
                    work,
                    recording(src, "ensemble.wav"),
                    p.bars,
                    p.starts,
                    p.tuning,
                    audio.SR,
                    lambda *_: None,
                )
            (work / "edition.json").write_text(payload.reference.model_dump_json())
            (work / "project.json").write_text(p.model_dump_json())
            work.rename(audio.DATA / p.id)
    except (ValueError, OSError):
        raise HTTPException(
            422, "Could not save the aligned project. The original is unchanged."
        ) from None
    return dict(id=p.id)
