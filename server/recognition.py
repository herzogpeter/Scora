"""Shared acoustic timeline for local ensemble decoders. No reference score input."""

import math
from bisect import bisect_right

import numpy as np

from . import alignment, audio
from .ensemble import EnsembleNote, EnsembleScore, Measure
from .profiles import tracks

LINES = ["chamber", "satb", "renaissance", "romantic"]
BAND = ["pop", "rock", "jazz", "folk", "electronic"]
PROFILES = ["piano", "solo", *LINES, *BAND]
SPLIT = BAND


def _bars(y, template, first, align):
    duration = len(y) / audio.SR
    seconds = template.quarters * 60 / template.bpm
    count = math.ceil((duration - first) / seconds - 1e-6)
    if not (1 <= count <= 4000 and 0 <= first <= duration - 0.1):
        raise ValueError("Check the first beat, duration and meter. At most 4,000 bars are supported.")
    starts = [first + i * seconds for i in range(count + 1)]
    if align and count > 1:
        if template.meter in {"2/4", "3/4", "4/4", "6/8"}:
            starts, _ = alignment.fit_recording(y, audio.SR, template.bpm, template.meter, first)
        else:
            starts[-1] = duration
            starts, _ = alignment.align(y, audio.SR, starts, int(template.meter.split("/")[0]))
    return [
        template.model_copy(deep=True, update={"start": a, "end": b})
        for a, b in zip(starts, starts[1:])
    ]


def write_events(bars, hits, division):
    """Round each endpoint once, then split across measures with outgoing ties."""
    boundaries = [b.start for b in bars] + [bars[-1].end]
    units = [0]
    for b in bars:
        units.append(units[-1] + b.quarters)

    def position(sec):
        i = max(0, min(len(bars) - 1, bisect_right(boundaries, sec) - 1))
        u = bars[i].quarters * (sec - boundaries[i]) / (boundaries[i + 1] - boundaries[i])
        return units[i] + min(bars[i].quarters, max(0, math.floor(u * division + 0.5) / division))

    seen = set()
    for h in sorted(hits, key=lambda e: (e.start, -e.confidence)):
        if h.end <= boundaries[0] or h.start >= boundaries[-1] or h.end <= h.start:
            continue
        a = position(h.start)
        b = min(units[-1], max(position(h.end), a + 1 / division))
        key = h.track, h.voice, h.pitch, a
        if key in seen:
            continue
        seen.add(key)
        while a < b - 1e-7:
            j = bisect_right(units, a) - 1
            endpoint = min(units[j + 1], b)
            bars[j].notes.append(
                EnsembleNote(
                    track=h.track,
                    voice=h.voice,
                    pitch=h.pitch,
                    start=a - units[j],
                    duration=endpoint - a,
                    tie=b > endpoint + 1e-7,
                    velocity=h.velocity,
                    confidence=round(float(np.clip(h.confidence, 0, 0.99)), 3),
                    technique=h.technique,
                    cents=h.cents,
                    tuplet=division if division & (division - 1) else 0,
                )
            )
            a = endpoint


def recognize(y, profile, tuning, progress, stereo, split, folder):
    from .keyboard import detect

    if profile in BAND:
        from . import band, stems

        separated = stems.isolate(y, stereo, progress) if split else None
        if folder and separated:
            for name, data in separated.items():
                audio.save_wav(folder / (name + ".wav"), data)
        return band.detect(y, tuning, profile, stereo, separated, progress)
    frames = audio.predict(y, tuning, progress, 8, 75)
    progress(76, "Tracking attacks and assigning staves")
    if profile in LINES:
        from . import lines

        return lines.detect(frames, y, tuning, profile, stereo)
    return detect(frames, y, tuning, profile)


def decode(
    y,
    profile,
    bpm=120,
    meter="4/4",
    tuning=440,
    subdivision=4,
    *,
    key="C major",
    first=0,
    title="Recording",
    align=False,
    folder=None,
    stereo=None,
    split=False,
    progress=lambda *_: None,
):
    if profile not in PROFILES or not 1 <= subdivision <= 32 or (split and profile not in SPLIT):
        raise ValueError("Choose a supported transcription profile and grid.")
    bpm = bpm or audio.estimate_bpm(y)
    template = Measure(meter=meter, bpm=bpm, key=key)
    bars = _bars(y, template, first, align)
    hits = recognize(y, profile, tuning, progress, stereo, split, folder)
    progress(90, "Writing measures and ties")
    write_events(bars, hits, subdivision)
    if profile in BAND:
        from .ensemble_harmony import infer
        from .frets import positions

        parts = tracks(profile)
        positions(bars, parts)
        for b in bars:
            b.chords = infer(b, parts)
    return EnsembleScore.model_validate(
        dict(
            title=title,
            profile=profile,
            audio=True,
            tuning=tuning,
            tracks=tracks(profile),
            bars=[b.model_dump() for b in bars],
        )
    )
