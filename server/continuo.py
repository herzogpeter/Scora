"""Written keyboard chords and corresponding harpsichord attacks.

The style presets are editorial options. Explicit intervals and manual keyboard
overrides take precedence over the texture defaults.
"""

from functools import lru_cache

from .music import LETTERS, Project, degree, grid, midi, offsets, parse_figure, signature


def _implicit(bass, following, key):
    """Apply local defaults only when an unfigured attack has clear context."""
    if following and following != "R":
        nxt = midi(following)
        if nxt % 12 == midi(key.split()[0] + "4") % 12:
            if nxt - midi(bass) == 1:
                return "6"
            if nxt - midi(bass) in (-7, 5):
                third = LETTERS[(degree(bass) + 2) % 7]
                natural = midi(third + "4")
                alter = (midi(bass) + 4 - natural + 6) % 12 - 6
                if alter in (-1, 0, 1):
                    return {-1: "b", 0: "n", 1: "#"}[alter] + "3"
    return ""


@lru_cache(maxsize=1024)
def _intervals(bass, figure, key, style):
    """Expand abbreviated figures while keeping accidentals on their letters."""
    written = dict(parse_figure(figure))
    numbers = set(written)
    if style == "sparse" and len(written) >= 2:
        pass  # A written stack already fills both voices of the reduced style.
    elif 2 in numbers and style == "sparse":
        numbers.add(6)
    elif 2 in numbers:
        numbers |= {4, 6}
    elif {3, 4} <= numbers:
        numbers.add(6)
    elif 6 in numbers:
        if 4 not in numbers:
            numbers.add(3)
    elif 4 in numbers:
        if style != "sparse":
            numbers.add(5)
    else:
        numbers.add(3)
        if style != "sparse":
            numbers.add(5)
    sig = signature(key)
    names = []
    for n in sorted(numbers):
        octave, letter = divmod(degree(bass) + n - 1, 7)
        name = LETTERS[letter]
        accidental = written.get(n) or sig.get(name, "")
        pitch = name + ("" if accidental == "n" else accidental) + str(octave)
        while midi(pitch) < 53:
            pitch = pitch[:-1] + str(int(pitch[-1]) + 1)
        if midi(pitch) <= 88:
            names.append(pitch)
    return tuple(names)


@lru_cache(maxsize=4096)
def _voice(names, bass, previous, style, ninth):
    """Search adjacent inversions for common tones and economical motion."""
    if style == "simple" or not names:
        return names
    low = midi(bass)
    floor = max(53, low + 1)
    # Add an octave only for a consonant root-position triad. In particular
    # never double a figured seventh or a leading bass under a sixth chord.
    if (
        style in {"full", "french", "italian"}
        and len(names) == 2
        and {(degree(n) - degree(bass)) % 7 for n in names} == {2, 4}
        and {(midi(n) - low) % 12 for n in names} in ({3, 7}, {4, 7})
    ):
        names = [*names, bass]
    previous = sorted(map(midi, previous))
    target = {"full": 11, "sparse": 6, "french": 7, "italian": 16}[style]
    choices = []
    # A sweep of lower bounds generates the close positions and their
    # inversions. Opening the top note supplies a wider alternative.
    for bound in range(floor, min(89, floor + 24)):
        notes = []
        for pitch in names:
            # An explicit ninth should not shrink to a second in close position.
            minimum = (
                max(bound, low + 13) if ninth and (degree(pitch) - degree(bass)) % 7 == 1 else bound
            )
            octaves = (minimum - midi(pitch) + 11) // 12
            octave = int(pitch[-1]) + octaves
            if octave > 7 or midi(pitch) + 12 * octaves > 88:
                break
            notes.append(pitch[:-1] + str(octave))
        if len(notes) != len(names):
            continue
        notes.sort(key=midi)
        if not choices or choices[-1] != notes:
            choices.append(notes)
    if len(names) > 1 and style in {"full", "italian"}:
        for chord in choices.copy():
            if midi(chord[-1]) <= 76:
                choices.append(chord[:-1] + [chord[-1][:-1] + str(int(chord[-1][-1]) + 1)])

    def score(chord):
        pitches = list(map(midi, chord))
        span = pitches[-1] - pitches[0]
        motion = sum(min(abs(p - q) for q in previous) for p in pitches) if previous else 0
        center = sum(pitches) / len(pitches)
        return abs(span - target) * 2 + abs(center - 65) + motion

    return tuple(min(choices, key=score)) if choices else ()


def realized(p: Project, i: int) -> list[tuple[int, int, list[str]]]:
    """One segment per bass attack, figure change or explicit override."""
    b = p.bars[i]
    attacks = list(offsets(b.parts[3]))
    bass = grid(b)[3]
    following = {t: n.p for (t, _), (_, n) in zip(attacks, attacks[1:])}
    if i + 1 < len(p.bars):
        following[attacks[-1][0]] = p.bars[i + 1].parts[3][0].p
    points = sorted(set(b.keyboard) | set(b.figures) | {t for t, _ in attacks} | {p.ticks})
    style = p.continuo_style
    previous = []
    result = []
    for t, u in zip(points, points[1:]):
        figure = b.figures.get(t, "")
        if t in b.keyboard:
            chord = list(b.keyboard[t])
        elif bass[t] == "R" or (style == "simple" and not figure):
            chord = []
        else:
            if not figure:
                figure = _implicit(bass[t], following.get(t), p.key)
            chord = list(
                _voice(
                    _intervals(bass[t], figure, p.key, style),
                    bass[t],
                    tuple(previous),
                    style,
                    "9" in figure,
                )
            )
        result.append((t, u - t, chord))
        previous = chord
    return result


def harmony(p: Project, i: int):
    return [(t, d, list(map(midi, notes))) for t, d, notes in realized(p, i)]


def keyboard_events(p: Project, i: int) -> list[tuple[float, float, int]]:
    """Spread the attack, sustaining all tones until the next chord boundary."""
    events = []
    rate = p.ticks / (p.starts[i + 1] - p.starts[i])
    delay = {"french": 0.026, "italian": 0.105}.get(p.continuo_style, 0)
    for t, d, chord in harmony(p, i):
        spacing = min(rate * delay, 0.65 * d / max(1, len(chord) - 1))
        for k, n in enumerate(sorted(chord)):
            offset = k * spacing
            events.append((t + offset, d - offset, n))
    return events
