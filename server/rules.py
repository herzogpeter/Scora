"""Each rule sees ordered, simultaneous slices; it may emit zero or more reviews."""

from dataclasses import dataclass
from itertools import combinations

from . import continuo, editorial, figure_context
from .music import (
    LETTERS,
    PARTS,
    Project,
    degree,
    fifths,
    grid,
    intervals,
    midi,
    offsets,
    parse_figure,
    signature,
    suggested,
)
from .ornaments import detect, performance

GASPARINI = "https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf"
FUX = "https://playablebook.com/fux-counterpoint/sections/"
METRICS = ["Dissonance", "Voice leading", "Figured bass", "Cadence"]
RULES = {}


def check(category, author, work, locator, url, procedure, weight):
    def register(fn):
        RULES[fn.__name__] = (
            fn,
            dict(
                category=category,
                author=author,
                work=work,
                locator=locator,
                url=url,
                procedure=procedure,
                weight=weight,
            ),
        )
        return fn

    return register


@dataclass
class Slice:
    bar: int
    tick: int
    pitches: list
    notes: list
    figure: str
    attack: set


def slices(p):
    for i, b in enumerate(p.bars):
        rows = grid(b)
        attacks = [set(t for t, _ in offsets(part)) for part in b.parts]
        for t in sorted(set.union(*attacks, set(b.figures))):
            written = [row[t] for row in rows]
            yield Slice(
                i,
                t,
                written,
                list(map(midi, written)),
                b.figures.get(t, ""),
                {v for v, times in enumerate(attacks) if t in times},
            )


def finding(s, title, voices, detail, advice):
    return dict(bar=s.bar, tick=s.tick, title=title, voices=voices, detail=detail, advice=advice)


@check(
    "Voice leading",
    "Fux",
    "Gradus ad Parnassum (1725)",
    "First species · motion between perfect consonances",
    FUX + "02-first-species-counterpoint-note-against-note/",
    "Compare all six pairs at consecutive attacks. Flag two perfect fifths or two octave equivalents moving in the same direction. Ignore held pitches, rests and contrary motion.",
    3,
)
def parallel(p, seq):
    for a, b in zip(seq, seq[1:]):
        for i, j in combinations(range(4), 2):
            x, y, u, v = a.notes[i], a.notes[j], b.notes[i], b.notes[j]
            if None in (x, y, u, v) or (u - x) * (v - y) <= 0:
                continue
            interval = abs(x - y) % 12
            if interval not in (0, 7) or abs(u - v) % 12 != interval:
                continue
            if any(
                abs(degree(s.pitches[i]) - degree(s.pitches[j])) % 7 != (4 if interval else 0)
                for s in [a, b]
            ):
                continue
            name = "fifths" if interval else ("unisons" if x == y and u == v else "octaves")
            yield finding(
                b,
                "Parallel " + name,
                [i, j],
                f"{PARTS[i]} moves {a.pitches[i]} → {b.pitches[i]} while {PARTS[j]} moves {a.pitches[j]} → {b.pitches[j]}. Both form consecutive perfect {name}.",
                "Check the inner pitches against the recording. Try keeping a common tone or moving one voice in contrary motion if the doubling is unintended.",
            )


CONSONANCES = {0, 3, 4, 7, 8, 9}


@check(
    "Dissonance",
    "Fux",
    "Gradus ad Parnassum (1725)",
    "Second and fourth species · passing notes and suspensions",
    FUX + "05-fourth-species-counterpoint-syncopation-and-suspensions/",
    "On primary accents, test each upper part against the bass. Allow stepwise passing motion and neighbors, prepared downward resolutions and stepwise resolutions of sevenths. A style comparison only. Free operatic appoggiaturas may be intentional.",
    2,
)
def dissonance(p, seq):
    for k, s in enumerate(seq):
        if s.tick not in ([0, 8] if p.meter == "4/4" else [0, 6] if p.meter == "6/8" else [0]):
            continue
        bass = s.notes[3]
        if bass is None:
            continue
        for i, n in enumerate(s.notes[:3]):
            if n is None or n <= bass or (n - bass) % 12 in CONSONANCES or not ({3, i} & s.attack):
                continue
            prev = seq[k - 1] if k else None
            old = prev.notes[i] if prev else None
            nxt = next((z for z in seq[k + 1 : k + 18] if z.notes[i] != n or z.notes[3] != bass), None)
            new = nxt.notes[i] if nxt else None
            if (
                new is not None
                and nxt.notes[3] is not None
                and (new - nxt.notes[3]) % 12 in CONSONANCES
            ):
                if old and 1 <= abs(old - n) <= 2 and 1 <= abs(new - n) <= 2:
                    continue
                if 1 <= n - new <= 2 and (
                    (old == n and prev.notes[3] and (old - prev.notes[3]) % 12 in CONSONANCES)
                    or (n - bass) % 12 in (10, 11)
                ):
                    continue
                if new == n and 1 <= abs(nxt.notes[3] - bass) <= 2:
                    continue
            label = {
                1: "minor second",
                2: "major second",
                5: "fourth",
                6: "tritone",
                10: "minor seventh",
                11: "major seventh",
            }[(n - bass) % 12]
            yield finding(
                s,
                "Unexplained dissonance",
                [i, 3],
                f"{s.pitches[i]} against {s.pitches[3]} forms a {label} (octaves reduced) on an accent. No stepwise explanation was found.",
                "Check for a missing preparation or downward resolution. Listen for an expressive appoggiatura before revising.",
            )


@check(
    "Figured bass",
    "Gasparini",
    "L’armonico pratico al cimbalo (1708)",
    "Ch. II · consonances and accompaniment",
    GASPARINI + "#page=31",
    "Verify explicit figures against written intervals above the bass at that instant. Preserve letter spelling, apply the key signature, treat a lone accidental as a third, and reduce ninths to seconds. Implied tones are not required. An absent note may belong only to the keyboard.",
    2,
)
def figures(p, seq):
    for s in seq:
        if not s.figure:
            continue
        bass = s.pitches[3]
        actual = intervals(bass, s.pitches[:3], p.key)
        sig = signature(p.key)
        missing = []
        for n, a in parse_figure(s.figure):
            if bass != "R" and a and a == (sig.get(LETTERS[(degree(bass) + n - 1) % 7]) or "n"):
                a = ""
            if a not in actual.get(2 if n == 9 else n, set()):
                missing.append(a + str(n))
        if missing:
            found = (
                "/".join(a + str(n) for n in sorted(actual, reverse=True) for a in sorted(actual[n]))
                or "none"
            )
            yield finding(
                s,
                "Figure mismatch",
                [3],
                f"Written {s.figure} over {bass}. The upper parts give {found}. Unconfirmed intervals: {', '.join(missing)}.",
                "Check the accidental and bass spelling. Retain the figure if the harpsichord alone supplies this interval.",
            )


@check(
    "Figured bass",
    "Heinichen",
    "Der General-Bass in der Composition (1728)",
    "p. 742 · special rule 3, unfigured bass",
    "https://essaysonmusic.com/heinichens-general-bass-sixth-chords/",
    "When an unfigured leading note in the bass rises a semitone to the global tonic, look for a sixth above it. This applies an accompaniment default and cannot determine a local modulation.",
    1,
)
def leading(p, seq):
    tonic = midi(p.key.split()[0] + "4") % 12
    attacks = [s for s in seq if 3 in s.attack]
    for a, b in zip(attacks, attacks[1:]):
        old, new = a.notes[3], b.notes[3]
        if old and new and new % 12 == tonic and new - old == 1 and not a.figure:
            if 6 not in intervals(a.pitches[3], a.pitches[:3], p.key):
                yield finding(
                    a,
                    "Missing sixth",
                    [3],
                    f"The unfigured bass rises from {a.pitches[3]} to {b.pitches[3]} without a sixth in the written voices.",
                    "Audition a sixth above the leading note. Check whether the passage has moved to a different key.",
                )


@check(
    "Dissonance",
    "Gasparini",
    "L’armonico pratico al cimbalo (1708)",
    "Dissonances, ties, and syncopations · ex. 95",
    GASPARINI + "#page=72",
    "Follow an explicitly figured seventh into a third, fifth or sixth. Check the same voice for a downward diatonic step of one or two semitones. Ignore rests and unresolved phrase endings.",
    2,
)
def seventh(p, seq):
    for k, s in enumerate(seq):
        if not s.notes[3] or not any(n == 7 for n, a in parse_figure(s.figure)):
            continue
        for i, pitch in enumerate(s.pitches[:3]):
            if (
                pitch == "R"
                or s.notes[i] <= s.notes[3]
                or (degree(pitch) - degree(s.pitches[3])) % 7 != 6
            ):
                continue
            next_change = next(
                (
                    z
                    for z in seq[k + 1 : k + 18]
                    if z.notes[i] != s.notes[i] or z.notes[3] != s.notes[3]
                ),
                None,
            )
            if not next_change or None in (next_change.notes[i], next_change.notes[3]):
                continue
            resolution = next_change.pitches[i]
            target = (degree(resolution) - degree(next_change.pitches[3])) % 7 + 1
            if target in (3, 5, 6) and (
                degree(pitch) - degree(resolution) != 1
                or s.notes[i] - next_change.notes[i] not in (1, 2)
            ):
                yield finding(
                    s,
                    "Seventh resolution",
                    [i, 3],
                    f"{PARTS[i]} moves {pitch} → {resolution} from the figured seventh over {s.pitches[3]}. The resolution is not a step downward.",
                    "Check for a missing passing note or a transfer of the resolution to another instrument.",
                )


def cadence_pairs(p, seq):
    tonic = midi(p.key.split()[0] + "4") % 12
    last = next((s for s in reversed(seq) if 3 in s.attack and s.notes[3]), None)
    for a, b in zip(seq, seq[1:]):
        x, y = a.notes[3], b.notes[3]
        if x and y and y - x in (-7, 5) and (b is last or (b.tick == 0 and y % 12 == tonic)):
            yield a, b


@check(
    "Cadence",
    "Gasparini",
    "L’armonico pratico al cimbalo (1708)",
    "Ch. VI · simple cadences, ex. 61",
    GASPARINI + "#page=55",
    "At a bass leap down a fifth or up a fourth into a downbeat tonic or the final bass note, check for a major third immediately before arrival. This is a candidate simple cadence, not a requirement for every close.",
    2,
)
def cadence(p, seq):
    for a, b in cadence_pairs(p, seq):
        x = a.notes[3]
        if not any(
            n and (n - x) % 12 == 4 and (degree(a.pitches[i]) - degree(a.pitches[3])) % 7 == 2
            for i, n in enumerate(a.notes[:3])
        ):
            yield finding(
                a,
                "Cadential third absent",
                [3],
                f"The bass moves {a.pitches[3]} → {b.pitches[3]}. None of the upper parts supplies the expected major third before arrival.",
                "Check the leading note and any accidental on the third. The continuo player may supply it independently.",
            )


@check(
    "Figured bass",
    "Gasparini",
    "L’armonico pratico al cimbalo (1708)",
    "Ch. II · accompanying written figures",
    GASPARINI + "#page=31",
    "Compare each explicitly edited keyboard chord to the current figure, including its accidental. A missing interval may be supplied by another player. Scora allows intentional silence.",
    2,
)
def keyboard_figures(p, seq):
    for i, bar in enumerate(p.bars):
        if not bar.keyboard:
            continue
        bass = grid(bar)[3]
        attacks = [t for t, n in offsets(bar.parts[3])]
        for t, chord in bar.keyboard.items():
            if not chord or bass[t] == "R":
                continue
            start = max(a for a in attacks if a <= t)
            at = max((a for a in bar.figures if start <= a <= t), default=None)
            if at is None:
                continue
            current = Slice(i, t, [*chord, bass[t]], [], bar.figures[at], set())
            actual = intervals(bass[t], chord, p.key)
            missing = []
            for n, a in parse_figure(current.figure):
                sig = signature(p.key).get(LETTERS[(degree(bass[t]) + n - 1) % 7], "n")
                if ("" if a == sig else a) not in actual.get(2 if n == 9 else n, set()):
                    missing.append(a + str(n))
            if missing:
                yield finding(
                    current,
                    "Keyboard figure missing",
                    [3],
                    f"The keyboard plays {' '.join(chord)} over {bass[t]}. The figure calls for {' and '.join(missing)}.",
                    "Check the keyboard chord against the written stack. Reset the chord to hear the suggested voicing.",
                )


@check(
    "Figured bass",
    "Heinichen",
    "Der General-Bass in der Composition (1728)",
    "pp. 130–132 · number of parts",
    "https://essaysonmusic.com/heinichens-general-bass-triads-and-number-of-parts/",
    "Scora uses editorial texture limits informed by the discussion of accompaniment density. Review sparse chords beyond two upper notes, full triads below three, compact French spans over an octave or wide Italian triads confined to an octave. Explicit figures take priority.",
    1,
)
def texture(p, seq):
    style = p.continuo_style
    if style == "simple":
        return
    for i, b in enumerate(p.bars):
        bass = grid(b)[3]
        for t, d, chord in continuo.realized(p, i):
            if not chord or bass[t] == "R":
                continue
            spread = max(map(midi, chord)) - min(map(midi, chord))
            explicit = len(parse_figure(b.figures.get(t, "")))
            detail = None
            if style == "sparse" and len(chord) > max(2, explicit):
                detail = "This sparse texture uses more than two upper voices. Try omitting an unfigured doubling."
            if (
                style == "full"
                and t in b.keyboard
                and len(chord) < 3
                and b.figures.get(t, "") in ("", "5/3", "3", "5")
            ):
                detail = "The full texture has fewer than three upper voices. Check whether an octave doubling would fit."
            if style == "french" and spread > 12 and explicit < 4:
                detail = "The compact French preset favors notes within one octave. Try moving the top note down."
            if style == "italian" and spread <= 12 and len(chord) >= 3:
                detail = "The open Italian preset favors a wider triad. Try raising the highest note by an octave."
            if detail:
                yield finding(
                    Slice(i, t, [], [], "", set()),
                    "Continuo texture",
                    [3],
                    f"{style.capitalize()} preset · keyboard {' '.join(chord)} above {bass[t]}.",
                    detail,
                )


from . import historical  # noqa: E402, F401  (register additional sourced checks)


def evaluate(p: Project):
    seq = list(slices(p))
    flags = []
    for name, (fn, meta) in RULES.items():
        for f in fn(p, seq):
            flags.append(dict(**f, rule=name, weight=meta["weight"], category=meta["category"]))
    flags.sort(key=lambda f: (f["bar"], f["tick"], -f["weight"]))
    flags, hidden = editorial.disposition(p, flags)
    # Scale to a 16-bar reference length, with a floor for short fragments.
    scale = 16 / max(8, len(p.bars))
    metrics = {
        c: max(0, 100 - round(6 * scale * sum(f["weight"] for f in flags if f["category"] == c)))
        for c in METRICS
    }
    active = {i for s in seq for i, n in enumerate(s.notes) if n}
    available = {c: bool(3 in active and len(active) > 1) for c in METRICS}
    available["Voice leading"] = len(active) > 1
    available["Cadence"] = available["Cadence"] and any(cadence_pairs(p, seq))
    context = [figure_context.describe(p.bars, p.key, i) for i in range(len(p.bars))]
    suggestions = [{r["tick"]: r["figure"] for r in row if r["figure"]} for row in context]
    # An interval stack inferred from these same notes cannot independently
    # confirm them. Preserve actual mismatch reviews and manual keyboard work.
    basis = "none"
    for bar, inferred in zip(p.bars, suggestions, strict=True):
        if bar.figures_edited and bar.figures:
            basis = "edited"
            break
        if bar.figures:
            if bar.figures not in (inferred, suggested(bar, p.key)):
                basis = "unverified"
            elif basis == "none":
                basis = "derived"
    available["Figured bass"] = available["Figured bass"] and (
        basis in ("edited", "unverified")
        or any(b.keyboard for b in p.bars)
        or p.continuo_style != "simple"
        or any(f["rule"] == "leading" for f in flags + hidden)
    )
    metrics = {c: m if available[c] else None for c, m in metrics.items()}
    values = [v for v in metrics.values() if v is not None]
    score = round(sum(values) / len(values)) if values else None
    return dict(
        flags=flags,
        dismissed=hidden,
        editorial=editorial.report(p, flags, hidden, RULES, score),
        ornaments=[detect(b) for b in p.bars],
        performance=[performance(p, i) for i in range(len(p.bars))],
        metrics=metrics,
        score=score,
        rules={k: v for k, (_, v) in RULES.items()},
        fifths=fifths(p.key),
        suggestions=suggestions,
        figure_context=context,
        figure_basis=basis,
        harmony=[continuo.harmony(p, i) for i in range(len(p.bars))],
        keyboard_events=[continuo.keyboard_events(p, i) for i in range(len(p.bars))],
    )
