"""Ensemble interchange. Store concert pitches, write transposed parts and play concert MIDI."""

from collections import defaultdict, deque
from fractions import Fraction
from heapq import heappop, heappush
from io import BytesIO
from itertools import groupby, islice
from math import log2
from re import fullmatch
from xml.etree.ElementTree import Element, indent, tostring

from mido import Message, MetaMessage, MidiFile, MidiTrack, bpm2tempo

from .ensemble_harmony import FORMS
from .exports import clean_text, elem, ly_string
from .music import fifths
from .pulse import warp

# Exact triplets, quintuplets, septuplets and nonuplets. Round endpoints rather than
# durations, so adjacent notes stay adjacent after conversion to integer ticks.
PPQ = 10080
SHARP = "C C# D D# E F F# G G# A A# B".split()
FLAT = "C Db D Eb E F Gb G Ab A Bb B".split()
CLEFS = dict(
    treble=("G", 2),
    bass=("F", 4),
    alto=("C", 3),
    tenor=("C", 4),
    percussion=("percussion", 2),
    tab=("TAB", 5),
)
DRUMS = """acousticbassdrum bassdrum sidestick acousticsnare handclap electricsnare lowfloortom
closedhihat highfloortom pedalhihat lowtom openhihat lowmidtom himidtom crashcymbala hightom
ridecymbala chinesecymbal ridebell tambourine splashcymbal cowbell crashcymbalb vibraslap
ridecymbalb hibongo lobongo mutehiconga openhiconga loconga hitimbale lotimbale hiagogo loagogo
cabasa maracas shortwhistle longwhistle shortguiro longguiro claves hiwoodblock lowoodblock
mutecuica opencuica mutetriangle opentriangle""".split()


def _drums(track):
    return track.family == "drums" or track.clef == "percussion"


def _key(bar, track):
    # Signed number of sharps for the written key, with enharmonic simplification.
    count = fifths(bar.key)
    if track.transpose % 12:
        count = (count - 7 * track.transpose + 5) % 12 - 5
    return count


def _name(number, flats=False):
    name = (FLAT if flats else SHARP)[number % 12]
    return name[0], {"": 0, "#": 1, "b": -1}[name[1:]], number // 12 - 1


def _collect(score, *, roots=None):
    """Group by staff once. Resolve only matching, contiguous outbound ties."""
    groups = defaultdict(list)
    starts = {}
    preceding = defaultdict(deque)
    incoming, outgoing = set(), set()
    clock = 0
    for index, bar in enumerate(score.bars):
        for note in sorted(bar.notes, key=lambda n: n.start):
            start = clock + round(note.start * PPQ)
            end = clock + round((note.start + note.duration) * PPQ)
            key = (note.track, note.voice, note.pitch, note.cents)
            previous = preceding.get((*key, start))
            if previous:
                incoming.add(note.id)
                prior = previous.popleft()
                outgoing.add(prior)
                if roots is not None:
                    roots[note.id] = roots.get(prior, prior)
                if not previous:
                    del preceding[(*key, start)]
            if note.tie:
                preceding[(*key, end)].append(note.id)
            groups[note.track, index].append(note)
        starts[index] = clock
        clock += round(bar.quarters * PPQ)
    return groups, incoming, outgoing, starts, clock


def _performed(bar, t):
    # Warp eighth pairs, preserving the downbeat and any odd trailing eighth.
    t = max(0, min(bar.quarters, t))
    whole, frac = divmod(t, 1)
    if whole + 1 <= bar.quarters:
        frac = 2 * frac * bar.swing if frac < 0.5 else bar.swing + (2 * frac - 1) * (1 - bar.swing)
    return round(warp(bar, whole + frac) * PPQ)


def _write_track(file, events, end):
    track = MidiTrack()
    file.tracks.append(track)
    position = 0
    for tick, _, event in sorted(events, key=lambda x: x[:2]):
        track.append(event.copy(time=tick - position))
        position = tick
    track.append(MetaMessage("end_of_track", time=max(0, end - position)))


def _midi_channels(score, track, groups, starts, roots):
    """Separate concurrent key presses of one pitch, including across ties."""
    hits, releases, pieces = [], {}, []
    percussion = _drums(track)
    for i, bar in enumerate(score.bars):
        for note in groups.get((track.id, i), ()):
            onset = starts[i] + min(
                _performed(bar, note.start + note.offset), round(bar.quarters * PPQ) - 1
            )
            release = max(onset + 1, starts[i] + _performed(bar, note.start + note.duration))
            root = roots.get(note.id, note.id)
            if note.id == root:
                bend = 0
                if not percussion:
                    delta = 12 * log2(score.tuning / 440) + note.cents / 100
                    bend = max(-8192, min(8191, round(8192 * delta / 12)))
                hits.append((onset, note.pitch, bend, root))
            releases[root] = release
            pieces.append((root, note, onset, release))

    # A channel can carry a chord. For a repeated key, reuse a channel only
    # after its prior key-up. At exact boundaries MIDI writes the off first.
    occupied, assigned = defaultdict(list), {}
    for onset, pitch, bend, root in sorted(hits, key=lambda hit: hit[0]):
        heap = occupied[pitch, bend]
        lane = heappop(heap)[1] if heap and heap[0][0] <= onset else len(heap)
        heappush(heap, (releases[root], lane))
        assigned[root] = (bend, lane)
    buckets = defaultdict(list)
    for root, note, onset, release in pieces:
        buckets[assigned[root]].append((note, onset, release))
    return buckets or {(0, 0): []}


def midi_bytes(score):
    roots = {}
    groups, incoming, outgoing, starts, end = _collect(score, roots=roots)
    file = MidiFile(type=1, ticks_per_beat=PPQ, charset="utf-8")
    conductor = [(0, 0, MetaMessage("track_name", name=clean_text(score.title)))]
    for i, bar in enumerate(score.bars):
        before = score.bars[i - 1] if i else None
        at = starts[i]
        if not before or before.meter != bar.meter:
            n, d = map(int, bar.meter.split("/"))
            conductor.append((at, 1, MetaMessage("time_signature", numerator=n, denominator=d)))
        if not before or before.key != bar.key:
            key, mode = bar.key.split()
            conductor.append(
                (at, 2, MetaMessage("key_signature", key=key + ("m" if mode == "minor" else "")))
            )
        if not before or before.bpm != bar.bpm:
            conductor.append((at, 3, MetaMessage("set_tempo", tempo=min(16777215, bpm2tempo(bar.bpm)))))
        if bar.section:
            conductor.append((at, 4, MetaMessage("marker", text=clean_text(bar.section))))
        for chord in bar.chords:
            conductor.append(
                (
                    at + _performed(bar, chord.start),
                    5,
                    MetaMessage("text", text=clean_text(chord.symbol)),
                )
            )
    _write_track(file, conductor, end)

    # Reserve channel 10 for percussion. Give each pitch bend its own channel
    # so microtones within a chord never detune the other sounding notes.
    # Only explicit pedal marks send a controller. The diagnostic
    # 'possible pedal' technique leaves the original releases intact.
    piano = {t.id for t in score.tracks if t.family == "piano"}
    spans = sorted(
        (starts[i] + _performed(b, n.start), starts[i] + _performed(b, n.start + n.duration))
        for i, b in enumerate(score.bars)
        for n in b.notes
        if n.track in piano and n.technique.strip().lower() == "pedal"
    )
    pedal = []
    for a, z in spans:
        if pedal and a <= pedal[-1][1]:
            pedal[-1] = (pedal[-1][0], max(z, pedal[-1][1]))
        else:
            pedal.append((a, z))
    pitched, drums = 0, 0
    for track in score.tracks:
        buckets = _midi_channels(score, track, groups, starts, roots)
        for (bend, _), entries in buckets.items():
            if _drums(track):
                channel, port = 9, drums
                drums += 1
            else:
                port, channel = divmod(pitched, 15)
                channel += channel >= 9
                pitched += 1
            if port > 127:
                raise ValueError("Too many simultaneous unisons or separate pitch bends for MIDI.")
            events = [
                (0, -4, MetaMessage("track_name", name=clean_text(track.name))),
                (0, -3, MetaMessage("midi_port", port=port)),
            ]
            if not _drums(track):
                events.append(
                    (0, -2, Message("program_change", channel=channel, program=track.program))
                )
                if bend:
                    for control, value in (
                        (101, 0),
                        (100, 0),
                        (6, 12),
                        (38, 0),
                        (101, 127),
                        (100, 127),
                    ):
                        events.append(
                            (
                                0,
                                -1,
                                Message(
                                    "control_change", channel=channel, control=control, value=value
                                ),
                            )
                        )
                    events.append((0, -1, Message("pitchwheel", channel=channel, pitch=bend)))
            if track.id in piano:
                for a, z in pedal:
                    for tick, value in [(a, 127), (z, 0)]:
                        events.append(
                            (
                                tick,
                                -1,
                                Message("control_change", channel=channel, control=64, value=value),
                            )
                        )
            for note, onset, release in entries:
                if note.lyric:
                    events.append((onset, 1, MetaMessage("lyrics", text=clean_text(note.lyric))))
                if note.id not in incoming:
                    events.append(
                        (
                            onset,
                            2,
                            Message(
                                "note_on", channel=channel, note=note.pitch, velocity=note.velocity
                            ),
                        )
                    )
                if note.id not in outgoing:
                    events.append(
                        (release, 0, Message("note_off", channel=channel, note=note.pitch, velocity=0))
                    )
            _write_track(file, events, end)
    data = BytesIO()
    file.save(file=data)
    return data.getvalue()


def _voices(notes, length):
    """Equal onset and release form a chord. Keep overlaps in independent lines."""
    chords = defaultdict(list)
    lines = []
    for n in notes:
        start = min(length - 1, round(n.start * PPQ))
        end = max(start + 1, round((n.start + n.duration) * PPQ))
        chords[n.voice, start, end, n.tuplet].append(n)
    for (voice, start, end, _), chord in sorted(chords.items()):
        lane = next((line for v, line in lines if v == voice and line[-1][1] <= start), None)
        if lane is None:
            lane = []
            lines.append((voice, lane))
        lane.append((start, end, chord))
    for voice, lane in lines or [(1, [])]:
        padded = []
        cursor = 0
        for start, end, chord in lane:
            if cursor < start:
                padded.append((start - cursor, []))
            padded.append((end - start, chord))
            cursor = end
        if cursor < length:
            padded.append((length - cursor, []))
        yield voice, padded


def _duration(ticks, group):
    """Written note type, dot and exact ratio for an irregular duration."""
    actual = Fraction(ticks, PPQ)
    normal = 1 << (group.bit_length() - 1) if group else 1
    target = actual * Fraction(group or 1, normal)
    for i, name in enumerate(("whole", "half", "quarter", "eighth", "16th", "32nd", "64th", "128th")):
        for dotted in (False, True):
            written = Fraction(6 if dotted else 4, 2**i)
            if abs(target - written) <= Fraction(1, 1000):
                return name, str(2**i) + ("." if dotted else ""), dotted, (group or 1, normal)
    return None, f"4*{actual}", False, (1, 1)


def _tuplet_groups(lane):
    """Keep adjacent triplets in distinct groups, even without intervening rests."""

    def ratio(event):
        ticks, chord = event
        return _duration(ticks, chord[0].tuplet if chord else 0)[3]

    for (actual, normal), run in groupby(lane, key=ratio):
        while chunk := list(islice(run, actual)):
            yield (actual, normal), chunk


def _xml_attributes(m, track, bar, first):
    attrs = elem(m, "attributes")
    if first:
        elem(attrs, "divisions", PPQ)
    if not _drums(track):
        key = elem(attrs, "key")
        elem(key, "fifths", _key(bar, track))
        elem(key, "mode", bar.key.split()[1])
    time = elem(attrs, "time")
    a, b = bar.meter.split("/")
    elem(time, "beats", a)
    elem(time, "beat-type", b)
    if first:
        clef = elem(attrs, "clef")
        sign, line = CLEFS["percussion" if _drums(track) else track.clef]
        elem(clef, "sign", sign)
        elem(clef, "line", line)
        if track.clef == "tab":
            staff = elem(attrs, "staff-details")
            elem(staff, "staff-lines", len(track.strings))
            for j, value in enumerate(reversed(track.strings), 1):
                spec = elem(staff, "staff-tuning", line=str(j))
                step, alter, octave = _name(value)
                elem(spec, "tuning-step", step)
                if alter:
                    elem(spec, "tuning-alter", alter)
                elem(spec, "tuning-octave", octave)
        if track.transpose:
            elem(elem(attrs, "transpose"), "chromatic", track.transpose)


def _xml_event(m, track, bar, number, ticks, chord, incoming, outgoing, prefix, brackets):
    for i, note in enumerate(chord or [None]):
        child = elem(m, "note")
        if i:
            elem(child, "chord")
        ties = []
        if note:
            ties = [val for val, ids in (("stop", incoming), ("start", outgoing)) if note.id in ids]
            if _drums(track):
                pitch = elem(child, "unpitched")
                step, octave = {
                    36: ("F", 4),
                    38: ("C", 5),
                    42: ("G", 5),
                    46: ("G", 5),
                    49: ("A", 5),
                }.get(note.pitch, ("E", 5))
                elem(pitch, "display-step", step)
                elem(pitch, "display-octave", octave)
            else:
                step, alter, octave = _name(note.pitch - track.transpose, _key(bar, track) < 0)
                pitch = elem(child, "pitch")
                elem(pitch, "step", step)
                change = alter + note.cents / 100
                if change:
                    elem(pitch, "alter", f"{change:g}")
                elem(pitch, "octave", octave)
        else:
            elem(child, "rest")
        elem(child, "duration", ticks)
        for mode in ties:
            elem(child, "tie", type=mode)
        if note and _drums(track):
            elem(child, "instrument", id=f"{prefix}-D{note.pitch}")
        elem(child, "voice", number)
        name, _, dot, (actual, normal) = _duration(ticks, note.tuplet if note else 0)
        if name:
            elem(child, "type", name)
            if dot:
                elem(child, "dot")
        if actual != normal:
            ratio = elem(child, "time-modification")
            elem(ratio, "actual-notes", actual)
            elem(ratio, "normal-notes", normal)
        if note and (ties or note.string or note.technique or (not i and brackets)):
            notation = elem(child, "notations")
            for mode in ties:
                elem(notation, "tied", type=mode)
            if not i:
                for mark in brackets:
                    elem(notation, "tuplet", type=mark)
            if note.string:
                tech = elem(notation, "technical")
                elem(tech, "string", note.string)
                elem(tech, "fret", note.fret)
            if note.technique:
                elem(notation, "other-notation", clean_text(note.technique), type="single")
        if note and note.lyric:
            elem(elem(child, "lyric"), "text", clean_text(note.lyric))


def _xml_harmony(m, symbol):
    """Preserve free labels as text instead of guessing their harmonic function."""
    match = fullmatch(r"([A-G][#b]?)([^/]*)(?:/([A-G][#b]?))?", symbol.symbol)
    if not match or match[2] not in FORMS:
        direction = elem(m, "direction", placement="above")
        elem(elem(direction, "direction-type"), "words", clean_text(symbol.symbol))
        elem(direction, "offset", round(PPQ * symbol.start))
        return

    def add_pitch(parent, tag, name):
        node = elem(parent, tag)
        elem(node, tag + "-step", name[0])
        if len(name) > 1:
            elem(node, tag + "-alter", 1 if name[1] == "#" else -1)

    root, suffix, bass = match.groups()
    h = elem(m, "harmony", placement="above")
    add_pitch(h, "root", root)
    elem(h, "kind", FORMS[suffix][1], text=suffix)
    if bass:
        add_pitch(h, "bass", bass)
    if suffix.endswith("add9"):
        degree = elem(h, "degree")
        elem(degree, "degree-value", 9)
        elem(degree, "degree-alter", 0)
        elem(degree, "degree-type", "add")
    elem(h, "offset", round(PPQ * symbol.start))


def xml_bytes(score):
    groups, incoming, outgoing, _, _ = _collect(score)
    root = Element("score-partwise", version="4.0")
    elem(elem(root, "work"), "work-title", clean_text(score.title))
    listing = elem(root, "part-list")
    pitched = 0
    for j, track in enumerate(score.tracks, 1):
        prefix = f"P{j}"
        item = elem(listing, "score-part", id=prefix)
        elem(item, "part-name", clean_text(track.name))
        is_drum = _drums(track)
        if is_drum:
            numbers = sorted(
                {n.pitch for i in range(len(score.bars)) for n in groups.get((track.id, i), ())}
            )
            mapping = {f"{prefix}-D{value}": value for value in numbers}
            channel = 10
        else:
            mapping = {prefix + "-I": track.program}
            channel = pitched % 15 + 1
            channel += channel >= 10
            pitched += 1
        for key, num in mapping.items():
            elem(
                elem(item, "score-instrument", id=key),
                "instrument-name",
                clean_text(track.name) + (f" {num}" if is_drum else ""),
            )
        for key, num in mapping.items():
            inst = elem(item, "midi-instrument", id=key)
            elem(inst, "midi-channel", channel)
            elem(inst, "midi-unpitched" if is_drum else "midi-program", num + 1)
        part = elem(root, "part", id=prefix)
        # Reserve every explicit voice number across the entire part. Extra
        # overlapping lines reuse stable IDs without renumbering sparse voices.
        highest = max(
            (n.voice for i in range(len(score.bars)) for n in groups.get((track.id, i), ())), default=1
        )
        extra = {}
        for i, bar in enumerate(score.bars):
            m = elem(part, "measure", number=str(i + 1))
            prev = score.bars[i - 1] if i else None
            if not i or bar.meter != prev.meter or bar.key != prev.key:
                _xml_attributes(m, track, bar, not i)
            if j == 1:
                if not i or bar.bpm != prev.bpm:
                    elem(m, "sound", tempo=f"{bar.bpm:g}")
                if bar.section:
                    elem(
                        elem(elem(m, "direction"), "direction-type"),
                        "rehearsal",
                        clean_text(bar.section),
                    )
                for symbol in bar.chords:
                    _xml_harmony(m, symbol)
            length = round(bar.quarters * PPQ)
            counts = defaultdict(int)
            for position, (voice, lane) in enumerate(_voices(groups.get((track.id, i), ()), length)):
                number = voice
                if counts[voice]:
                    number = extra.setdefault((voice, counts[voice]), highest + len(extra) + 1)
                counts[voice] += 1
                if position:
                    elem(elem(m, "backup"), "duration", length)
                for (actual, normal), events in _tuplet_groups(lane):
                    for k, (ticks, chord) in enumerate(events):
                        brackets = []
                        if actual != normal:
                            if k == 0:
                                brackets.append("start")
                            if k == len(events) - 1:
                                brackets.append("stop")
                        _xml_event(
                            m, track, bar, number, ticks, chord, incoming, outgoing, prefix, brackets
                        )
    indent(root)
    return tostring(root, encoding="utf-8", xml_declaration=True)


def _ly_name(number, flats=False, cents=0):
    letter, delta, octave = _name(number, flats)
    quarter_steps = round((delta + cents / 100) * 2)
    accidental = {
        -4: "eses",
        -3: "eseh",
        -2: "es",
        -1: "eh",
        0: "",
        1: "ih",
        2: "is",
        3: "isih",
        4: "isis",
    }[quarter_steps]
    return letter.lower() + accidental + "'" * (octave - 3) + "," * (3 - octave)


def _ly_chord(track, bar, chord, ticks, outgoing):
    pitches = []
    for note in chord:
        if _drums(track):
            token = DRUMS[note.pitch - 35] if 35 <= note.pitch <= 81 else "snare"
        else:
            token = _ly_name(note.pitch - track.transpose, _key(bar, track) < 0, note.cents)
        if note.string:
            token += f"\\{note.string}"
        if len(chord) > 1 and note.id in outgoing:
            token += "~"
        pitches.append(token)
    # Use angle brackets for TAB string instructions before the duration.
    single = len(chord) == 1 and not chord[0].string
    head = "r" if not chord else pitches[0] if single else "<" + " ".join(pitches) + ">"
    _, duration, _, _ = _duration(ticks, chord[0].tuplet if chord else 0)
    shown = head + duration
    if len(chord) == 1 and chord[0].id in outgoing:
        shown += "~"
    for note in chord:
        if note.lyric:
            shown += "_" + ly_string(note.lyric)
        if note.technique:
            shown += "^" + ly_string(note.technique)
    return shown


def _ly_lane(track, bar, lane, outgoing):
    if len(lane) == 1 and not lane[0][1]:
        return "R1*" + bar.meter
    words = []
    for (actual, normal), events in _tuplet_groups(lane):
        shown = " ".join(_ly_chord(track, bar, chord, d, outgoing) for d, chord in events)
        words.append(shown if actual == normal else f"\\tuplet {actual}/{normal} {{ {shown} }}")
    return " ".join(words)


def _ly_symbols(bars):
    """An aligned text lane can also display arbitrary user chord notation."""
    yield r"<< { "
    for bar in bars:
        labels = defaultdict(list)
        length = round(bar.quarters * PPQ)
        for symbol in bar.chords:
            labels[min(length - 1, round(symbol.start * PPQ))].append(symbol.symbol)
        boundaries = sorted({0, *labels, length})
        for a, b in zip(boundaries, boundaries[1:]):
            mark = r"^\markup \bold " + ly_string(" · ".join(labels[a])) if labels[a] else ""
            yield f"s4*{Fraction(b - a, PPQ)}{mark}"
    yield "} {"


def lily_bytes(score):
    groups, _, outgoing, _, _ = _collect(score)
    lines = [
        r'\version "2.24.0"',
        r"\header { title = " + ly_string(score.title) + r" tagline = ##f }",
        r"\score { <<",
    ]
    symbols = any(bar.chords for bar in score.bars)
    for j, track in enumerate(score.tracks):
        drums = _drums(track)
        tab = track.clef == "tab" and not drums
        kind = "DrumStaff" if drums else "TabStaff" if tab else "Staff"
        lines.append(
            r"\new "
            + kind
            + r" \with { instrumentName = "
            + ly_string(track.name)
            + " } "
            + (r"\drummode " if drums else "")
            + "{"
        )
        if symbols and not j:
            lines.extend(_ly_symbols(score.bars))
        if tab:
            tuning = " ".join(_ly_name(n - track.transpose) for n in reversed(track.strings))
            lines.append(r"\set TabStaff.stringTunings = \stringTuning <" + tuning + ">")
        elif not drums:
            lines.append(r"\clef " + track.clef)
        for i, bar in enumerate(score.bars):
            prev = score.bars[i - 1] if i else None
            if not i or prev.meter != bar.meter:
                lines.append(r"\time " + bar.meter)
            if not drums and (not i or prev.key != bar.key):
                count = _key(bar, track)
                mode = bar.key.split()[1]
                key = (
                    "ces ges des aes ees bes f c g d a e b fis cis".split()
                    if mode == "major"
                    else "aes ees bes f c g d a e b fis cis gis dis ais".split()
                )
                lines.append(f"\\key {key[count + 7]} \\{mode}")
            if not j:
                if not i or prev.bpm != bar.bpm:
                    lines.append(f"\\tempo 4 = {round(bar.bpm)}")
                if bar.section:
                    lines.append(r"\mark " + ly_string(bar.section))
            length = round(bar.quarters * PPQ)
            lanes = [
                _ly_lane(track, bar, lane, outgoing)
                for _, lane in _voices(groups.get((track.id, i), ()), length)
            ]
            lines.append(
                (lanes[0] if len(lanes) == 1 else "<< { " + r" } \\ { ".join(lanes) + " } >>") + " |"
            )
        if symbols and not j:
            lines.append("} >>")
        lines.append("}")
    lines.append(r">> \layout { } }")
    return "\n".join(lines).encode()
