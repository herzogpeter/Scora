import re
from io import BytesIO
from xml.etree.ElementTree import Element, SubElement, indent, tostring

from .continuo import keyboard_events, realized
from .music import ACC, DURATIONS, PARTS, fifths, midi, offsets, parse_figure, signature
from .ornaments import grace_pitch, performance

PROGRAMS = (53, 40, 40, 42, 6)
SHORT_NAMES = ("S.", "Vl. I", "Vl. II", "B.c.", "Cemb.")
PAPER_MM = {"a4": (210, 297), "letter": (215.9, 279.4), "a3": (297, 420)}


def clean_text(text):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\ufffe\uffff]", " ", text)


def system_breaks(p):
    """Return one-based measure numbers after which to start a new line."""
    breaks = set(p.layout.breaks)
    if p.layout.system_bars:
        breaks.update(range(p.layout.system_bars, len(p.bars), p.layout.system_bars))
    return breaks


def beam_groups(notes, meter, vocal=False):
    """Keep beams inside beats, compound beats and individual sung syllables."""
    beat = 6 if meter == "6/8" else 4
    groups = []
    run = []
    for i, (t, note) in enumerate(offsets(notes)):
        short = note.d < 4 and note.p != "R" and (note.triplet or t % beat + note.d <= beat)
        boundary = note.triplet == 1 or (
            not note.triplet and (t % beat == 0 or (i and notes[i - 1].triplet))
        )
        if not short or boundary or (vocal and note.lyric):
            if len(run) > 1:
                groups.append(run)
            run = []
        if short:
            run.append(i)
    if len(run) > 1:
        groups.append(run)
    return groups


def beam_marks(notes, groups):
    """MusicXML spells out each beam level, including isolated sixteenth hooks."""
    marks = {}
    for group in groups:
        for k in group:
            left, right = k != group[0], k != group[-1]
            marks[k] = ["begin" if not left else "end" if not right else "continue"]
            if notes[k].d == 1 and not notes[k].triplet:
                before = left and notes[k - 1].d == 1
                after = right and notes[k + 1].d == 1
                if before:
                    secondary = "continue" if after else "end"
                elif after:
                    secondary = "begin"
                else:
                    secondary = "backward hook" if left else "forward hook"
                marks[k].append(secondary)
    return marks


def _ties(p, i, v):
    """Outgoing notation links that still have a matching note after editing."""
    notes = p.bars[i].parts[v]
    following = notes[1:] + ([p.bars[i + 1].parts[v][0]] if i + 1 < len(p.bars) else [])
    return {k for k, (a, b) in enumerate(zip(notes, following)) if a.tie and a.p != "R" and a.p == b.p}


def export_midi(p):
    """Use the score synthesizer's shifted onsets and ornaments with the beat map."""
    from math import log2

    from mido import Message, MetaMessage, MidiFile, MidiTrack, bpm2tempo

    file = MidiFile(type=1, ticks_per_beat=480)
    track = MidiTrack()
    file.tracks.append(track)
    track.append(MetaMessage("time_signature", numerator=int(p.meter[0]), denominator=int(p.meter[-1])))
    track.append(
        MetaMessage("key_signature", key=p.key.split()[0] + ("m" if p.key.endswith("minor") else ""))
    )
    previous = None
    last_tick = 0
    tracks = [[] for _ in range(5)]
    releases = set()
    for i, b in enumerate(p.bars):
        tick = i * p.ticks * 120
        points = [0, *b.pulse, 1]
        subdivisions = len(points) - 1
        for beat, (a, z) in enumerate(zip(points, points[1:])):
            duration = (p.starts[i + 1] - p.starts[i]) * (z - a)
            bpm = 15 * p.ticks / subdivisions / duration
            tempo = min(0xFFFFFF, max(1, bpm2tempo(bpm)))
            if tempo != previous:
                at = tick + beat * p.ticks * 120 // subdivisions
                track.append(MetaMessage("set_tempo", tempo=tempo, time=at - last_tick))
                last_tick = at
                previous = tempo

        def add(voice, n, t, d):
            start = tick + round(t * 120)
            end = tick + round((t + d) * 120)
            if end <= start:
                return
            if (voice, start, n) in releases and tracks[voice] and tracks[voice][-1] == (start, 0, n):
                tracks[voice].pop()
            else:
                tracks[voice].append((start, 1, n))
            tracks[voice].append((end, 0, n))

        for v, notes in enumerate(b.parts):
            for k in _ties(p, i, v):
                end = sum(n.d for n in notes[: k + 1])
                if k + 1 < len(notes):
                    end += notes[k + 1].shift
                releases.add((v, tick + round(end * 120), midi(notes[k].p)))
        for v, t, d, pitch in performance(p, i):
            add(v, pitch, t, d)
        for t, d, pitch in keyboard_events(p, i):
            add(4, pitch, t, d)
    track.append(MetaMessage("end_of_track", time=len(p.bars) * p.ticks * 120 - last_tick))
    for v, (program, name) in enumerate(zip(PROGRAMS, PARTS + ["Harpsichord"])):
        track = MidiTrack()
        file.tracks.append(track)
        track.append(MetaMessage("track_name", name=name))
        track.append(Message("program_change", channel=v, program=program))
        # Set pitch-bend sensitivity explicitly to three semitones (RPN 0).
        for control, value in [(101, 0), (100, 0), (6, 3), (38, 0), (101, 127), (100, 127)]:
            track.append(Message("control_change", channel=v, control=control, value=value))
        track.append(Message("pitchwheel", channel=v, pitch=round(8192 * 4 * log2(p.tuning / 440))))
        last_tick = 0
        for tick, on, n in sorted(tracks[v]):
            track.append(
                Message(
                    "note_on" if on else "note_off",
                    channel=v,
                    note=n,
                    velocity=[89, 72, 68, 77, 58][v] * on,
                    time=tick - last_tick,
                )
            )
            last_tick = tick
    out = BytesIO()
    file.save(file=out)
    return out.getvalue()


def elem(node, tag, val=None, **attrs):
    child = SubElement(node, tag, attrs)
    if val is not None:
        child.text = str(val)
    return child


def xml_pitch(note, name):
    pitch = elem(note, "pitch")
    elem(pitch, "step", name[0])
    if len(name) > 2:
        elem(pitch, "alter", ACC[name[1]])
    elem(pitch, "octave", name[-1])


def has_keyboard(p):
    return p.print_keyboard or p.continuo_style != "simple" or any(b.keyboard for b in p.bars)


def _padding(p):
    """Omit a pickup's silent lead only while it is still intact in all staves."""
    bar = p.bars[0]
    if not bar.pickup or any(t < bar.pickup for t in set(bar.figures) | set(bar.keyboard)):
        return 0
    for line in bar.parts:
        for tick, n in offsets(line):
            if tick < bar.pickup and (n.p != "R" or n.triplet or tick + n.d > bar.pickup):
                return 0
    return bar.pickup


def keyboard_segments(p, i):
    """Only tie pieces of one sustained chord, never two identical attacks."""
    pad = _padding(p) if not i else 0
    for start, length, pitches in realized(p, i):
        if start < pad:
            continue
        continuation = False
        while length:
            d = max(n for n in DURATIONS if n <= length)
            length -= d
            yield pitches, d, continuation, bool(length and pitches)
            continuation = bool(pitches)


def xml_note_details(note, pitch, duration, sig, state):
    elem(note, "voice", 1)
    elem(note, "type", DURATIONS[duration])
    if duration in (3, 6, 12):
        elem(note, "dot")
    if not pitch or pitch == "R":
        return
    # Accidentals persist at a particular octave only until the next barline.
    position = pitch[0], pitch[-1]
    accidental = pitch[1:-1]
    if state.get(position, sig.get(pitch[0], "")) != accidental:
        elem(note, "accidental", {"": "natural", "b": "flat", "#": "sharp"}[accidental])
    state[position] = accidental


def xml_keyboard(measure, p, i, sig, scale):
    state = {}
    for pitches, duration, incoming, outgoing in keyboard_segments(p, i):
        ties = [kind for kind, active in (("stop", incoming), ("start", outgoing)) if active]
        for k, pitch in enumerate(pitches or [None]):
            note = elem(measure, "note")
            if k:
                elem(note, "chord")
            if pitch:
                xml_pitch(note, pitch)
            else:
                elem(note, "rest")
            elem(note, "duration", duration * scale)
            for kind in ties:
                elem(note, "tie", type=kind)
            xml_note_details(note, pitch, duration, sig, state)
            if ties:
                marks = elem(note, "notations")
                for kind in ties:
                    elem(marks, "tied", type=kind)


def xml_layout(root, layout):
    defaults = elem(root, "defaults")
    scaling = elem(defaults, "scaling")
    # MusicXML uses 40 tenths for a five-line staff. Match LilyPond's staff height.
    staff_mm = layout.staff_size * 25.4 / 72.27
    elem(scaling, "millimeters", round(staff_mm, 5))
    elem(scaling, "tenths", 40)
    width, height = PAPER_MM[layout.paper]
    page = elem(defaults, "page-layout")
    elem(page, "page-height", round(height * 40 / staff_mm, 2))
    elem(page, "page-width", round(width * 40 / staff_mm, 2))
    margins = elem(page, "page-margins", type="both")
    for side in ("left", "right", "top", "bottom"):
        elem(margins, side + "-margin", round(14 * 40 / staff_mm, 2))
    elem(elem(defaults, "system-layout"), "system-distance", 115)
    elem(elem(defaults, "staff-layout"), "staff-distance", 70)


def musicxml(p):
    root = Element("score-partwise", version="4.0")
    elem(elem(root, "work"), "work-title", clean_text(p.title))
    elem(elem(elem(root, "identification"), "encoding"), "software", "Scora")
    xml_layout(root, p.layout)
    breaks = system_breaks(p)
    sig = signature(p.key)
    pad = _padding(p)
    scale = 3 if any(n.triplet for b in p.bars for part in b.parts for n in part) else 1
    listing = elem(root, "part-list")
    names = PARTS + (["Harpsichord"] if has_keyboard(p) else [])
    for j, name in enumerate(names):
        entry = elem(listing, "score-part", id=f"P{j + 1}")
        elem(entry, "part-name", name)
        elem(entry, "part-abbreviation", SHORT_NAMES[j])
        iid = f"P{j + 1}-I1"
        elem(elem(entry, "score-instrument", id=iid), "instrument-name", name)
        instrument = elem(entry, "midi-instrument", id=iid)
        elem(instrument, "midi-channel", j + 1)
        elem(instrument, "midi-program", PROGRAMS[j] + 1)
    for j in range(len(names)):
        part = elem(root, "part", id="P" + str(j + 1))
        incoming = False
        for i, b in enumerate(p.bars):
            m = elem(part, "measure", number=str(i if pad else i + 1))
            if not i and pad:
                m.set("implicit", "yes")
            if i in breaks:
                elem(m, "print", **{"new-system": "yes"})
            if i == 0:
                attributes = elem(m, "attributes")
                elem(attributes, "divisions", 4 * scale)
                key = elem(attributes, "key")
                elem(key, "fifths", fifths(p.key))
                elem(key, "mode", p.key.split()[1])
                time = elem(attributes, "time")
                elem(time, "beats", p.meter[0])
                elem(time, "beat-type", p.meter[-1])
                clef = elem(attributes, "clef")
                elem(clef, "sign", "F" if j == 3 else "G")
                elem(clef, "line", 4 if j == 3 else 2)
            if j == 4:
                xml_keyboard(m, p, i, sig, scale)
                continue
            if j == 0 and (not i or abs(p.starts[i + 1] - 2 * p.starts[i] + p.starts[i - 1]) > 1e-6):
                tempo = round(p.ticks * 15 / (p.starts[i + 1] - p.starts[i]), 4)
                # Only the initial metronome mark is visible. Later tempo changes affect playback.
                parent = m
                if not i:
                    parent = elem(m, "direction", placement="above")
                    metronome = elem(elem(parent, "direction-type"), "metronome")
                    elem(metronome, "beat-unit", "quarter")
                    elem(metronome, "per-minute", round(p.bpm))
                elem(parent, "sound", tempo=str(tempo))
            state = {}
            beams = beam_marks(b.parts[j], beam_groups(b.parts[j], p.meter, j == 0))
            outgoing = _ties(p, i, j)
            for k, (t, n) in enumerate(offsets(b.parts[j])):
                if not i and t < pad:
                    continue
                duration = 4 if n.triplet else n.d * scale
                if n.ornament == "appoggiatura":
                    grace = elem(m, "note")
                    elem(grace, "grace", slash="no")
                    grace_name = grace_pitch(n, p.key)
                    xml_pitch(grace, grace_name)
                    xml_note_details(grace, grace_name, 2, sig, state)
                # Figure groups precede the bass note they belong to. A blank
                # segment delays the first figure if it starts inside the note.
                if j == 3:
                    changes = sorted(x for x in b.figures if t <= x < t + n.d)
                    if changes:
                        segments = sorted({t, t + n.d, *changes})
                        for start, end in zip(segments, segments[1:]):
                            fb = elem(m, "figured-bass", placement="below")
                            if start not in b.figures:
                                elem(fb, "figure")
                            else:
                                for num, a in parse_figure(b.figures[start]):
                                    f = elem(fb, "figure")
                                    if a:
                                        elem(
                                            f, "prefix", {"b": "flat", "#": "sharp", "n": "natural"}[a]
                                        )
                                    elem(f, "figure-number", num)
                            units = duration if len(segments) == 2 else (end - start) * scale
                            if n.triplet and len(segments) > 2:
                                units = 2
                            elem(fb, "duration", units)
                note = elem(m, "note")
                if n.p == "R":
                    elem(note, "rest")
                else:
                    xml_pitch(note, n.p)
                elem(note, "duration", duration)
                ties = (["stop"] if incoming else []) + (["start"] if k in outgoing else [])
                incoming = k in outgoing
                for kind in ties:
                    elem(note, "tie", type=kind)
                xml_note_details(note, n.p, 2 if n.triplet else n.d, sig, state)
                if n.triplet:
                    modification = elem(note, "time-modification")
                    elem(modification, "actual-notes", 3)
                    elem(modification, "normal-notes", 2)
                for level, value in enumerate(beams.get(k, []), 1):
                    elem(note, "beam", value, number=str(level))
                slurs = [
                    "start" if k == first else "stop"
                    for v, first, last in b.slurs
                    if v == j and k in (first, last)
                ]
                mark = {"turn": "turn", "trill": "trill-mark", "mordent": "mordent"}.get(n.ornament)
                if slurs or mark or ties or n.triplet in (1, 3):
                    marks = elem(note, "notations")
                    for kind in ties:
                        elem(marks, "tied", type=kind)
                    for kind in slurs:
                        elem(marks, "slur", type=kind)
                    if n.triplet in (1, 3):
                        elem(marks, "tuplet", type="start" if n.triplet == 1 else "stop")
                    if mark:
                        elem(elem(marks, "ornaments"), mark)
                if j == 0 and n.p != "R" and n.lyric:
                    elem(
                        elem(note, "lyric", number="1", placement="below"), "text", clean_text(n.lyric)
                    )
    indent(root)
    return tostring(root, encoding="utf-8", xml_declaration=True)


def ly_duration(n):
    return {16: "1", 12: "2.", 8: "2", 6: "4.", 4: "4", 3: "8.", 2: "8", 1: "16"}[n]


def ly_pitch(name):
    if name == "R":
        return "r"
    octaves = int(name[-1]) - 3
    return (
        name[0].lower()
        + {"#": "is", "b": "es", "": ""}[name[1:-1]]
        + ("'" * octaves if octaves >= 0 else "," * (-octaves))
    )


def ly_note(note, key):
    written = ly_pitch(note.p) + ly_duration(2 if note.triplet else note.d)
    if note.ornament == "appoggiatura":
        return r"\appoggiatura { " + ly_pitch(grace_pitch(note, key)) + "8 } " + written
    if note.ornament:
        return written + "\\" + note.ornament
    return written


def ly_string(text):
    """User text appears only inside escaped LilyPond string literals."""
    return '"' + clean_text(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def ly_lyrics(p):
    # Explicit durations keep syllables aligned across rests, melismas and grace notes.
    yield r"  \new Lyrics \lyricmode {"
    pad = _padding(p)
    for i, bar in enumerate(p.bars):
        row = []
        for t, n in offsets(bar.parts[0]):
            if not i and t < pad:
                continue
            text = ly_string(n.lyric) if n.lyric and n.p != "R" else r"\skip "
            row.append(text + ("8*2/3" if n.triplet else ly_duration(n.d)))
        yield "    " + " ".join(row)
    yield "  }"


def lilypond(p):
    key, mode = p.key.split()
    pad = _padding(p)
    partial = f"    \\partial 16*{p.ticks - pad}"
    breaks = system_breaks(p)
    lines = [
        r'\version "2.24.0"',
        f"#(set-global-staff-size {p.layout.staff_size})",
        r"\paper {",
        f'  #(set-paper-size "{p.layout.paper}")',
        r"  top-margin = 14\mm",
        r"  bottom-margin = 14\mm",
        r"  left-margin = 14\mm",
        r"  right-margin = 14\mm",
        r"  system-system-spacing.basic-distance = #16",
        r"  system-system-spacing.minimum-distance = #12",
        r"  system-system-spacing.padding = #3",
        r"}",
        f"\\header {{ title = {ly_string(p.title)} tagline = ##f }}",
        r"\score { <<",
    ]
    for j, name in enumerate(PARTS):
        lines.extend(
            [
                f'  \\new Staff \\with {{ instrumentName = "{name}" shortInstrumentName = "{SHORT_NAMES[j]}" }} {{',
                f"    \\clef {'bass' if j == 3 else 'treble'} \\time {p.meter} \\key {ly_pitch(key + '3')} \\{mode}",
                r"    \autoBeamOff",
            ]
        )
        if j == 0:
            lines.append(f"    \\tempo 4 = {round(p.bpm)}")
        if pad:
            lines.append(partial)
        for i, b in enumerate(p.bars, 1):
            notes = [ly_note(n, p.key) for n in b.parts[j]]
            for k in _ties(p, i - 1, j):
                notes[k] += "~"
            for group in beam_groups(b.parts[j], p.meter, j == 0):
                notes[group[0]] += "["
                notes[group[-1]] += "]"
            for v, x, y in b.slurs:
                if j == v and 0 <= x < y < len(notes):
                    notes[x] += "("
                    notes[y] += ")"
            for k, n in enumerate(b.parts[j]):
                if n.triplet == 1:
                    notes[k] = r"\tuplet 3/2 { " + notes[k]
                elif n.triplet == 3:
                    notes[k] += " }"
            boundary = ""
            if j == 0:
                if i == len(p.bars):
                    boundary = r' \bar "|."'
                elif i in breaks:
                    boundary = r" \break"
                elif p.layout.system_bars:
                    boundary = r" \noBreak"
            if i == 1 and pad:
                notes = [s for s, (t, _) in zip(notes, offsets(b.parts[j])) if t >= pad]
            lines.append("    " + " ".join(notes) + " |" + boundary)
        lines.append("  }")
        if j == 0 and any(n.lyric and n.p != "R" for b in p.bars for n in b.parts[0]):
            lines.extend(ly_lyrics(p))
    lines.extend(
        [
            r"  \new FiguredBass \with {",
            r"    \override VerticalAxisGroup.staff-affinity = #UP",
            r"    \override VerticalAxisGroup.nonstaff-relatedstaff-spacing.padding = #1.25",
            r"    \override VerticalAxisGroup.nonstaff-unrelatedstaff-spacing.padding = #2.0",
            r"    \override BassFigure.font-size = #0.5",
            r"  } \figuremode {",
        ]
    )
    for i, b in enumerate(p.bars):
        changes = sorted(set(b.figures) | {t for t, n in offsets(b.parts[3])} | {p.ticks})
        times = {t: t * 3 + (0, 0, 1, -1)[n.triplet] for t, n in offsets(b.parts[3])}
        figures = []
        for t, u in zip(changes, changes[1:]):
            if not i and t < pad:
                continue
            f = " ".join(
                str(n) + {"": "", "n": "!", "b": "-", "#": "+"}[a]
                for n, a in parse_figure(b.figures.get(t, ""))
            )
            distance = times.get(u, u * 3) - times.get(t, t * 3)
            duration = f"{distance}/3" if distance % 3 else str(distance // 3)
            figures.append(("<" + f + ">" if f else "s") + "16*" + duration)
        lines.append("    " + " ".join(figures) + " |")
    lines.append("  }")
    if has_keyboard(p):
        lines.extend(
            [
                r'  \new Staff \with { instrumentName = "Harpsichord" shortInstrumentName = "Cemb." } {',
                f"    \\clef treble \\time {p.meter} \\key {ly_pitch(key + '3')} \\{mode}",
            ]
        )
        if pad:
            lines.append(partial)
        for i in range(len(p.bars)):
            notes = []
            for pitches, d, _, outgoing in keyboard_segments(p, i):
                symbol = "<" + " ".join(map(ly_pitch, pitches)) + ">" if pitches else "r"
                notes.append(symbol + ly_duration(d) + ("~" if outgoing else ""))
            lines.append("    " + " ".join(notes) + " |")
        lines.append("  }")
    lines.extend(
        [
            r">> \layout {",
            r"  indent = 26\mm",
            r"  short-indent = 14\mm",
            r"  \context {",
            r"    \Score",
            r"    \override SpacingSpanner.base-shortest-duration = #(ly:make-moment 1/16)",
            r"    \override SpacingSpanner.common-shortest-duration = #(ly:make-moment 1/16)",
            r"  }",
            r"} }",
        ]
    )
    return "\n".join(lines).encode()


FORMATS = {
    "mid": (export_midi, "audio/midi"),
    "musicxml": (musicxml, "application/vnd.recordare.musicxml+xml"),
    "ly": (lilypond, "text/plain"),
}
