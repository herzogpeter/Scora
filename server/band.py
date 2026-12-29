"""Local role assignment for popular, jazz, traditional and electronic ensembles.

Separated stems provide independent evidence for vocal and bass roles. In a
mix, foreground assignments compete with a polyphonic accompaniment option.
Notes assigned by timbre alone stay low confidence for editorial review.
"""

from dataclasses import replace

import numpy as np

from . import audio, keyboard, lines, profiles
from .legato import smooth
from .performance import Hit

BANDS = {"pop", "rock", "jazz", "folk", "electronic"}
FRONT = {
    "pop": ("lead", "bass"),
    "rock": ("lead", "bass"),
    "jazz": ("reed", "db"),
    "folk": ("lead", "vn1"),
    "electronic": ("synth", "sub"),
}


def _independent(notes, src, tuning):
    """Suppress weak upper partials only when envelopes and releases agree."""
    for group in lines.clusters(notes):
        for high in group:
            aliases = [
                low
                for low in group
                if high.pitch - low.pitch in {12, 19, 24, 28}
                and low.confidence > high.confidence + 0.09
                and abs(low.end - high.end) < 0.05
            ]
            if not aliases or high.end - high.start < 0.18:
                yield high
                continue
            a = round(max(h.start for h in [high, *aliases]) * audio.SR)
            b = round(min(h.end for h in [high, *aliases]) * audio.SR)
            width = min(2048, (b - a) // 2)
            if width < 512:
                yield high
                continue
            offsets = np.linspace(a, b - width, 4).astype(int)
            window = src[offsets[:, None] + np.arange(width)] * np.hanning(width)

            def level(h):
                hz = tuning * 2 ** ((h.pitch - 69) / 12)
                return abs(window @ np.exp(2j * np.pi * hz * np.arange(width) / audio.SR))

            upper = level(high)
            for low in aliases:
                ratio = upper / np.maximum(1e-7, level(low))
                if 0.02 < ratio.mean() < 0.44 and ratio.std() < 0.13 * ratio.mean():
                    break
            else:
                yield high


def _pitched(src, tuning, progress, lo, hi):
    if not len(src) or np.max(np.abs(src)) < 1e-5:
        return []
    frames = audio.predict(src, tuning, progress, lo, hi)
    notes = keyboard.candidates(frames, src, tuning)
    return sorted(_independent(notes, src, tuning), key=lambda h: (h.start, h.pitch))


def _stem(src, tuning, progress, lo, hi, part):
    """A separated part may contain leakage, so keep range and continuity checks."""
    notes = _pitched(src, tuning, progress, lo, hi)
    if part.family == "voice":
        notes = smooth(notes, src, tuning)
    return lines.assign(notes, [part], src, tuning, ordered=False)


def _foreground(notes, roles, backing, tuning, stereo):
    # Relative rank within a near-simultaneous attack helps distinguish a
    # moving melody or bass from identical pitches in the middle of a chord.
    rank = {}
    for group in lines.clusters(notes):
        for position, hit in enumerate(group):
            rank[hit.start, hit.pitch] = position, len(group)

    def prior(part, h, c):
        i, count = rank[h.start, h.pitch]
        if part.family == "bass":
            # Above the bass register, prefer keyboard/guitar unless the
            # part is clearly separated from the rest of the accompaniment.
            if h.pitch > 55 or i < count - 1:
                return np.inf
            return 0.18 * max(0, h.pitch - 44) + 0.48 * abs(c.pan) + 0.22 * c.brightness
        if h.end - h.start < 0.07:
            return np.inf
        sustain = c.sustain
        far = abs(c.pan)
        lead_cost = 0.48 + 1.65 * (1 - sustain) + 0.62 * far + 0.44 * i
        if part.id == "vn1":
            # A bowed line may be off-center and occupy a higher register.
            return 0.72 + 1.7 * (1 - sustain) - 0.45 * c.brightness + 0.32 * i
        if part.id == "synth":
            # The electronic template separates a top line from the pad.
            return 0.52 + 0.89 * i + 0.23 * far + 0.55 * max(0, h.end - h.start - 1.0)
        if part.id == "reed":
            return lead_cost - 0.30 * c.brightness
        return lead_cost + 0.35 * c.brightness + 0.07 * max(0, 54 - h.pitch)

    centers = {"lead": 64, "reed": 64, "vn1": 73, "bass": 39, "db": 39, "sub": 37, "synth": 72}
    selected = lines.assign(
        notes, roles, backing, tuning, stereo, centers=centers, prior=prior, ordered=False
    )
    used = {(h.start, h.pitch) for h in selected}
    return (
        [replace(h, confidence=h.confidence * 0.84) for h in selected],
        [h for h in notes if (h.start, h.pitch) not in used],
    )


def _comping(notes, profile, tracks, backing, tuning, stereo):
    """Keep chord members together where possible, preserving their durations."""
    targets = {"pop": "keys", "jazz": "keys", "rock": "eg", "folk": "gtr", "electronic": "pad"}
    for group in lines.clusters(notes, tolerance=0.065):
        strum = max(h.start for h in group) - min(h.start for h in group)
        for hit in group:
            target = targets[profile]
            certainty = 0.85
            if profile == "pop":
                # In an unlabelled backing stem a staggered, bright, plucked
                # attack favors guitar. Sustained, broad chords favor keys.
                color = lines.features(hit, backing, tuning, stereo)
                guitar = (
                    0.9 * color.brightness
                    + 0.6 * (1 - color.sustain)
                    + 0.38 * (strum > 0.025)
                    + 0.21 * abs(color.pan)
                    - 0.42 * (len(group) > 6)
                )
                if 40 <= hit.pitch <= 88 and guitar > 0.83:
                    target = "gtr"
                certainty = 0.51 + min(0.26, abs(guitar - 0.83))
            track = tracks[target]
            if track.low <= hit.pitch <= track.high:
                yield replace(hit, track=target, confidence=hit.confidence * certainty)


def _leakage_filter(notes, isolated):
    """Avoid reporting the same attack again through a residual stem."""
    by_pitch = {}
    for hit in isolated:
        by_pitch.setdefault(hit.pitch, []).append(hit.start)
    arrays = {k: np.sort(values) for k, values in by_pitch.items()}
    kept = []
    for hit in notes:
        times = arrays.get(hit.pitch)
        if times is not None:
            index = np.searchsorted(times, hit.start - 0.062)
            if index < len(times) and times[index] <= hit.start + 0.062:
                continue
        kept.append(hit)
    return kept


def detect(y, tuning, profile, stereo=None, stems=None, progress=lambda *_: None) -> list[Hit]:
    """Assign sounding pitches once. Do not invent doubles or percussion in folk."""
    if profile not in BANDS:
        raise ValueError("Choose pop, rock, jazz, folk or electronic.")
    tracks = {part.id: part for part in profiles.tracks(profile)}
    roles = [tracks[key] for key in FRONT[profile]]
    selected = []
    if stems is None:
        backing = y
        begin = 8
    else:
        backing = stems["other"]
        for i, (source, family) in enumerate((("vocals", "voice"), ("bass", "bass"))):
            role = next((part for part in roles if part.family == family), None)
            if role is None:
                # Instrumental profiles can have pitched material in a
                # generic separator's vocal channel, or no dedicated bass.
                backing = backing + stems[source]
            else:
                selected.extend(_stem(stems[source], tuning, progress, 46 + 10 * i, 56 + 10 * i, role))
                roles.remove(role)
        begin = 66
        # Stereo evidence belongs to the full mix and may point toward a
        # different instrument than the one left in the mono backing stem.
        stereo = None

    candidates = _pitched(backing, tuning, progress, begin, 80)
    progress(81, "Tracing melody, bass and accompaniment")
    candidates = _leakage_filter(candidates, selected)
    if roles:
        extra, candidates = _foreground(candidates, roles, backing, tuning, stereo)
        selected.extend(extra)
    selected.extend(_comping(candidates, profile, tracks, backing, tuning, stereo))
    if "kit" in tracks:
        from .percussion import drums

        progress(85, "Locating kit attacks")
        selected.extend(drums(y if stems is None else stems["drums"], isolated=stems is not None))
    return sorted(selected, key=lambda h: (h.start, h.track, h.pitch))
