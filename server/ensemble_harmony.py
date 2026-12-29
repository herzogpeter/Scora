"""Conservative concert-pitch lead-sheet suggestions from a written ensemble.

Harmony hypotheses require a complete observed pitch-class set. No key-based
fill-ins for missing roots, thirds or sevenths. Rhythm is the notated grid.
"""

from collections import Counter, defaultdict

from .ensemble import Measure, Symbol, Track
from .music import fifths

# Intervals above an observed root and equivalent MusicXML kind.
FORMS = {
    "": ((0, 4, 7), "major"),
    "m": ((0, 3, 7), "minor"),
    "dim": ((0, 3, 6), "diminished"),
    "aug": ((0, 4, 8), "augmented"),
    "sus2": ((0, 2, 7), "suspended-second"),
    "sus4": ((0, 5, 7), "suspended-fourth"),
    "7": ((0, 4, 7, 10), "dominant"),
    "maj7": ((0, 4, 7, 11), "major-seventh"),
    "m7": ((0, 3, 7, 10), "minor-seventh"),
    "dim7": ((0, 3, 6, 9), "diminished-seventh"),
    "m7b5": ((0, 3, 6, 10), "half-diminished"),
    "mMaj7": ((0, 3, 7, 11), "major-minor"),
    "6": ((0, 4, 7, 9), "major-sixth"),
    "m6": ((0, 3, 7, 9), "minor-sixth"),
    "add9": ((0, 2, 4, 7), "major"),
    "madd9": ((0, 2, 3, 7), "minor"),
    "9": ((0, 2, 4, 7, 10), "dominant-ninth"),
    "maj9": ((0, 2, 4, 7, 11), "major-ninth"),
    "m9": ((0, 2, 3, 7, 10), "minor-ninth"),
    "11": ((0, 2, 4, 5, 7, 10), "dominant-11th"),
    "m11": ((0, 2, 3, 5, 7, 10), "minor-11th"),
    "13": ((0, 2, 4, 5, 7, 9, 10), "dominant-13th"),
}
_FORMS = {intervals: suffix for suffix, (intervals, _) in FORMS.items()}


def _recognize(pitches, names):
    bass = min(pitches) % 12
    pcs = {p % 12 for p in pitches}
    if len(pcs) < 3 or len(pcs) > 7:
        return None
    # Symmetric chords and 6/m7 ambiguities favor a sounding root in the
    # bass. Otherwise use the first matching structural form, deterministically.
    matches = []
    for root in sorted(pcs):
        intervals = tuple(sorted((pc - root) % 12 for pc in pcs))
        if intervals in _FORMS:
            suffix = _FORMS[intervals]
            matches.append((root != bass, list(FORMS).index(suffix), root, suffix))
    if not matches:
        return None
    inverted, _, root, suffix = min(matches)
    return names[root] + suffix + ("/" + names[bass] if inverted else "")


def infer(bar: Measure, tracks: list[Track]) -> list[Symbol]:
    """Review arrivals against all still-sounding notes, suppressing repeated labels."""
    pitched = {t.id for t in tracks if t.family != "drums" and t.clef != "percussion"}
    changes = defaultdict(Counter)
    attacks = set()
    original = {}
    for note in bar.notes:
        if note.track not in pitched:
            continue
        # Keep deliberate off-grid tuning distinct rather than silently
        # manufacturing a tempered triad over a microtonal sonority.
        pitch = (
            note.pitch + round(note.cents / 100)
            if abs(note.cents - round(note.cents / 100) * 100) <= 25
            else None
        )
        a, b = round(note.start, 6), round(note.start + note.duration, 6)
        if b <= a:
            continue
        attacks.add(a)
        original[a] = min(original.get(a, note.start), note.start)
        changes[a][pitch] += 1
        changes[b][pitch] -= 1
    names = (
        "C Db D Eb E F Gb G Ab A Bb B" if fifths(bar.key) < 0 else "C C# D D# E F F# G G# A A# B"
    ).split()
    sounding = Counter()
    result = []
    previous = None
    for at, delta in sorted(changes.items()):
        sounding += delta
        if not sounding:
            previous = None
        if at not in attacks or None in sounding:
            continue
        symbol = _recognize(sounding, names)
        if symbol and symbol != previous:
            result.append(Symbol(start=original[at], symbol=symbol))
            previous = symbol
        if len(result) == 128:
            break
    return result
