"""Identify short audible intervals worth reviewing, including estimated rests."""

from pathlib import Path

import numpy as np

from .alignment import edges_for
from .music import PARTS, Project, midi, offsets, spell


def check(folder: Path, p: Project):
    path = folder / "evidence.npz"
    findings = []
    if not path.is_file():
        return dict(available=False, findings=[])
    with np.load(path, allow_pickle=False) as src:
        data = {name: src[name] for name in src.files}
    contour = data.get("contour")
    if contour is not None:
        times, freq, quality, rms = contour
        gate = max(0.00008, np.percentile(rms, 95) * 0.007)
    grid = edges_for(p.starts, [b.pulse for b in p.bars], p.ticks)
    # Index event starts once. Look for competing attacks and estimate holes.
    attacks = {}
    for source in ("singing", "ensemble"):
        for event in data.get(source, []):
            t = np.searchsorted(grid, event[0] + 0.025, side="right") - 1
            if 0 <= t < len(grid) - 1 and event[3] > 0.35:
                attacks.setdefault((source, t), []).append(event)
    for i, b in enumerate(p.bars):
        for v, part in enumerate(b.parts):
            for t, n in offsets(part):
                if n.locked:
                    continue
                pos = i * p.ticks + t
                start, end = grid[pos], grid[pos + n.d]
                reason, alternate = "", None
                if v == 0 and contour is not None:
                    a, c = np.searchsorted(times, [start, end])
                    strong = (rms[a:c] >= gate) & (quality[a:c] > 0.8)
                    if n.p != "R" and (a == c or np.percentile(rms[a:c], 90) < gate):
                        reason = "Very quiet vocal stem. Check the full mix for bleed or dropout."
                    elif len(strong) and strong.mean() > 0.6:
                        f = freq[a:c][strong]
                        pitch = round(float(np.median(f)))
                        if 48 <= pitch <= 91 and np.median(abs(f - pitch)) < 0.5:
                            if n.p == "R":
                                reason = "Sustained vocal pitch inside a written rest."
                                alternate = pitch
                            elif abs(pitch - midi(n.p)) >= 2:
                                reason = "Vocal contour disagrees with the written pitch."
                                alternate = pitch
                source = "singing" if v == 0 and "singing" in data else "ensemble"
                if not reason and (n.p == "R" or n.confidence is not None and n.confidence < 0.65):
                    for k in range(pos, pos + n.d):
                        candidates = attacks.get((source, k))
                        if not candidates:
                            continue
                        voices = {
                            midi(other.p)
                            for line in b.parts
                            for tick, other in offsets(line)
                            if tick <= k - i * p.ticks < tick + other.d
                        }
                        for x in sorted(candidates, key=lambda x: -x[3]):
                            pitch = int(x[2])
                            if (
                                pitch in voices
                                or not [(48, 91), (64, 94), (55, 75), (30, 60)][v][0]
                                <= pitch
                                <= [91, 94, 75, 60][v]
                            ):
                                continue
                            if x[4] < 0.4 or x[1] - x[0] < 0.07:
                                continue
                            alternate = pitch
                            reason = (
                                "Unassigned attack during a rest."
                                if n.p == "R"
                                else "Another pitch has independent onset support."
                            )
                            start = grid[k]
                            t = k - i * p.ticks
                            break
                        if reason:
                            break
                if reason:
                    findings.append(
                        dict(
                            bar=i + 1,
                            tick=t,
                            staff=PARTS[v],
                            reason=reason,
                            alternative=spell(alternate, p.key) if alternate else "",
                            seconds=round(float(start), 4),
                            end=round(float(end), 4),
                        )
                    )
    return dict(available=True, findings=findings)
