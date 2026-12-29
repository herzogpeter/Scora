"""Frozen, nonmusical orchestral tests. One generated recording, no source files.

The reference defines independent acoustic events. Only its composite waveform,
the default orchestra profile and the stated clock settings reach the decoder.
Keep this file independent of training, production synthesis and model selection.
"""

from collections import Counter

import numpy as np

from .benchmark import compare
from .genre_bench import compare_events, written_events
from .genre_cases import CLOCK, SECTIONS, SR, Pulse, _checksum

# Relative spectral rolloff, even partial strength, resonant peak, rise time,
# vibrato depth (cents), panorama. These are test signals, not sample emulations.
SOURCES = {
    "fl": (2.3, 0.88, 1800, 0.024, 11, -0.12),
    "ob": (0.93, 0.89, 1590, 0.046, 9, 0.26),
    "cl": (1.12, 0.18, 1230, 0.029, 3, -0.24),
    "bn": (0.98, 0.72, 532, 0.039, 6, 0.34),
    "hn": (1.35, 0.97, 690, 0.054, 5, -0.34),
    "tp": (0.65, 0.95, 2160, 0.016, 8, 0.18),
    "tb": (0.82, 0.96, 1000, 0.034, 2, 0.42),
    "tuba": (1.03, 0.92, 412, 0.063, 3, 0.59),
    "timp": (1.06, 0.89, 270, 0.006, 0, -0.07),
    "hp": (1.51, 0.74, 1010, 0.004, 0, -0.51),
    "vn1": (0.97, 1.1, 2720, 0.039, 22, -0.68),
    "vn2": (1.03, 1.0, 2510, 0.036, 19, -0.42),
    "va": (1.10, 0.96, 1260, 0.046, 21, 0.03),
    "vc": (1.02, 0.84, 840, 0.041, 18, 0.49),
    "db": (1.23, 1.02, 351, 0.052, 14, 0.68),
}
STAVES = tuple(SOURCES)


def attacks(ids, pitches):
    return [Pulse(k, p, i, 0.75) for i, (k, p) in enumerate(zip(ids.split(), pitches, strict=True))]


CASES = {
    "exposed winds": attacks("ob cl bn fl", [66, 66, 50, 80]),
    "exposed brass": attacks("tp tb hn tuba", [72, 55, 55, 34]),
    "decay": attacks("hp timp hp timp", [81, 44, 51, 51]),
    "string entries": attacks("vn2 va vn1 vc", [72, 58, 72, 43]) + [Pulse("db", 36, 0, 3.5)],
    "crossing": [
        Pulse(staff, pitch, i, 0.75)
        for staff, line in [("vn1", [79, 73, 68, 61]), ("vn2", [60, 68, 74, 81])]
        for i, pitch in enumerate(line)
    ],
    "unisons": [
        Pulse(staff, pitch, i, 0.75)
        for i, (pair, pitch) in enumerate(
            [(("ob", "cl"), 68), (("tp", "vn2"), 73), (("vn1", "vn2"), 65), (("vc", "bn"), 47)]
        )
        for staff in pair
    ],
    "staggered attacks": attacks("db db db db", [33, 33, 33, 33])
    + [
        Pulse("fl", 81, 0.25, 2.5),
        Pulse("hn", 51, 0.5, 1.5),
        Pulse("va", 67, 1.5, 1),
        Pulse("tp", 64, 2.25, 1.25),
        Pulse("cl", 74, 2.75, 1),
    ],
    "tutti": [
        Pulse(staff, pitch, 0, 1.5 if staff != "timp" else 0.5)
        for staff, pitch in zip(
            STAVES, [89, 75, 65, 46, 57, 72, 53, 37, 41, 81, 83, 71, 60, 48, 32], strict=True
        )
    ]
    + [Pulse("timp", 41, i, 0.5) for i in (1, 2, 3)],
    "quiet inner lines": attacks("hp hp hp hp", [57, 57, 57, 57])
    + [
        Pulse("vn1", 84, 0, 3.75),
        Pulse("ob", 70, 0.5, 2),
        Pulse("va", 64, 1, 1.75),
        Pulse("vc", 48, 0, 3.5),
    ],
}


def burst(event, n, rng):
    """Acoustic differences are present even in mono at identical pitch and length."""
    slope, even, peak, attack, vibrato, _ = SOURCES[event.staff]
    t = np.arange(n) / SR
    f = 440 * 2 ** ((event.pitch - 69 + rng.uniform(-0.035, 0.035)) / 12)
    phase = 2 * np.pi * rng.uniform(4.4, 6.2) * t + rng.uniform(-np.pi, np.pi)
    theta = 2 * np.pi * f / SR * np.cumsum(2 ** (vibrato * np.sin(phase) / 1200))
    wave = np.zeros(n)
    for k in range(1, 18):
        ratio = k if event.staff != "timp" else (k + 1) / 2
        if ratio * f > 0.47 * SR:
            break
        resonance = np.exp(-0.5 * (np.log2(f * ratio / peak) / 0.41) ** 2)
        gain = (1 + 2.1 * resonance) * (even if k % 2 == 0 else 1) / k**slope
        wave += gain * np.sin(ratio * theta + rng.uniform(-np.pi, np.pi))
    envelope = np.minimum(1, t / attack) * np.minimum(1, (n / SR - t) / 0.033)
    if event.staff in ("hp", "timp"):
        envelope *= np.exp(-t * (3.5 if event.staff == "hp" else 6))
    return envelope * wave / np.sqrt(np.mean(wave**2))


def fixture():
    rng = np.random.default_rng(807311)
    stereo = np.zeros((len(CASES) * SR * 2, 2))
    ref = []
    for i, (case, events) in enumerate(CASES.items()):
        for event in events:
            staff, p, q, d, _ = event
            ref.append((i, q, p, STAVES.index(staff), d))
            a, b = [round((4 * i + x) * SR / 2) for x in (q, q + d)]
            pan = SOURCES[staff][-1]
            gain = rng.uniform(0.83, 1.08) * (1.28 if q == 0 else 1)
            if case == "quiet inner lines" and staff in {"va", "ob"}:
                gain *= 0.28
            stereo[a:b] += gain * burst(event, b - a, rng)[:, None] * np.sqrt([1 - pan, 1 + pan])
    dry = stereo.copy()
    for delay, amount in ((331, 0.11), (508, -0.072), (1297, 0.034)):
        stereo[delay:] += amount * dry[:-delay, ::-1]
    stereo *= 28000 / np.max(np.abs(stereo))
    return np.rint(stereo).astype("float32") / 32768, ref


def measure(y, stereo, ref, decode, *, automatic=False):
    options = dict(CLOCK, bpm=0, align=True) if automatic else dict(CLOCK, align=False)
    score = decode(y, "orchestra", stereo=stereo, **options)
    if tuple(t.id for t in score.tracks) != STAVES:
        raise ValueError("The default orchestral roster changed. Check staff mapping.")
    out = written_events(score)
    section = {STAVES.index(k): name for name, ids in SECTIONS.items() for k in ids}

    def subset(index, key):
        return compare_events((x for x in ref if x[index] == key), (x for x in out if x[index] == key))

    def grouped(xs, name=None):
        return [(i, q, p, section[s], d) for i, q, p, s, d in xs if name is None or section[s] == name]

    def doubled(xs):
        counts = Counter(x[:3] for x in xs)
        return [x[:4] for x in xs if counts[x[:3]] > 1]

    return dict(
        scope="Synthetic single recording. Default 15 parts, supplied meter and tuning. No staff activity hints.",
        input_sha256=_checksum(y if stereo is None else stereo),
        encoding=("Mono" if stereo is None else "Interleaved stereo") + " little-endian float32",
        sample_rate=SR,
        clock=options,
        expected_bpm=CLOCK["bpm"],
        estimated_bpm=score.bars[0].bpm,
        expected_bars=len(CASES),
        estimated_bars=len(score.bars),
        **compare_events(ref, out),
        ideal_staff=compare([x[:3] + x[4:] for x in ref], [x[:3] + x[4:] for x in out]),
        doubled_with_staff=compare(doubled(ref), doubled(out)),
        section_exact=compare(grouped(ref), grouped(out)),
        by_section={name: compare(grouped(ref, name), grouped(out, name)) for name in SECTIONS},
        by_staff={name: subset(3, i)["exact"] for i, name in enumerate(STAVES)},
        by_case={name: subset(0, i) for i, name in enumerate(CASES)},
    )


def run():
    from server.recognition import decode

    stereo, ref = fixture()
    mono = stereo.mean(axis=1)
    return {
        "mono": measure(mono, None, ref, decode),
        "stereo": measure(mono, stereo, ref, decode),
        "automatic": measure(mono, stereo, ref, decode, automatic=True),
    }
