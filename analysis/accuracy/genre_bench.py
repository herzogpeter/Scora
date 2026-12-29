"""Measure a release phase with the original study and the available genre probes.

Run from the source root using python -m analysis.accuracy.genre_bench --phase 1.
Requires the study WAV and the optional Demucs model. Score conversion is measured
separately from automatic transcription and never contributes to recognition F1.
"""

import argparse
import hashlib
import json
import platform
import subprocess
from importlib.metadata import version
from importlib.util import find_spec
from itertools import product
from pathlib import Path

from server import audio
from server.study import study

from . import benchmark

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
OUT = BASE / "genres"
CONFIGURATIONS = set(product((False, True), ("known", "detected"), (8, 16)))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def provenance():
    """Identify checked-out code even when running just before the phase commit."""
    git = (
        subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD^{tree}"], cwd=ROOT, capture_output=True, text=True
        )
        if (ROOT / ".git").exists()
        else None
    )
    paths = [
        *(ROOT / "server").glob("*.py"),
        *(ROOT / "server").glob("*.npz"),
        *(ROOT / "ui").glob("*.ts*"),
        *(ROOT / "ui").glob("*.css"),
        *BASE.glob("*.py"),
        ROOT / "requirements.txt",
        ROOT / "package-lock.json",
    ]
    files = {f.relative_to(ROOT).as_posix(): digest(f) for f in sorted(paths)}
    pitch = Path(find_spec("basic_pitch").origin).parent / "saved_models/icassp_2022/nmp.onnx"
    return dict(
        base_git_tree=git.stdout.strip() if git and git.returncode == 0 else None,
        source_sha256=hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
        files=files,
        models_sha256={"basic_pitch": digest(pitch), "demucs": digest(audio.MODEL)},
        python=platform.python_version(),
        pydantic=version("pydantic"),
    )


def written_events(score):
    """Zero-based bar, onset in quarters, sounding MIDI, staff index, duration in quarters."""
    slots = {t.id: i for i, t in enumerate(score.tracks)}
    return [
        (i, round(n.start, 6), round(n.pitch + n.cents / 100, 6), slots[n.track], round(n.duration, 6))
        for i, bar in enumerate(score.bars)
        for n in bar.notes
    ]


def compare_events(reference, estimated):
    """Strict multiset matches. Neither shared pitches nor missing notes are discarded."""
    reference, estimated = list(reference), list(estimated)

    def match(width):
        return benchmark.compare([x[:width] for x in reference], [x[:width] for x in estimated])

    return dict(onset_without_part=match(3), onset_with_part=match(4), exact=match(5))


def conversion():
    """The legacy project's event list provides ground truth independently of the adapter."""
    from server.ensemble import from_aria

    p = study()
    ref = [(i, t / 4, pitch, v, d / 4) for (i, t, pitch, v, d), _ in benchmark.events(p.bars)]
    converted = from_aria(p.model_copy(deep=True))
    result = compare_events(ref, written_events(converted))
    result.update(
        scope="Score conversion only. Pitched symbols on the four written staves. No audio inference.",
        bars=len(converted.bars),
        staves=len(converted.tracks),
        timing_preserved=len(converted.bars) == len(p.bars)
        and all(
            abs(bar.start - p.starts[i]) < 1e-6 and abs(bar.end - p.starts[i + 1]) < 1e-6
            for i, bar in enumerate(converted.bars)
        ),
    )
    return result


def playback():
    """Check a hand-timed event schedule independently of the audio decoder."""
    from server.audition import plan
    from server.ensemble import EnsembleScore, Measure, Track

    score = EnsembleScore(
        tracks=[
            Track(id="rh", name="Right", family="piano"),
            Track(id="lh", name="Left", family="piano"),
            Track(id="vn", name="Violin", family="strings"),
        ],
        bars=[
            Measure(
                start=1,
                end=3,
                swing=0.75,
                notes=[
                    dict(track="rh", pitch=74, start=0.5, duration=0.25),
                    dict(track="lh", pitch=40, start=1, duration=2, technique="pedal"),
                    dict(track="rh", pitch=68, start=1.5, duration=0.5),
                    dict(track="vn", pitch=78, start=3, duration=1, tie=True),
                ],
            ),
            Measure(
                start=3,
                end=6,
                meter="3/4",
                notes=[
                    dict(track="vn", pitch=78, start=0, duration=1),
                    dict(track="rh", pitch=63, start=1, duration=1, offset=0.25),
                ],
            ),
        ],
    )
    # Track, pitch, attack and sounding length in seconds (including pedal and tie).
    reference = [
        ("rh", 74, 1.375, 0.0625),
        ("lh", 40, 1.5, 1.0),
        ("rh", 68, 1.875, 0.625),
        ("vn", 78, 2.5, 1.5),
        ("rh", 63, 4.25, 0.75),
    ]
    result = plan(score)
    events = [
        (e["track"], e["pitch"], round(e["start"], 6), round(e["end"] - e["start"], 6))
        for e in result["events"]
    ]
    return dict(
        scope="Playback plan only. Track, pitch, onset and duration to 1 microsecond.",
        exact=benchmark.compare(reference, events),
        duration_preserved=result["duration"] == 6,
    )


def validate_study(data):
    frozen = json.loads((BASE / "phases/00-baseline.json").read_text())
    if data["input_sha256"] != frozen["input_sha256"]:
        raise ValueError("The study recording differs from the frozen benchmark input.")
    runs = data["runs"]
    configurations = {(r["demucs"], r["timing"], r["grid"]) for r in runs}
    if len(runs) != 8 or configurations != CONFIGURATIONS:
        raise ValueError("The study requires all eight configurations exactly once.")
    if any(r["exact"]["reference"] != 384 for r in runs):
        raise ValueError("Expected 384 written reference symbols.")


def evaluate(phase):
    if phase not in range(1, 9):
        raise ValueError("Choose a phase between 1 and 8.")
    code = provenance()
    baroque = benchmark.run()
    validate_study(baroque)
    genres = {}
    if phase >= 4:
        from .genre_cases import run

        genres = run(phase)
        if not isinstance(genres, dict) or not genres:
            raise ValueError("Missing genre probes for this phase.")
    report = dict(phase=phase, provenance=code, baroque=baroque, conversion=conversion(), genres=genres)
    if phase >= 7:
        report["playback"] = playback()
    return report


def record(phase):
    report = evaluate(phase)
    body = json.dumps(report, indent=2, allow_nan=False) + "\n"
    OUT.mkdir(exist_ok=True)
    path = OUT / f"{phase:02}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(body)
    temp.replace(path)
    print(f"Phase {phase} · {path.relative_to(ROOT)}")
    print("Baroque study, exact note F1")
    for r in report["baroque"]["runs"]:
        mode = "separated" if r["demucs"] else "mix"
        print(f"{mode:10} {r['timing']:8} 1/{r['grid']:<2} {r['exact']['f1']:.2%}")
    print("Score conversion only", report["conversion"]["exact"])
    if report["genres"]:
        print("Genre probes", ", ".join(report["genres"]))
    if "playback" in report:
        print("Playback timing only", report["playback"]["exact"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", type=int, required=True, choices=range(1, 9))
    record(parser.parse_args().phase)
