"""Original diagnostic study with deliberate errors. No external score or recording."""

import numpy as np

from .music import Bar, Note, Project, harmony, midi, offsets, suggested

# Two half-bar sonorities. Letter spelling is retained for the continuo checks.
STUDY = """
D5 A4 F4 D3 | C#5 A4 E4 A2
D5 A4 F4 D3 | D5 A4 F4 F3
G5 Bb4 D4 G3 | E5 A4 C#4 A3
F5 A4 D4 D3 | F5 A4 C4 F3
E5 G4 C4 C3 | E5 G4 C4 C3
F5 A4 C4 F3 | F5 Bb4 D4 Bb2
E5 G4 C4 C3 | E5 C5 E4 A2
D5 Bb4 F4 Bb2 | E5 G4 C4 E3
F5 A4 C4 A3 | F5 A4 D4 D3
E5 G4 Bb3 E3 | E5 A4 C#4 A2
F5 A4 D4 D3 | F5 A4 D4 F3
E5 A4 C4 A2 | E5 G4 C4 C3
C5 F4 A3 F3 | C5 E4 G3 E3
D5 F4 A3 D3 | C#5 E4 A3 A2
D5 F4 A3 D3 | D5 F4 A3 F3
E5 G4 C4 C3 | F5 Bb4 D4 Bb2
E5 A4 C4 A2 | E5 G4 C4 C3
F5 A4 C4 F3 | E5 G4 Bb3 G3
F5 A4 C4 A3 | F5 A4 D4 D3
E5 A4 C#4 A2 | E5 A4 C#4 A2
F5 A4 D4 D3 | D5 Bb4 G4 G2
D5 Bb4 F4 Bb2 | C#5 G4 E4 C#3
F5 A4 D4 D3 | E5 A4 C4 A2
F5 A4 D4 D3 | F5 A4 D4 D3
"""


def study():
    from .music import spell

    bars = []
    key = "D minor"
    for index, row in enumerate(STUDY.strip().splitlines()):
        a, b = (side.split() for side in row.split("|"))
        parts, slurs = [], []
        for j, (p, q) in enumerate(zip(a, b)):

            def adorn(x, pattern):
                scale = [v for v in range(46, 90) if v % 12 in [0, 2, 4, 5, 7, 9, 10]]
                pos = min(range(len(scale)), key=lambda i: abs(scale[i] - midi(x)))
                return [
                    Note(p=x if not step else spell(scale[pos + step], key), d=d) for step, d in pattern
                ]

            if index == 23:
                notes = [Note(p=p, d=16)]
            elif j == 3:
                notes = (
                    [Note(p=p, d=8), Note(p=q, d=8)]
                    if index % 3 == 0
                    else [Note(p=p, d=4), Note(p=p, d=4), Note(p=q, d=4), Note(p=q, d=4)]
                )
            else:
                patterns = [
                    [(0, 8)],
                    [(0, 4), (1, 2), (0, 2)],
                    [(0, 2), (-1, 2), (0, 4)],
                    [(0, 2), (1, 2), (2, 2), (1, 2)],
                    [(0, 6), (-1, 2)],
                    [(0, 4), (0, 4)],
                ]
                left = [[4, 0, 2, 1], [3, 1, 0, 2], [0, 5, 5, 0]][j][index % 4]
                right = [[1, 2, 0, 4], [0, 3, 1, 3], [5, 0, 5, 0]][j][index % 4]
                notes = adorn(p, patterns[left]) + adorn(q, patterns[right])
                if j == 0 and left in (1, 2, 4):
                    slurs.append((0, 0, len(patterns[left]) - 1))
                if j == 0 and right in (1, 2, 4):
                    slurs.append((0, len(patterns[left]), len(notes) - 1))
            parts.append(notes)
        bar = Bar(parts=parts, slurs=slurs)
        bar.figures = {t: f for t, f in suggested(bar, key).items() if t % 8 == 0}
        bars.append(bar)
    bars[8].figures[8] = "6"
    bars[21].figures.pop(8, None)
    bpm = 72
    starts = [i * 240 / bpm for i in range(len(bars) + 1)]
    return Project(
        id="study",
        title="Ombra di sera",
        key=key,
        bpm=bpm,
        tuning=415,
        meter="4/4",
        bars=bars,
        starts=starts,
        duration=starts[-1],
    )


def render_reference(p, sr=22050):
    """Generate a fixed reference take, independent of later notation edits."""
    mix = np.zeros(round(sr * p.duration))
    rng = np.random.default_rng(279)

    def tone(m, start, length, part):
        pos = round(sr * start)
        n = min(round(sr * (length + 0.16)), len(mix) - pos)
        t = np.arange(n) / sr
        hz = p.tuning * 2 ** ((m - 69) / 12)
        width = [0.015, 0.007, 0.006, 0.004, 0.0002][part]
        vib = np.sin(2 * np.pi * rng.uniform(4.8, 6.2) * t + rng.uniform(0, 6)) * (1 - np.exp(-12 * t))
        phase = np.cumsum(
            (1 + width * vib - 0.024 * np.exp(-42 * t) + 0.002 * np.sin(7 * t)) * 2 * np.pi * hz / sr
        )
        envelope = np.minimum(1, t / [0.08, 0.055, 0.052, 0.06, 0.004][part]) * np.exp(
            -np.maximum(t - length * 0.93, 0) * 22
        )
        envelope *= np.exp(-[0.56, 1.05, 0.65, 1.2, 0][part] * t) * (1 + 0.09 * np.sin(20 * t))
        if part == 4:
            envelope *= np.exp(-3 * t)
        amp = [0.8, 0.43, 0.31, 0.56, 0.22][part] * rng.uniform(0.65, 1.18)
        sig = np.zeros(n)
        for h in range(1, min(25, int(8800 / hz))):
            a = h ** (-1.05 if part != 4 else -0.79)
            if part == 0:
                a *= (
                    0.34
                    + 1.5 * np.exp(-(((h * hz - 800) / 300) ** 2))
                    + 0.4 * np.exp(-(((h * hz - 2550) / 430) ** 2))
                )
            sig += a * np.sin(h * phase + rng.uniform(0, 6))
        mix[pos : pos + n] += amp * envelope * (sig + rng.normal(0, 0.032, n))

    for i, b in enumerate(p.bars):
        unit = (p.starts[i + 1] - p.starts[i]) / p.ticks
        for j, part in enumerate(b.parts):
            for t, n in offsets(part):
                if n.p != "R":
                    tone(midi(n.p), p.starts[i] + unit * t, n.d * unit, j)
        for t, d, notes in harmony(b, p.key):
            for z, m in enumerate(notes):
                tone(m, p.starts[i] + unit * t + 0.014 * z, d * unit, 4)
    for delay, gain in [(0.041, 0.18), (0.079, 0.13), (0.121, 0.11), (0.151, 0.09), (0.211, 0.07)]:
        n = int(sr * delay)
        mix[n:] += gain * mix[:-n]
    t = np.arange(len(mix)) / sr
    mix *= 0.78 + 0.16 * np.cos(1.35 * t) + 0.1 * np.cos(3.81 * t) + 0.06 * np.cos(9 * t)
    # Short, diffuse reflections in the reference take.
    from scipy.signal import fftconvolve

    hall = rng.normal(0, 0.0043, sr) * np.exp(-np.arange(sr) * 7 / sr)
    mix += fftconvolve(mix, hall)[: len(mix)]
    return (mix / np.max(abs(mix)) * 0.95).astype("float32")
