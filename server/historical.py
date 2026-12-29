"""Narrow comparisons with historical teaching examples for written voices."""

from .music import ACC, PARTS, degree, parse_figure, signature
from .rules import FUX, GASPARINI, check, finding


@check(
    "Voice leading",
    "Fux",
    "Gradus ad Parnassum (1725)",
    "First species · first lesson, discussion of fig. 10",
    FUX + "02-first-species-counterpoint-note-against-note/",
    "Compare consecutive soprano attacks across barlines. Flag a leap of six semitones spanning four letter names in either direction. A rest interrupts the comparison. This strict vocal exercise is a prompt for listening in opera.",
    1,
)
def vocal_fourth(p, seq):
    previous = None
    for s in seq:
        if 0 not in s.attack:
            continue
        if (
            previous
            and s.notes[0] is not None
            and abs(previous.notes[0] - s.notes[0]) == 6
            and abs(degree(previous.pitches[0]) - degree(s.pitches[0])) == 3
        ):
            yield finding(
                s,
                "Sung augmented fourth",
                [0],
                f"The soprano leaps from {previous.pitches[0]} to {s.pitches[0]}, an augmented fourth.",
                "Listen for an intervening step and check the accidental. Retain the leap if it underlines the text.",
            )
        previous = s if s.notes[0] is not None else None


@check(
    "Dissonance",
    "Gasparini",
    "L’armonico pratico al cimbalo (1708)",
    "Dissonances, ties, and syncopations · Stillings translation, p. 49",
    GASPARINI + "#page=63",
    "For a written major or minor ninth matching a figure 9, check the next change in the same part over a stationary bass. The usual resolution descends a step to the octave. Skip bass changes, rests, and endings without further evidence.",
    2,
)
def ninth(p, seq):
    sig = signature(p.key)
    # Track the first statement through repeated attacks, even across a barline.
    pending = {}
    for s in seq:
        bass = s.pitches[3]
        for i, origin in list(pending.items()):
            if bass != origin.pitches[3] or s.notes[i] is None:
                del pending[i]
            elif s.pitches[i] != origin.pitches[i]:
                del pending[i]
                if s.notes[i] - s.notes[3] == 12 and degree(s.pitches[i]) - degree(bass) == 7:
                    continue
                yield finding(
                    origin,
                    "Ninth resolution",
                    [i, 3],
                    f"{PARTS[i]} moves {origin.pitches[i]} → {s.pitches[i]} over {bass}. The figured ninth leaves without reaching the octave.",
                    "Listen for a step down to the octave. Check the timing of the figure or whether another part takes the resolution.",
                )
        if not s.figure or bass == "R":
            continue
        alterations = {a for n, a in parse_figure(s.figure) if n == 9}
        if not alterations:
            continue
        for i, pitch in enumerate(s.pitches[:3]):
            if (
                pitch != "R"
                and degree(pitch) - degree(bass) == 8
                and s.notes[i] - s.notes[3] in (13, 14)
                and any(ACC[a or sig.get(pitch[0], "")] == ACC[pitch[1:-1]] for a in alterations)
            ):
                pending.setdefault(i, s)


@check(
    "Voice leading",
    "Heinichen",
    "Der General-Bass in der Composition (1728)",
    "pp. 142–143 · footnote c, chromatically raised thirds",
    "https://essaysonmusic.com/heinichens-general-bass-sixth-chords/",
    "At each bass attack, check four written parts for a root-position triad with a perfect fifth and two major thirds raised above the key signature. Exclude sixth chords and other extensions. A local change of key may explain the doubling.",
    1,
)
def doubled_third(p, seq):
    sig = signature(p.key)
    for s in seq:
        if 3 not in s.attack or None in s.notes:
            continue
        if any(n not in (3, 5, 8) for n, _ in parse_figure(s.figure)):
            continue
        bass = s.notes[3]
        intervals = [
            ((degree(s.pitches[i]) - degree(s.pitches[3])) % 7, (note - bass) % 12)
            for i, note in enumerate(s.notes[:3])
        ]
        if min(s.notes[:3]) <= bass or (4, 7) not in intervals:
            continue
        thirds = [i for i, interval in enumerate(intervals) if interval == (2, 4)]
        if len(thirds) != 2:
            continue
        note = s.pitches[thirds[0]]
        if ACC[note[1:-1]] <= ACC[sig.get(note[0], "")]:
            continue
        a, b = thirds
        yield finding(
            s,
            "Doubled raised third",
            [a, b, 3],
            f"{PARTS[a]} and {PARTS[b]} both play {note[:-1]}, the raised major third above {s.pitches[3]} in {p.key}.",
            "Check for a local change of key. If the doubling is unintended, keep one raised third and try doubling the root or fifth.",
        )
