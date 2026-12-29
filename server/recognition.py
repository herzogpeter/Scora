"""Shared acoustic timeline for local ensemble decoders. No reference score input."""

import math
from bisect import bisect_right

import numpy as np

from . import alignment, audio
from .ensemble import EnsembleNote, EnsembleScore, Measure
from .profiles import tracks

LINES = ["chamber", "satb", "renaissance", "romantic"]
BAND = ["pop", "rock", "jazz", "folk", "electronic"]
PROFILES = ["piano", "solo", *LINES, *BAND, "orchestra"]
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


def instrumentation(profile, selection=None):
    """Validate the roster before queuing work, and always preserve score order."""
    if profile not in PROFILES:
        raise ValueError("Unsupported recording profile.")
    roster = tracks(profile)
    if selection is None:
        return roster
    if (
        profile != "orchestra"
        or not isinstance(selection, list)
        or not 1 <= len(selection) <= len(roster)
        or any(not isinstance(k, str) for k in selection)
        or len(set(selection)) != len(selection)
        or not set(selection) <= {t.id for t in roster}
    ):
        raise ValueError("Choose one or more different instruments from the orchestral roster.")
    return [t for t in roster if t.id in selection]


def recognize(y, profile, tuning, progress, stereo, split, folder, roster):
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
    if profile == "orchestra":
        from . import orchestral

        return orchestral.detect(frames, y, tuning, roster, stereo)
    if profile in LINES:
        from . import lines

        return lines.detect(frames, y, tuning, profile, stereo)
    return detect(frames, y, tuning, profile)


def separate_tracks(isolated, roster, tuning, length, progress, folder):
    """Decode one synchronized performance per staff, retaining doubles and divisi."""
    from dataclasses import replace

    from .keyboard import candidates

    hits = []
    step = 79 / len(roster)
    for i, track in enumerate(roster):
        signal = isolated(track.id)
        if signal.ndim != 1 or abs(len(signal) - length) > audio.SR * 0.08:
            raise ValueError(f"{track.name} must start with the mix and match its length within 80 ms.")
        if len(signal) < length:
            signal = np.pad(signal, (0, length - len(signal)))
        signal = signal[:length]
        if folder:
            audio.save_wav(folder / ("part-" + track.id + ".wav"), signal)

        def update(percent, message, name=track.name):
            progress(percent, f"{name} · {message}")

        frames = audio.predict(signal, tuning, update, 8 + i * step, 8 + (i + 1) * step)
        hits.extend(
            replace(hit, track=track.id)
            for hit in candidates(frames, signal, tuning)
            if track.low <= hit.pitch <= track.high
        )
        del frames, signal
    return hits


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
    parts=None,
    isolated=None,
    progress=lambda *_: None,
):
    if profile not in PROFILES or not 1 <= subdivision <= 32 or (split and profile not in SPLIT):
        raise ValueError("Choose a supported transcription profile and grid.")
    roster = instrumentation(profile, parts)
    bpm = bpm or audio.estimate_bpm(y)
    template = Measure(meter=meter, bpm=bpm, key=key)
    bars = _bars(y, template, first, align)
    if isolated is not None:
        if profile != "orchestra":
            raise ValueError("Choose the orchestral profile for individual tracks.")
        hits = separate_tracks(isolated, roster, tuning, len(y), progress, folder)
    else:
        hits = recognize(y, profile, tuning, progress, stereo, split, folder, roster)
    progress(90, "Writing measures and ties")
    write_events(bars, hits, subdivision)
    if profile in BAND:
        from .ensemble_harmony import infer
        from .frets import positions

        positions(bars, roster)
        for b in bars:
            b.chords = infer(b, roster)
    return EnsembleScore.model_validate(
        dict(
            title=title,
            profile=profile,
            audio=True,
            tuning=tuning,
            tracks=roster,
            bars=[b.model_dump() for b in bars],
        )
    )
