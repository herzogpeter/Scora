"""Compare the learned and DSP paths on a separate seed family in-memory."""

import json
from collections import Counter

import numpy as np

from server import audio
from server.music import grid, midi, offsets

from .exercises import render


def written(roll, attacks):
    prev = [0] * 4
    result = Counter()
    start = [0] * 4
    for t, row in enumerate(np.vstack([roll, np.zeros(4)])):
        for v, n in enumerate(row):
            if n != prev[v] or t < len(roll) and attacks[t, v]:
                if prev[v]:
                    result[(v, start[v], int(prev[v]), t - start[v])] += 1
                start[v] = t
                prev[v] = n
    return result


def score(bars):
    pitches = []
    attacks = []
    prior = [False] * 4
    for bar in bars:
        pitches.extend([[midi(n) or 0 for n in chord] for chord in zip(*grid(bar))])
        hits = np.zeros((16, 4), dtype=int)
        for v, part in enumerate(bar.parts):
            for t, n in offsets(part):
                if not prior[v]:
                    hits[t, v] = midi(n.p) or 0
                prior[v] = n.tie
        attacks.extend(hits)
    return written(np.array(pitches), np.array(attacks))


def run():
    result = {
        "seeds": [20000, 20031],
        "scope": "Generated signals with simulated vocal leakage or no separation. No Demucs. Uniform written grid.",
    }
    totals = np.zeros((2, 4, 3))
    for seed in range(20000, 20032):
        y, v, targets, attacks, edges, tuning = render(seed)
        ref = written(targets, attacks)
        if seed % 2:
            v = v + 0.1 * (y - v)
            y = y - v

        def predict(x):
            return audio.predict(x, tuning, lambda *_: None, 0, 1)

        inst = predict(y)
        vox = predict(v) if seed % 2 else None
        for j in (0, 1):
            starts = edges[::16]
            bars = audio.quantize(
                inst,
                vox,
                3,
                16,
                edges[1],
                1,
                "C major",
                starts=starts,
                audio=y,
                tuning=tuning,
                trained=bool(j),
            )
            estimated = score(bars)
            for col, events in enumerate((estimated, ref, estimated & ref)):
                for key, count in events.items():
                    totals[j, key[0], col] += count
    for data, name in zip(totals, ("without", "with")):
        result[name] = dict(
            per_staff_f1=(2 * data[:, 2] / (data[:, 0] + data[:, 1])).tolist(),
            f1=float(2 * data[:, 2].sum() / data[:, :2].sum()),
        )
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
