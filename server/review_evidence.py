"""Compact scoped support for an explicitly requested second opinion."""

from collections import Counter

import numpy as np

from .alignment import edges_for
from .music import grid, midi, offsets, spell


def repeated_patterns(p, start, end):
    """Summarize alternatives only at a selected location.

    Similarity is based on the three *other* parts. No identifying titles,
    positions or complete bars from elsewhere are exposed.
    """
    if len(p.bars) < 3:
        return []
    matrix = np.array([[[midi(n) or 0 for n in line] for line in grid(b)] for b in p.bars], np.int16)
    hints = []
    for i in range(start, end + 1):
        match = (matrix == matrix[i]) & (matrix != 0)
        count = match.sum(axis=2)
        available = np.maximum((matrix != 0).sum(axis=2), (matrix[i] != 0).sum(axis=1))
        for v, part in enumerate(p.bars[i].parts):
            supporting = np.arange(4) != v
            denominator = available[:, supporting].sum(axis=1)
            agreement = count[:, supporting].sum(axis=1) / denominator.clip(min=1)
            agreement[start : end + 1] = 0
            eligible = (agreement >= 0.8) & (denominator >= p.ticks)
            if not eligible.any():
                continue
            for t, n in offsets(part):
                if n.locked or (n.confidence is not None and n.confidence >= 0.8):
                    continue
                alt = Counter(int(x) for x in matrix[eligible, v, t] if x != (midi(n.p) or 0))
                if alt:
                    pitch, num = alt.most_common(1)[0]
                    hints.append(
                        dict(
                            bar=i + 1,
                            part=v,
                            tick=t,
                            alternative=spell(pitch, p.key) if pitch else "R",
                            votes=num,
                            similar=int(eligible.sum()),
                        )
                    )
    return sorted(hints, key=lambda x: -x["votes"])[:20]


def contextual(payload, folder=None):
    p = payload.project
    result = {
        "repeat_hints": repeated_patterns(p, payload.index, payload.end),
        "interpretation": "Candidates and similar-bar suggestions are provisional. Respect intentional variations and protected readings.",
    }
    if not payload.audio or folder is None or not (folder / "evidence.npz").exists():
        return result
    lo, hi = p.starts[payload.index], p.starts[payload.end + 1]
    edges = edges_for(p.starts, [b.pulse for b in p.bars], p.ticks)
    with np.load(folder / "evidence.npz", allow_pickle=False) as data:
        for group in ["singing", "ensemble"]:
            if group not in data:
                continue
            events = data[group]
            events = events[(events[:, 0] < hi) & (events[:, 1] > lo) & (events[:, 3] >= 0.24)]
            events = events[np.argsort(-events[:, 3])[:112]]
            readings = []
            for a, b, n, q, attack, *others in events[np.argsort(events[:, 0])]:
                t = max(
                    payload.index * p.ticks,
                    min(
                        (payload.end + 1) * p.ticks - 1,
                        int(np.searchsorted(edges, max(a, lo), side="right")) - 1,
                    ),
                )
                readings.append(
                    dict(
                        bar=t // p.ticks + 1,
                        tick=t % p.ticks,
                        onset_s=round(float(max(a, lo) - lo), 3),
                        end_s=round(float(min(hi, b) - lo), 3),
                        pitch=spell(int(n), p.key),
                        support=round(float(q), 2),
                        attack=round(float(attack), 2),
                        concurrent=[
                            spell(int(other), p.key)
                            for other in others
                            if other != n and 30 <= other <= 94
                        ],
                    )
                )
            result[group] = readings
    return result
