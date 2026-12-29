"""Local notation hints and one shared playback plan for audio and MIDI."""

from .music import DURATIONS, LETTERS, Bar, Project, degree, midi, offsets, signature

REASONS = {
    "trill": "Rapid alternation with the upper neighbor returns to the principal.",
    "turn": "Upper and lower neighbors circle the same principal pitch.",
    "mordent": "A brief lower neighbor separates two statements of the same pitch.",
    "appoggiatura": "An accented short note resolves by step into a longer note.",
}


def classify(run, tick):
    if any(n.d > 2 for n in run[:-1]):
        return
    pitches = [n.p for n in run]
    if any(
        abs(degree(a) - degree(b)) != 1 or abs(midi(a) - midi(b)) not in (1, 2)
        for a, b in zip(pitches, pitches[1:])
    ):
        return
    principal = degree(pitches[-1])
    contour = [degree(p) - principal for p in pitches]
    if (
        len(run) >= 4
        and pitches[-2] != pitches[-1]
        and contour[-2] == 1
        and all(p == q for p, q in zip(pitches, pitches[2:]))
    ):
        return "trill"
    if contour == [1, 0, -1, 0] and pitches[1] == pitches[3]:
        return "turn"
    if contour == [0, -1, 0] and pitches[0] == pitches[2]:
        return "mordent"
    if len(run) == 2 and tick % 2 == 0 and run[0].d < run[1].d:
        return "appoggiatura"


def detect(bar: Bar) -> list[dict]:
    """Conservative, non-overlapping candidates. Last note is the principal."""
    found = []
    for part, notes in enumerate(bar.parts):
        used = 0
        for index, (tick, n) in enumerate(offsets(notes)):
            if index < used or n.p == "R" or n.ornament or n.d > 2:
                continue
            run = []
            for other in notes[index:]:
                if other.p == "R" or other.ornament:
                    break
                run.append(other)
            for count in range(len(run), 1, -1):
                if sum(bool(x.lyric) for x in run[:count]) > 1:
                    continue
                if sum(x.d for x in run[:count]) not in DURATIONS:
                    continue
                kind = classify(run[:count], tick)
                if kind:
                    found.append(
                        dict(part=part, index=index, kind=kind, count=count, reason=REASONS[kind])
                    )
                    used = index + count
                    break
    return found


def neighbor(pitch, key, step=1):
    octave, letter = divmod(degree(pitch) + step, 7)
    name = LETTERS[letter]
    return name + signature(key).get(name, "") + str(octave)


def grace_pitch(note, key):
    return note.grace or neighbor(note.p, key)


def subdivisions(note, key, style, seconds, custom=(9, 0.5)):
    """Return successive pitches and proportions of the available duration."""
    base = midi(note.p)
    if not note.ornament:
        return [(base, 1.0)]
    up = midi(neighbor(note.p, key))
    down = midi(neighbor(note.p, key, -1))
    rate, lean = {"custom": custom, "restrained": (6, 0.25), "measured": (9, 0.5), "florid": (12, 0.4)}[
        style
    ]
    if note.ornament == "appoggiatura":
        return [(midi(grace_pitch(note, key)), lean), (base, 1 - lean)]
    if note.ornament == "trill":
        pairs = max(2, min(32, round(seconds * rate / 2)))
        return [(up, 0.5 / pairs), (base, 0.5 / pairs)] * pairs
    lead = [up, base, down] if note.ornament == "turn" else [base, down]
    length = min(1 / (len(lead) + 1), 1 / (rate * max(0.001, seconds)))
    return [(pitch, length) for pitch in lead] + [(base, 1 - length * len(lead))]


def performance(p: Project, i: int) -> list[tuple[int, float, float, int]]:
    """Apply onset shifts to successive boundaries, then divide for ornaments."""
    b = p.bars[i]
    pulse = [0, *b.pulse, 1]

    def sec(t):
        x = t / p.ticks * (len(pulse) - 1)
        j = min(int(x), len(pulse) - 2)
        return (p.starts[i + 1] - p.starts[i]) * (pulse[j] + (x - j) * (pulse[j + 1] - pulse[j]))

    events = []
    for v, part in enumerate(b.parts):
        edges = [t + (n.shift if t else 0) for t, n in offsets(part)] + [p.ticks]
        for note, start, end in zip(part, edges, edges[1:]):
            if note.p == "R":
                continue
            plan = subdivisions(
                note,
                p.key,
                p.ornament_style,
                sec(end) - sec(start),
                (p.ornament_rate, p.ornament_lean / 100),
            )
            t = start
            for j, (pitch, ratio) in enumerate(plan):
                next_t = end if j == len(plan) - 1 else t + (end - start) * ratio
                events.append((v, t, next_t - t, pitch))
                t = next_t
    return events
