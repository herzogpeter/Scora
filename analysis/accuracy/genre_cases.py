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


def _quartet(strings=False, staggered=False):
    """Prescribed hand-offs, crossings and unisons, including ambiguous assignments."""
    parts = ("vn1", "vn2", "va", "vc") if strings else ("s", "a", "t", "b")
    shape = "bowed" if strings else "vowel"

    def pulse(i, pitch, start, duration):
        return Pulse(parts[i], pitch, start, duration, shape)

    cases = {
        "vertical": [
            pulse(i, p, 0.5 + (i % 2) * 0.5 if staggered else 0.5, 2)
            for i, p in enumerate((80, 69, 60, 41) if strings else (74, 65, 57, 43))
        ],
        "independent releases": [
            pulse(i, p, i * 0.5, 3.75 - i * 0.75) for i, p in enumerate((73, 68, 56, 47))
        ],
        "shared pitch": [
            pulse(0, 67, 0.25, 1.25),
            pulse(1, 67, 1.5, 1.25),
            pulse(2, 67, 2.75, 1.25),
            pulse(3, 42, 0.25, 3.5),
        ],
        "unison": [pulse(i, p, 0.5, 2.5) for i, p in enumerate((69, 69, 62, 45))],
        "upper crossing": [
            pulse(0, 72, 0, 1.5),
            pulse(1, 64, 0, 1.5),
            pulse(0, 64, 1.5, 1.5),
            pulse(1, 72, 1.5, 1.5),
            pulse(2, 55, 0.25, 3),
        ],
        "rearticulation": [
            pulse(0, 75, 0.5, 3),
            pulse(3, 40, 0.5, 3),
            *[pulse(1, 64, 0.5 + i, 1) for i in range(3)],
        ],
    }
    if staggered:
        cases["delayed entries"] = [
            pulse(i, p, (3 - i) * 0.75, 1.5) for i, p in enumerate((70, 61, 52, 43))
        ]
    return Probe(5, parts, cases)


def _romantic():
    def keys(hand, pitches, start, duration):
        return [Pulse(hand, p, start, duration, "struck") for p in pitches]

    return Probe(
        5,
        ("vn1", "rh", "lh"),
        {
            "solo over chord": [
                Pulse("vn1", 81, 0.25, 3, "bowed"),
                *keys("rh", [64, 71], 0.5, 2),
                *keys("lh", [40, 47], 0.5, 2),
            ],
            "shared pitch": [
                Pulse("vn1", 67, 0, 1.5, "bowed"),
                *keys("rh", [67], 1.5, 1.5),
                *keys("lh", [39], 0, 3),
            ],
            "inverted registers": [
                Pulse("vn1", 61, 0.5, 2.5, "bowed"),
                *keys("rh", [76, 82], 0.75, 1),
                *keys("lh", [52], 1.5, 2),
            ],
            "unison": [
                Pulse("vn1", 73, 0.5, 2, "bowed"),
                *keys("rh", [66, 73], 0.5, 2),
                *keys("lh", [44], 0.5, 2),
            ],
            "unequal attacks": [
                *[Pulse("vn1", 70, 0.5 + i, 1, "bowed") for i in range(3)],
                *keys("rh", [61], 1.25, 2),
                *keys("lh", [35], 0, 4),
            ],
        },
    )


def _band(staves, lead, backing, bass, pitches):
    """Prescribe kit events separately from pitched attacks, then superimpose them."""
    parts = staves.split()
    hi, mid, lo = pitches
    colors = {
        "lead": "vowel",
        "reed": "reed",
        "synth": "pulse",
        "pad": "pad",
        "gtr": "pluck",
        "eg": "drive",
        "keys": "struck",
        "bass": "pluck",
        "db": "pluck",
        "sub": "sub",
        "vn1": "bowed",
    }

    def tone(staff, pitch, t, d):
        return Pulse(staff, pitch, t, d, colors[staff])

    def hit(key, t):
        return Pulse("kit", key, t, 0.25, "drum")

    cases = {}
    if "kit" in parts:
        for name, key in (("kick", 36), ("snare", 38), ("closed hat", 42)):
            cases[name] = [hit(key, t) for t in (0.5, 1.25, 3)]
        cases["simultaneous kit"] = [
            hit(key, t) for t, key in [(0, 36), (0, 42), (1, 38), (1, 42), (2.5, 36), (3, 38)]
        ]
    cases["bass register"] = [tone(bass, lo, t, d) for t, d in [(0, 1.5), (1.75, 0.5), (3, 0.75)]]
    cases["riff repetitions"] = [
        tone(backing, mid + delta, t + step, 0.5)
        for t in (0.25, 2.25)
        for step, delta in ((0, 0), (0.75, 5))
    ]
    # A 3:1 pair is representable on the same sixteenth grid used in all probes.
    cases["3 to 1 swing"] = [
        tone(lead, hi, t + step, d) for t in (0, 1, 2) for step, d in ((0, 0.75), (0.75, 0.25))
    ]
    cases["syncopation"] = [tone(backing, mid, t, 0.75) for t in (0.5, 1.75, 2.75)]
    cases["mixed onsets"] = [
        tone(bass, lo, 0, 3),
        tone(backing, mid, 0.25, 2.25),
        tone(lead, hi, 0.75, 2.5),
    ]
    if "keys" in parts and backing != "keys":
        cases["mixed onsets"].extend([tone("keys", p, 1, 1.5) for p in (58, 65)])
    if "kit" in parts:
        cases["mixed onsets"].extend([hit(36, 0), hit(38, 1), hit(42, 1.75), hit(36, 2.5)])
    return Probe(6, tuple(parts), cases)


SECTIONS = {
    "woodwinds": ("fl", "ob", "cl", "bn"),
    "brass": ("hn", "tp", "tb", "tuba"),
    "timpani": ("timp",),
    "harp": ("hp",),
    "strings": ("vn1", "vn2", "va", "vc", "db"),
}


def _orchestra():
    """Concert pitches. Capture register ambiguity separately from simultaneous density."""
    parts = tuple(part for group in SECTIONS.values() for part in group)
    colors = dict(fl="flute", ob="reed", cl="reed", bn="reed", timp="kettle", hp="pluck")
    colors.update(dict.fromkeys(SECTIONS["brass"], "brass"))
    colors.update(dict.fromkeys(SECTIONS["strings"], "bowed"))

    def tone(part, pitch, start=0.5, duration=2.5):
        return Pulse(part, pitch, start, duration, colors[part])

    cases = {}
    for name, pitches in [
        ("woodwinds", [86, 72, 61, 45]),
        ("brass", [58, 74, 49, 31]),
        ("strings", [82, 70, 59, 43, 33]),
    ]:
        cases[name] = [
            tone(part, pitch, i * 0.75, 0.75)
            for i, (part, pitch) in enumerate(zip(SECTIONS[name], pitches, strict=True))
        ]
    cases["pitched attacks"] = [
        tone("hp", 74, 0, 1),
        tone("timp", 41, 1, 1),
        tone("hp", 48, 2, 1.5),
        tone("timp", 48, 2.5, 1),
    ]
    cases["octave doubling"] = [tone("fl", 84), tone("vn1", 72), tone("bn", 48), tone("db", 36)]
    cases["unison"] = [tone("tp", 70), tone("vn2", 70), tone("ob", 78), tone("vc", 44)]
    cases["register exchange"] = [
        tone(part, 65, i, 1) for i, part in enumerate(("cl", "hn", "va", "ob"))
    ]
    cases["low overlap"] = [
        tone(part, pitch, i * 0.5, 2.25)
        for i, (part, pitch) in enumerate([("tuba", 36), ("db", 41), ("bn", 45), ("tb", 49)])
    ]
    pitches = [88, 79, 63, 50, 57, 73, 46, 34, 41, 67, 83, 76, 60, 53, 29]
    cases["tutti"] = [tone(part, pitch) for part, pitch in zip(parts, pitches, strict=True)]
    return Probe(8, parts, cases)


PROBES = {
    "solo": _solo(),
    "piano": _piano(),
    "chamber": _quartet(strings=True),
    "satb": _quartet(),
    "renaissance": _quartet(staggered=True),
    "romantic": _romantic(),
    "pop": _band("lead keys gtr bass kit", "lead", "gtr", "bass", (72, 55, 38)),
    "rock": _band("lead eg bass kit", "lead", "eg", "bass", (67, 52, 33)),
    "jazz": _band("reed keys db kit", "reed", "keys", "db", (69, 60, 41)),
    "electronic": _band("synth pad sub kit", "synth", "pad", "sub", (79, 64, 32)),
    "folk": _band("lead vn1 gtr", "lead", "vn1", "gtr", (74, 62, 45)),
    "orchestra": _orchestra(),
}


def _drum(key, t):
    """Synthetic 125 ms drum test bursts. Label the entire burst as one grid cell."""
    if key == 36:
        # Exponential pitch drop toward 49 Hz.
        return 1.7 * np.exp(-19 * t) * np.sin(2 * np.pi * (49 * t + 2.2 * (1 - np.exp(-55 * t))))
    noise = np.random.default_rng(key).standard_normal(len(t))
    if key == 38:
        return np.exp(-24 * t) * (0.72 * noise + np.sin(2 * np.pi * 186 * t))
    return 0.6 * (noise - np.roll(noise, 1)) * np.exp(-40 * t)


def signal(pulse, size):
    """Isolated sinusoidal partials with a specified attack and release."""
    t = np.arange(size) / SR
    if pulse.shape == "drum":
        return _drum(pulse.pitch, t)
    hz = 440 * 2 ** ((pulse.pitch - 69) / 12)
    phase = 2 * np.pi * hz * t
    if pulse.shape == "vibrato":
        phase += 0.012 * hz / 5.3 * np.sin(2 * np.pi * 5.3 * t)
    if pulse.shape in {"bowed", "vowel"}:
        # Different vibrato rates keep doubled partials from becoming a single
        # louder copy. There is no pan or other explicit channel information.
        tag = sum(map(ord, pulse.staff)) % 11
        speed = 4.6 + 0.15 * tag
        depth = 0.009 if pulse.shape == "vowel" else 0.004
        phase += 0.19 * tag + depth * hz / speed * np.sin(2 * np.pi * speed * t)
    struck = pulse.shape == "struck"
    env = np.minimum(1, t / (0.005 if struck else 0.025))
    env *= np.minimum(1, (size / SR - t) / 0.032)
    if struck:
        env *= np.exp(-1.6 * t)
    if pulse.shape == "kettle":
        # Damped, approximately harmonic membrane modes with a brief attack.
        env = np.minimum(1, t / 0.003) * np.minimum(1, (size / SR - t) / 0.05)
        return env * sum(
            a * np.sin(phase * ratio) * np.exp(-ratio * t * 2)
            for ratio, a in [(1, 1), (1.51, 0.55), (2.04, 0.36), (2.46, 0.15)]
        )
    if pulse.shape in {"pluck", "drive"}:
        env = np.minimum(1, t / 0.004) * np.minimum(1, (size / SR - t) / 0.025) * np.exp(-3 * t)
    if pulse.shape == "pad":
        env *= np.minimum(1, t / 0.09)
    components = np.zeros(size)
    for k in range(1, 10):
        if hz * k >= SR / 2:
            break
        amp = k ** (-1.15 if struck else -1.45)
        if pulse.shape == "bowed":
            amp = k**-0.92
        if pulse.shape == "flute":
            amp = k**-2.5
        if pulse.shape == "brass":
            amp = k**-0.78 * np.minimum(1, t / (k * 0.012))
        if pulse.shape in {"pulse", "reed"}:
            amp = (1 if k % 2 else 0.32 if pulse.shape == "reed" else 0) / k
        if pulse.shape == "sub" and k > 1:
            amp *= 0.15
        if pulse.shape == "vowel":
            amp *= (
                1
                + 3 * np.exp(-(((hz * k - 900) / 250) ** 2))
                + 2 * np.exp(-(((hz * k - 2650) / 350) ** 2))
            )
        components += np.sin(phase * k + k * 0.13) * amp
    if pulse.shape == "drive":
        components = np.tanh(2 * components)
    return env * components


def _render(probe, isolated=False):
    audio = np.zeros(2 * SR * len(probe.cases))
    stems = {part: np.zeros_like(audio) for part in probe.staves} if isolated else {}
    labels = []
    for bar, events in enumerate(probe.cases.values()):
        for pulse in events:
            t, end = pulse.start, pulse.start + pulse.duration
            if not 0 <= t < end <= 4:
                raise ValueError("Keep each test pulse within its own bar.")
            begin, stop = [round((4 * bar + beat) * SR / 2) for beat in (t, end)]
            tone = signal(pulse, stop - begin)
            audio[begin:stop] += tone
            if isolated:
                stems[pulse.staff][begin:stop] += tone
            labels.append((bar, t, pulse.pitch, probe.staves.index(pulse.staff), pulse.duration))
    # Apply the mix gain to each aligned stem, preserving relative levels and silence.
    gain = 28000 / np.max(np.abs(audio))

    def pcm(y):
        return np.rint(y * gain).astype("<i2").astype("float32") / 32768

    return pcm(audio), labels, {part: pcm(y) for part, y in stems.items()}


def fixture(probe):
    waveform, ref, _ = _render(probe)
    return waveform, ref


def _checksum(y):
    return hashlib.sha256(y.astype("<f4", copy=False).tobytes()).hexdigest()


def measure(profile, probe, decode, *, isolated=False):
    waveform, ref, stems = _render(probe, isolated)
    checksum = _checksum(waveform)
    stem_hashes = {part: _checksum(y) for part, y in stems.items()}
    if isolated:
        output = decode(waveform, profile, **CLOCK, isolated=lambda part_id: stems[part_id])
    else:
        output = decode(waveform, profile, **CLOCK)
    if tuple(t.id for t in output.tracks) != probe.staves:
        raise ValueError(f"Check expected staff order for {profile}.")
    est = written_events(output)

    def subset(index, key):
        return compare_events((e for e in ref if e[index] == key), (e for e in est if e[index] == key))

    result = dict(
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
    if isolated:
        result.update(
            scope="Synthetic diagnostic signals with aligned, staff-labeled stems supplied. "
            "Known tempo, meter and tuning. No automatic source separation or human edits.",
            stems_sha256=stem_hashes,
        )
    if profile == "orchestra":
        # Collapse staff identity only inside each section, retaining unison multiplicities.
        section_ids = {part: name for name, parts in SECTIONS.items() for part in parts}

        def section(events, name=None):
            return [
                (bar, t, pitch, section_ids[probe.staves[staff]], d)
                for bar, t, pitch, staff, d in events
                if name is None or section_ids[probe.staves[staff]] == name
            ]

        result["section_exact"] = compare_events(section(ref), section(est))["exact"]
        result["by_section"] = {
            name: compare_events(section(ref, name), section(est, name))["exact"] for name in SECTIONS
        }
    return result


def run(phase):
    from server.recognition import decode

    results = {name: measure(name, p, decode) for name, p in PROBES.items() if phase >= p.first_phase}
    if phase == 8:
        results["orchestra_isolated"] = measure("orchestra", PROBES["orchestra"], decode, isolated=True)
    return results
