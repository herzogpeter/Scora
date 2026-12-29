"""Automatic transcription probes on deterministic test signals, with a known clock.

Each named test occupies an independent two-second window. Labels are prescribed
before synthesis and never passed to recognition. The test signals do not come
from Scora's playback engine or its classifier training generator. They test
specific errors and cannot estimate accuracy on unfamiliar performances.
"""

import hashlib
from typing import NamedTuple

import numpy as np

from .genre_bench import compare_events, written_events

SR = 22050
CLOCK = dict(bpm=120, meter="4/4", tuning=440, subdivision=4)


class Pulse(NamedTuple):
    staff: str
    pitch: int
    start: float
    duration: float
    shape: str = "steady"


class Probe(NamedTuple):
    first_phase: int
    staves: tuple[str, ...]
    cases: dict[str, list[Pulse]]


def _solo():
    return Probe(
        4,
        ("solo",),
        {
            "low": [Pulse("solo", 45, 0.5, 2.5)],
            "mid": [Pulse("solo", 65, 0, 3)],
            "high": [Pulse("solo", 86, 1.25, 1.5)],
            "repeated": [Pulse("solo", 72, n, 1) for n in range(4)],
            "unequal": [Pulse("solo", 56, s, d) for s, d in [(0, 0.5), (1, 1.5), (3.5, 0.25)]],
            "vibrato": [Pulse("solo", 68, 0.25, 3.5, "vibrato")],
        },
    )


def _piano():
    def strike(hand, pitches, start=0, duration=1):
        return [Pulse(hand, p, start, duration, "struck") for p in pitches]

    return Probe(
        4,
        ("rh", "lh"),
        {
            "low dyad": strike("lh", [36, 43], 1, 2),
            "high dyad": strike("rh", [72, 76], 0, 1.5),
            "both hands": strike("lh", [38, 45], 0.5, 2) + strike("rh", [65, 69, 74], 0.5, 2),
            "overlap": strike("lh", [48], 0, 3) + strike("rh", [63], 1, 2.5) + strike("rh", [67], 2),
            "repeated": [Pulse("rh", 77, n / 2, 0.5, "struck") for n in range(1, 7)],
            "staggered": strike("rh", [71, 76], 0.25, 2.5) + strike("lh", [52, 59], 1.5, 2),
        },
    )


PROBES = {"solo": _solo(), "piano": _piano()}


def signal(pulse, size):
    """Isolated sinusoidal partials with a specified attack and release."""
    t = np.arange(size) / SR
    hz = 440 * 2 ** ((pulse.pitch - 69) / 12)
    phase = 2 * np.pi * hz * t
    if pulse.shape == "vibrato":
        phase += 0.012 * hz / 5.3 * np.sin(2 * np.pi * 5.3 * t)
    struck = pulse.shape == "struck"
    env = np.minimum(1, t / (0.005 if struck else 0.025))
    env *= np.minimum(1, (size / SR - t) / 0.032)
    if struck:
        env *= np.exp(-1.6 * t)
    components = np.zeros(size)
    for k in range(1, 10):
        if hz * k >= SR / 2:
            break
        components += np.sin(phase * k + k * 0.13) * k ** (-1.15 if struck else -1.45)
    return env * components


def fixture(probe):
    audio = np.zeros(2 * SR * len(probe.cases))
    labels = []
    for bar, events in enumerate(probe.cases.values()):
        for pulse in events:
            t, end = pulse.start, pulse.start + pulse.duration
            if not 0 <= t < end <= 4:
                raise ValueError("Keep each test pulse within its own bar.")
            begin, stop = [round((4 * bar + beat) * SR / 2) for beat in (t, end)]
            audio[begin:stop] += signal(pulse, stop - begin)
            labels.append((bar, t, pulse.pitch, probe.staves.index(pulse.staff), pulse.duration))
    pcm = np.rint(audio * (28000 / np.max(np.abs(audio)))).astype("<i2")
    return pcm.astype("float32") / 32768, labels


def measure(profile, probe, decode):
    waveform, ref = fixture(probe)
    checksum = hashlib.sha256(waveform.astype("<f4", copy=False).tobytes()).hexdigest()
    output = decode(waveform, profile, **CLOCK)
    if tuple(t.id for t in output.tracks) != probe.staves:
        raise ValueError(f"Check expected staff order for {profile}.")
    est = written_events(output)

    def subset(index, key):
        return compare_events((e for e in ref if e[index] == key), (e for e in est if e[index] == key))

    return dict(
        scope="Synthetic diagnostic signals only. Known tempo, meter and tuning. No human edits.",
        input_sha256=checksum,
        encoding="Mono little-endian float32",
        sample_rate=SR,
        clock=CLOCK,
        expected_bars=len(probe.cases),
        estimated_bars=len(output.bars),
        **compare_events(ref, est),
        by_staff={name: subset(3, i)["exact"] for i, name in enumerate(probe.staves)},
        by_case={name: subset(0, i) for i, name in enumerate(probe.cases)},
    )


def run(phase):
    from server.recognition import decode

    return {name: measure(name, p, decode) for name, p in PROBES.items() if phase >= p.first_phase}
