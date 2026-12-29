"""Re-import a user-supplied take into a fresh project. Never replace the draft."""

import argparse
import hashlib
import json
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import numpy as np

from server import audio, exports, listen, main
from server.music import Project

from .assess_take import inspect


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def take(recording: Path, source: str, title: str):
    old = main.load(source)["project"]
    with tempfile.TemporaryDirectory(dir=audio.DATA, prefix=".take-") as tmp:
        path = Path(tmp) / uuid.uuid4().hex
        path.mkdir()
        shutil.copyfile(recording, path / "upload")

        def status(percent, label):
            print(f"{percent:3d}% {label}", flush=True)

        project = audio.transcribe(
            path,
            title,
            old.bpm,
            old.meter,
            old.key,
            old.tuning,
            old.stems,
            1,
            old.video,
            old.offset,
            status,
            align_beats=True,
        )
        (path / "upload").unlink()
        if checksum(path / "audio.wav") != checksum(audio.DATA / source / "audio.wav"):
            raise ValueError("The decoded audio differs from the draft. Select its original recording.")
        Project.model_validate_json(project.model_dump_json())
        (path / "project.json").write_text(project.model_dump_json())
        path.rename(audio.DATA / project.id)
    print("Saved", project.id, flush=True)
    return project.id


def compare(ids):
    result = []
    grid = []
    for pid in ids:
        p = main.load(pid)["project"]
        info = inspect(audio.DATA / pid)
        grid.append(p.starts)
        info["project"] = pid
        info["attack_count"] = info["notes"] - info["tied_continuations"]
        info["uncertain_fraction"] = info["low_confidence"] / max(1, info["scored_notes"])
        info["figured_locations"] = sum(len(b.figures) for b in p.bars)
        info["figure_source"] = main.load(pid)["report"]["figure_basis"]
        info["evidence_flags"] = (
            len(listen.check(audio.DATA / pid, p)["findings"])
            if (audio.DATA / pid / "evidence.npz").exists()
            else None
        )
        if len(grid[0]) == len(p.starts):
            delta = np.abs(np.array(grid[0]) - p.starts)
            info["boundary_difference_from_first_s"] = dict(
                median=float(np.median(delta)), maximum=float(max(delta))
            )
        result.append(info)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("source")
    parser.add_argument("comparison")
    parser.add_argument("title")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    begin = time.monotonic()
    pid = take(args.recording, args.source, args.title)
    elapsed = time.monotonic() - begin
    notes = compare([args.source, args.comparison, pid])
    assert len({entry["audio_sha256"] for entry in notes}) == 1
    report = dict(
        transcription_seconds=round(elapsed, 2),
        reference=None,
        recording_sha256=checksum(args.recording),
        projects=notes,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    p = main.load(pid)["project"]
    for ext, f in [
        ("musicxml", exports.musicxml),
        ("mid", exports.export_midi),
        ("ly", exports.lilypond),
    ]:
        with (audio.DATA / pid / f"Transcription.{ext}").open("xb") as handle:
            handle.write(f(p))
    for entry in notes:
        print(
            entry["project"],
            *[
                entry[k]
                for k in [
                    "bars",
                    "notes",
                    "low_confidence",
                    "historical_score",
                    "flags",
                    "below_minus85db_vocal_stem",
                ]
            ],
        )
