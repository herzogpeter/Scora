"""Bounded import of a local written reference in concert pitch."""

from bisect import bisect_right
from collections import defaultdict, deque
from io import BytesIO
from struct import error as StructError

import mido
from mido.midifiles.meta import KeySignatureError

from . import reference
from .ensemble import EnsembleNote, EnsembleScore, Measure, Symbol, Track, uid
from .ensemble_harmony import FORMS
from .music import LETTERS, NATURAL
from .profiles import INSTRUMENTS

MAX_NOTES = 100_000


def _text(s):
    return " ".join(s.split())[:160]


def _program(entry, name):
    """The GM program is optional. Use an explicit instrument name if possible."""
    if entry is not None:
        number = entry.findtext("midi-instrument/midi-program")
        if number:
            return int(number) - 1
    names = {
        "violin": "vn1",
        "cello": "vc",
        "violoncello": "vc",
        "contrabass": "db",
        "clarinet": "cl",
        "horn": "hn",
        "guitar": "gtr",
        "piano": "rh",
    }
    name = _text(name).casefold()
    for alias, label in names.items():
        if name == alias or name.startswith(alias + " "):
            return INSTRUMENTS[label].program
    return next((t.program for t in INSTRUMENTS.values() if name == t.name.casefold()), 0)


def _track(i, name, program, drums=False, clef=None, shift=0):
    sample = next(
        (t for t in INSTRUMENTS.values() if t.program == program and t.family != "drums"), None
    )
    family = "piano" if program < 8 else sample.family if sample else "other"
    return Track(
        id=f"part{i + 1}",
        name=_text(name) or f"Part {i + 1}",
        program=program,
        family="drums" if drums else family,
        clef="percussion" if drums else clef or "treble",
        transpose=shift,
    )


def _duration(item, div):
    if div <= 0:
        raise ValueError("Missing MusicXML divisions.")
    value = float(item.findtext("duration", "0")) / div
    if not 0 < value <= 128:
        raise ValueError("Missing or unsupported note duration.")
    return value


def _symbol(item, position):
    def pitch(tag):
        step = item.findtext(f"{tag}/{tag}-step", "")
        accidental = int(item.findtext(f"{tag}/{tag}-alter", "0"))
        return step + {0: "", 1: "#", -1: "b"}[accidental]

    root = pitch("root")
    if not root:
        return None
    kind = item.find("kind")
    suffix = "" if kind is None else kind.get("text")
    if suffix is None:
        suffix = next((k for k, (_, v) in FORMS.items() if kind.text == v), kind.text or "")
    bass = pitch("bass")
    return Symbol(start=position, symbol=_text(root + suffix + ("/" + bass if bass else "")))


def _note(node, track, start, duration, drums, voices):
    if node.find("unpitched") is not None:
        instrument = node.find("instrument")
        number = drums.get(instrument.get("id") if instrument is not None else "")
        if number is None:
            raise ValueError("Map unpitched notes to MIDI percussion instruments.")
        cents = 0
    else:
        step = node.findtext("pitch/step", "")
        if step not in tuple(LETTERS):
            raise ValueError("Missing MusicXML pitch.")
        pitch = 12 * (1 + int(node.findtext("pitch/octave", ""))) + NATURAL[LETTERS.index(step)]
        alter = float(node.findtext("pitch/alter", "0"))
        number = pitch + round(alter) + track.transpose
        cents = (alter - round(alter)) * 100
    voice = node.findtext("voice", "1").strip()
    if voice not in voices:
        v = int(voice) if voice.isdecimal() else 0
        if not 1 <= v <= 128 or v in voices.values():
            v = next((i for i in range(1, 129) if i not in voices.values()), 0)
        if not v:
            raise ValueError("Too many voices on one staff.")
        voices[voice] = v
    ratio = int(node.findtext("time-modification/actual-notes", "0"))
    return EnsembleNote(
        track=track.id,
        pitch=number,
        cents=cents,
        voice=voices[voice],
        start=start,
        duration=duration,
        tuplet=ratio if 2 <= ratio <= 32 else 0,
        tie=any(
            t.get("type") in {"start", "continue"}
            for t in node.findall("tie") + node.findall("notations/tied")
        ),
        lyric=_text(node.findtext("lyric/text", "")),
        technique=_text(node.findtext("notations/other-notation", "")),
    )


def _xml(data, order):
    root, parts, meta = reference._score(data)
    first = next(iter(parts.values()))
    sequence = reference._sequence(first, order)
    if any(len(p) != len(first) for p in parts.values()):
        raise ValueError("Each part must have the same number of measures.")
    tempo = 120
    meter = "4/4"
    key = "C major"
    measures = []
    for m in first:
        time = m.find("attributes/time")
        if time is not None:
            meter = time.findtext("beats", "") + "/" + time.findtext("beat-type", "")
        sound = m.find(".//sound[@tempo]")
        if sound is not None:
            tempo = float(sound.get("tempo"))
        else:
            mark = m.find(".//metronome")
            if mark is not None and mark.find("per-minute") is not None:
                unit = {"whole": 4, "half": 2, "quarter": 1, "eighth": 0.5, "16th": 0.25}[
                    mark.findtext("beat-unit", "quarter")
                ]
                tempo = (
                    float(mark.findtext("per-minute"))
                    * unit
                    * (1.5 if mark.find("beat-unit-dot") is not None else 1)
                )
        measures.append(Measure(bpm=tempo, meter=meter, section=_text(m.findtext(".//rehearsal", ""))))
    tracks = []
    listing = {part.get("id"): part for part in root.findall("part-list/score-part")}
    pickup = 0
    for info in meta["parts"]:
        part = parts[info["id"]]
        entry = listing.get(info["id"])
        program = _program(entry, info["name"])
        drums = (
            {
                x.get("id"): int(x.findtext("midi-unpitched")) - 1
                for x in entry.findall("midi-instrument")
                if x.find("midi-unpitched") is not None
            }
            if entry is not None
            else {}
        )
        staff = {}
        voices = defaultdict(dict)
        div = 0
        shift = 0
        clefs = {}
        part_begin = len(tracks)
        for i, m in enumerate(part):
            bar = measures[i]
            pos = 0
            previous = None
            for node in m:
                if node.tag == "attributes":
                    div = float(node.findtext("divisions", str(div)))
                    trans = node.find("transpose")
                    if trans is not None:
                        if len(node.findall("transpose")) > 1 or trans.find("double") is not None:
                            raise ValueError("Split independently transposed staves before importing.")
                        shift = int(trans.findtext("chromatic", "0")) + 12 * int(
                            trans.findtext("octave-change", "0")
                        )
                        if any(t.transpose != shift for t in staff.values()):
                            raise ValueError("Split changes of transposition into separate parts.")
                    if part is first and node.find("key") is not None:
                        key = reference._key(node.find("key"), shift)
                    time = node.find("time")
                    if (
                        time is not None
                        and time.findtext("beats", "") + "/" + time.findtext("beat-type", "")
                        != bar.meter
                    ):
                        raise ValueError("Use a shared meter across all parts.")
                    for c in node.findall("clef"):
                        sign = c.findtext("sign")
                        clefs[int(c.get("number", "1"))] = {
                            "F": "bass",
                            "C": "tenor" if c.findtext("line") == "4" else "alto",
                            "percussion": "percussion",
                        }.get(sign, "treble")
                    continue
                if node.tag == "harmony":
                    symbol = _symbol(node, pos + float(node.findtext("offset", "0")) / (div or 1))
                    if symbol and symbol not in bar.chords:
                        bar.chords.append(symbol)
                        if len(bar.chords) > 128:
                            raise ValueError("Too many harmony changes in a measure.")
                if node.tag in {"backup", "forward"}:
                    pos += (-1 if node.tag == "backup" else 1) * _duration(node, div)
                    if pos < -1e-6:
                        raise ValueError("MusicXML backup precedes the measure.")
                    pos = max(0, pos)
                    previous = None
                if node.tag != "note" or node.find("grace") is not None:
                    continue
                d = _duration(node, div)
                if node.find("chord") is None:
                    previous = pos
                    pos += d
                if previous is None:
                    raise ValueError("Chord lacks a starting note.")
                if not i:
                    pickup = max(pickup, previous + d)
                s = int(node.findtext("staff", "1"))
                if s not in staff:
                    if len(tracks) >= 64 or not 1 <= s <= 64:
                        raise ValueError("Import at most 64 staves.")
                    name = info["name"] + (f" {s}" if s > 1 else "")
                    t = _track(
                        len(tracks),
                        name,
                        program,
                        bool(drums) or clefs.get(s) == "percussion",
                        clefs.get(s),
                        shift,
                    )
                    staff[s] = t
                    tracks.append(t)
                if node.find("rest") is None:
                    bar.notes.append(_note(node, staff[s], previous, d, drums, voices[s]))
                    if len(bar.notes) > 8192:
                        raise ValueError("Too many notes in a bar.")
            if part is first:
                bar.key = key
        tracks[part_begin:] = [staff[k] for k in sorted(staff)]
    if first[0].get("implicit") == "yes" and 0 < pickup < measures[0].quarters:
        for denominator in (4, 8, 16, 32):
            n = pickup * denominator / 4
            if abs(n - round(n)) < 1e-6 and 1 <= round(n) <= 32:
                measures[0].meter = f"{round(n)}/{denominator}"
                break
    if sum(len(measures[i - 1].notes) + len(measures[i - 1].chords) for i in sequence) > MAX_NOTES:
        raise ValueError("Unfolded score exceeds 100,000 events.")
    bars = []
    clock = 0.0
    for i in sequence:
        m = measures[i - 1]
        end = clock + m.quarters * 60 / m.bpm
        bars.append(
            Measure(
                meter=m.meter,
                key=m.key,
                bpm=m.bpm,
                start=clock,
                end=end,
                section=m.section,
                chords=[c.model_copy() for c in m.chords],
                notes=[n.model_copy(update={"id": uid()}) for n in m.notes],
            )
        )
        clock = end
    title = root.findtext("work/work-title") or root.findtext("movement-title") or "Imported score"
    return EnsembleScore(title=_text(title), tracks=tracks, bars=bars)


def _validate_midi(data):
    """Bound variable-length fields and event count before mido allocates messages."""
    if data[4:8] != b"\0\0\0\6" or not 1 <= int.from_bytes(data[10:12], "big") <= 256:
        raise ValueError("Use a standard MIDI file with up to 256 tracks.")
    p = 14

    def variable():
        nonlocal p
        n = 0
        for _ in range(4):
            b = data[p]
            p += 1
            n = n * 128 + (b & 127)
            if b < 128:
                return n
        raise ValueError("Invalid MIDI variable length.")

    events = 0
    for _ in range(int.from_bytes(data[10:12], "big")):
        if data[p : p + 4] != b"MTrk":
            raise ValueError("Invalid MIDI track.")
        end = p + 8 + int.from_bytes(data[p + 4 : p + 8], "big")
        p += 8
        status = 0
        while p < end:
            events += 1
            if events > 250000:
                raise ValueError("Split MIDI files above 250,000 events.")
            variable()
            if data[p] >= 128:
                status = data[p]
                p += 1
            if 128 <= status < 240:
                p += 1 if status >> 4 in (12, 13) else 2
            elif status in (240, 247, 255):
                p += int(status == 255)
                size = variable()
                if size > 65535:
                    raise ValueError("Remove large MIDI metadata or system messages.")
                p += size
                status = 0
            else:
                raise ValueError("Unsupported MIDI status.")
        if p != end or p > len(data):
            raise ValueError("Truncated MIDI track.")


def _midi(data):
    _validate_midi(data)
    try:
        file = mido.MidiFile(file=BytesIO(data), charset="utf-8")
    except UnicodeDecodeError:
        file = mido.MidiFile(file=BytesIO(data))
    ppq = file.ticks_per_beat
    if file.type == 2 or ppq <= 0:
        raise ValueError("Use synchronous MIDI type 0 or 1 with PPQ timing.")
    tempos = {0: 500000}
    meters = {0: (4, 4)}
    keys = {0: "C major"}
    markers = {}
    symbols = []
    lanes = {}
    spans = []
    last = 0
    for i, track in enumerate(file.tracks):
        starts = defaultdict(deque)
        programs = defaultdict(int)
        wheel = defaultdict(int)
        ranges = defaultdict(lambda: 2)
        rpn = defaultdict(lambda: [127, 127])
        tick = 0
        lyric = ""
        for msg in track:
            tick += msg.time
            if msg.type == "set_tempo":
                if not 120000 <= msg.tempo <= 6000000:
                    raise ValueError("Use MIDI tempos between 10 and 500 BPM.")
                tempos[tick] = msg.tempo
            elif msg.type == "time_signature":
                if not 1 <= msg.numerator <= 32 or msg.denominator > 32:
                    raise ValueError("Unsupported MIDI meter.")
                meters[tick] = (msg.numerator, msg.denominator)
            elif msg.type == "key_signature":
                keys[tick] = msg.key[:-1] + " minor" if msg.key.endswith("m") else msg.key + " major"
            elif msg.type == "marker":
                markers[tick] = _text(msg.text)
            elif msg.type == "text" and msg.text.strip():
                symbols.append((tick, _text(msg.text)))
            elif msg.type == "lyrics":
                lyric = _text(msg.text)
            elif msg.type == "program_change":
                programs[msg.channel] = msg.program
            elif msg.type == "control_change":
                if msg.control in (101, 100):
                    rpn[msg.channel][101 - msg.control] = msg.value
                if msg.control == 6 and rpn[msg.channel] == [0, 0]:
                    ranges[msg.channel] = msg.value
            elif msg.type == "pitchwheel":
                wheel[msg.channel] = msg.pitch
            elif msg.type in ("note_on", "note_off"):
                ch = msg.channel
                pending = starts[ch, msg.note]
                if msg.type == "note_on" and msg.velocity:
                    lane = (i, ch, programs[ch])
                    if lane not in lanes:
                        if len(lanes) >= 64:
                            raise ValueError("Import at most 64 MIDI parts.")
                        lanes[lane] = _track(len(lanes), track.name, programs[ch], ch == 9)
                    bend = wheel[ch] * ranges[ch] / 8192 if ch != 9 else 0
                    pending.append((tick, lanes[lane].id, msg.velocity, lyric, bend))
                    lyric = ""
                elif pending:
                    start, tid, velocity, words, bend = pending.popleft()
                    if tick > start:
                        spans.append((start, tick, tid, msg.note, velocity, words, bend))
        last = max(last, tick)
        if any(starts.values()):
            raise ValueError("Close all MIDI notes within their own tracks.")
    if not spans:
        raise ValueError("No complete notes in this MIDI file.")

    changes = sorted(tempos)
    elapsed = [0.0]
    for a, b in zip(changes, changes[1:]):
        elapsed.append(elapsed[-1] + (b - a) * tempos[a] / (ppq * 1e6))

    def seconds(tick):
        k = bisect_right(changes, tick) - 1
        return elapsed[k] + (tick - changes[k]) * tempos[changes[k]] / (ppq * 1e6)

    bars = []
    edges = [0]
    meter_changes = sorted(meters)
    key_changes = sorted(keys)
    while edges[-1] < last:
        if len(bars) >= 4000:
            raise ValueError("MIDI exceeds 4,000 measures.")
        start = edges[-1]
        j = bisect_right(meter_changes, start)
        n, d = meters[meter_changes[j - 1]]
        end = start + ppq * n * 4 / d
        if j < len(meter_changes) and meter_changes[j] < end:
            raise ValueError("Place MIDI meter changes on bar boundaries.")
        duration = seconds(end) - seconds(start)
        bpm = min(500, max(10, 60 * n * 4 / d / duration))
        pulses = [(seconds(start + ppq * k * 4 / d) - seconds(start)) / duration for k in range(1, n)]
        if all(abs(v - k / n) < 1e-7 for k, v in enumerate(pulses, 1)):
            pulses = []
        bars.append(
            Measure(
                meter=f"{n}/{d}",
                key=keys[key_changes[bisect_right(key_changes, start) - 1]],
                bpm=bpm,
                start=seconds(start),
                end=seconds(end),
                pulses=pulses,
                section=markers.get(start, ""),
            )
        )
        edges.append(end)
    for tick, text in symbols:
        j = bisect_right(edges, tick) - 1
        if j < len(bars) and len(bars[j].chords) < 128:
            bars[j].chords.append(Symbol(start=(tick - edges[j]) / ppq, symbol=text))
    total = 0
    lines = defaultdict(list)
    for start, end, tid, pitch, velocity, words, bend in sorted(spans):
        # Same-span notes are chords. Other overlaps need independent voices.
        active = lines[tid]
        lane = next((k for k, v in enumerate(active) if v == (start, end)), None)
        if lane is None:
            lane = next((k for k, v in enumerate(active) if v[1] <= start), len(active))
            if lane == len(active):
                active.append(None)
        active[lane] = start, end
        j = bisect_right(edges, start) - 1
        while start < end:
            total += 1
            if total > MAX_NOTES or len(bars[j].notes) >= 8192:
                raise ValueError("Too many MIDI notes after splitting ties.")
            stop = min(end, edges[j + 1])
            bars[j].notes.append(
                EnsembleNote(
                    track=tid,
                    voice=lane + 1,
                    pitch=pitch + round(bend),
                    cents=(bend - round(bend)) * 100,
                    start=(start - edges[j]) / ppq,
                    duration=(stop - start) / ppq,
                    velocity=velocity,
                    lyric=words,
                    tie=stop < end,
                )
            )
            start = stop
            words = ""
            j += 1
    return EnsembleScore(
        title=_text(file.tracks[0].name) or "Imported MIDI", tracks=list(lanes.values()), bars=bars
    )


def read_score(data: bytes, order: list[int] | None = None) -> EnsembleScore:
    """Read a partwise MusicXML/MXL or synchronous standard MIDI file locally."""
    if not data or len(data) > reference.MAX_BYTES:
        raise ValueError("Choose a nonempty MusicXML, MXL or MIDI file up to 12 MiB.")
    try:
        if data.startswith(b"MThd"):
            if order is not None:
                raise ValueError("MIDI is already in performance order.")
            return _midi(data)
        score = _xml(data, order)
        if not any(m.notes for m in score.bars):
            raise ValueError("No sounding notes in this score.")
        return score
    except (
        IndexError,
        KeyError,
        TypeError,
        OverflowError,
        EOFError,
        OSError,
        StructError,
        KeySignatureError,
    ) as exc:
        raise ValueError("Invalid or unsupported MusicXML or MIDI data.") from exc
