"""Local acoustic observations for editorial review, not correctness probabilities."""

from pathlib import Path

import numpy as np
from scipy.io import wavfile

from . import instruments
from .audio import SR
from .ensemble import EnsembleScore
from .ensemble_export import PPQ, _collect, _drums, _performed
from .ensemble_metrics import _analysis
from .performance import Hit
from .profiles import INSTRUMENTS


def _edges(pcm, sr, a, b, hz, incoming, outgoing):
    """Compare pitch-specific energy across each boundary, reversing the release.

    The windows straddle each expected transition with a little tolerance for
    microtiming. At a written tie the evidence sought is continuity instead.
    """
    width = min(b - a, round(sr * np.clip(6 / hz, 0.038, 0.096)))
    k = np.arange(width)
    kernel = np.hanning(width) * np.exp(2j * np.pi * k * hz / sr)

    def level(start):
        x = pcm[max(0, start) : min(len(pcm), start + width)]
        return abs(x @ kernel[max(0, -start) : max(0, -start) + len(x)]) / width / 32768

    def contrast(inside, outside, tied):
        lo, hi = min(inside, outside), max(inside, outside)
        if tied:
            return float(lo / max(hi, 1e-5))
        return float(max(0, inside - outside) / max(inside, 1e-5))

    return (
        contrast(level(a), level(a - width), incoming),
        contrast(level(b - width), level(b), outgoing),
    )


def evidence(score: EnsembleScore, folder: Path, index: int, count: int) -> list[dict]:
    """Inspect only selected measures in the saved mono mix. Bar IDs are absolute.

    Staff support compares instrument color to the best local color, so different
    desks using the same program cannot be distinguished. Unsupported colors
    and absent pitch evidence abstain. A missing recording returns no rows.
    """
    stop = min(len(score.bars), index + count)
    if index < 0 or index >= stop:
        return []
    path = Path(folder) / "audio.wav"
    try:
        st = path.stat()
        sr, pitch_support = _analysis(path, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        _, pcm = wavfile.read(path, mmap=True)
    except (OSError, ValueError, EOFError, OverflowError):
        return []

    # Only adjacent bars can supply the other end of a tie at either edge.
    context = score.model_copy(update={"bars": score.bars[max(0, index - 1) : stop + 1]})
    _, incoming, outgoing, *_ = _collect(context)
    timpani = INSTRUMENTS["timp"].program
    tracks = {t.id: t for t in score.tracks if not _drums(t) and t.program != timpani}
    modeled = {INSTRUMENTS[k].program for k in instruments.CLASSES}
    rows = []
    candidates = []
    base = round(sr * score.bars[index].start)
    for i in range(index, stop):
        bar = score.bars[i]
        scale = sr * (bar.end - bar.start) / (PPQ * bar.quarters)
        for n in bar.notes:
            if n.track not in tracks:
                continue
            a = round(sr * bar.start + scale * _performed(bar, n.start + n.offset))
            b = round(sr * bar.start + scale * _performed(bar, n.start + n.duration))
            if a < 0 or b > len(pcm) or b - a < max(32, round(sr * 0.012)):
                continue
            hz = score.tuning * 2 ** ((n.pitch + n.cents / 100 - 69) / 12)
            pitch = pitch_support(a, b, hz)
            if pitch is None:
                continue
            onset, release = _edges(pcm, sr, a, b, hz, n.id in incoming, n.id in outgoing)
            row = dict(
                bar=i,
                id=n.id,
                pitch=float(pitch),
                onset=float(onset * pitch),
                release=float(release * pitch),
                staff=None,
            )
            rows.append(row)
            if sr == SR and pitch > 0.05 and tracks[n.track].program in modeled:
                h = Hit((a - base) / sr, (b - base) / sr, n.pitch, n.track, pitch, cents=n.cents)
                candidates.append((h, row))
    if candidates:
        # Timbre features normalize each note. Keep the mapped slice lazy.
        clip = pcm[base : round(sr * score.bars[stop - 1].end)]
        try:
            votes = instruments.activity([h for h, _ in candidates], clip, score.tuning)
        except (ValueError, OSError, KeyError, EOFError):
            return rows
        for h, row in candidates:
            colors = votes[id(h)]
            row["staff"] = float(instruments.support(colors, tracks[h.track]) / max(colors.values()))
    return rows
