"""Local, bounded MusicXML import for four monophonic staff roles.

MusicXML measure *positions* are one-based, even when a printed measure number
is 0, repeated or nonnumeric. No files are extracted or external DTDs resolved.
"""

from __future__ import annotations

import re
import uuid
import zipfile
import zlib
from io import BytesIO
from math import isfinite
from xml.etree import ElementTree as ET

from .music import (
    ACC,
    DURATIONS,
    LETTERS,
    MAJOR,
    MINOR,
    NATURAL,
    PARTS,
    Bar,
    Note,
    Project,
    midi,
    parse_figure,
)

MAX_BYTES = 12 * 1024 * 1024
MAX_BARS = 4000
ACCIDENTAL = {"flat": "b", "sharp": "#", "natural": "n", "": ""}
MARKS = {"trill-mark": "trill", "mordent": "mordent", "inverted-mordent": "mordent", "turn": "turn"}


def _xml(data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Choose a nonempty MusicXML file up to 12 MiB.")
    try:
        text = data.decode("utf-8-sig")
        if "\x00" in text or "<!ENTITY" in text:
            raise ValueError("Use UTF-8 MusicXML without XML entity declarations.")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("Cannot read this score. Export as UTF-8 partwise MusicXML.") from exc
    for n, node in enumerate(root.iter()):
        if n > 350000:
            raise ValueError("This score is too large. Split it into smaller sections.")
        node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def _open(data):
    if not data.startswith(b"PK"):
        return _xml(data)
    if len(data) > MAX_BYTES:
        raise ValueError("Choose a compressed MusicXML file up to 12 MiB.")
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            if len(z.infolist()) > 256:
                raise ValueError("Too many members in this MXL file.")

            def read(name, limit):
                info = z.getinfo(name)
                if info.file_size > limit or info.compress_type not in (
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                ):
                    raise ValueError("Unsupported compression or oversized MXL member.")
                with z.open(info) as f:
                    return _xml(f.read(limit + 1))

            listing = read("META-INF/container.xml", 65536)
            rootfile = listing.find("./rootfiles/rootfile")
            if rootfile is None or not rootfile.get("full-path"):
                raise ValueError("The MXL container is missing its main score.")
            return read(rootfile.get("full-path"), MAX_BYTES)
    except (zipfile.BadZipFile, zlib.error, KeyError, RuntimeError, OSError, EOFError) as exc:
        raise ValueError("Cannot read the MXL container. Try uncompressed MusicXML.") from exc


def _suggest(parts):
    mapped = [""] * 4
    rules = (
        r"sopran|vocal|voce|canto|voice|mezzo|singer",
        r"violin|violon(?!cell)|^vln|^vl\b",
        r"violin|violon(?!cell)|^vln|^vl\b",
        r"continuo|basso|cello|bass|^b\.?c\.?$",
    )
    for entry in parts:
        name = entry["name"].strip().lower()
        for i, pattern in enumerate(rules):
            if i == 1 and re.search(r"(ii|2)\.?$", name):
                continue
            if not mapped[i] and re.search(pattern, name):
                mapped[i] = entry["id"]
                break
    free = iter(
        x["id"]
        for x in parts
        if x["id"] not in mapped
        and not re.search(r"harpsichord|cembalo|keyboard|organ|piano", x["name"], re.I)
    )
    return [pid or next(free, "") for pid in mapped]


def _score(data):
    root = _open(data)
    if root.tag != "score-partwise":
        raise ValueError("Choose a partwise MusicXML score.")
    names = {
        x.get("id"): x.findtext("part-name", "").strip() for x in root.findall("part-list/score-part")
    }
    parts = {}
    for x in root.findall("part"):
        pid = x.get("id")
        if not pid or len(pid) > 128 or pid in parts:
            raise ValueError("Each part needs a unique ID.")
        parts[pid] = x.findall("measure")
    if not parts or len(parts) > 128 or not 1 <= max(map(len, parts.values())) <= MAX_BARS:
        raise ValueError("Choose a score with 1–4,000 measures.")
    listing = [dict(id=pid, name=names.get(pid) or pid) for pid in parts]
    return (
        root,
        parts,
        dict(parts=listing, mapping=_suggest(listing), measures=max(map(len, parts.values()))),
    )


def inspect_musicxml(data: bytes) -> dict:
    return _score(data)[2]


def _sequence(measures, order):
    count = len(measures)
    if order is not None:
        if (
            not isinstance(order, list)
            or not 1 <= len(order) <= MAX_BARS
            or any(type(i) is not int or not 1 <= i <= count for i in order)
        ):
            raise ValueError("Enter a list of valid one-based measure positions in performance order.")
        return order
    result = []
    start = 0
    opened = False
    msg = "Specify performance order for endings, jumps or nested repeats."
    for i, m in enumerate(measures, 1):
        if m.find("barline/ending") is not None or any(
            any(s.get(attr) for attr in ("dacapo", "dalsegno", "tocoda", "fine"))
            for s in m.findall(".//sound")
        ):
            raise ValueError(msg)
        repeats = [
            (b.get("location", "right"), r) for b in m.findall("barline") for r in b.findall("repeat")
        ]
        if any(
            location == "middle"
            or r.get("direction") not in ("forward", "backward")
            or (location == "left" and r.get("direction") == "backward")
            for location, r in repeats
        ):
            raise ValueError(msg)
        if any(loc == "left" and r.get("direction") == "forward" for loc, r in repeats):
            if opened:
                raise ValueError(msg)
            opened = True
            start = len(result)
        result.append(i)
        for _, r in repeats:
            if r.get("direction") == "backward":
                times = int(r.get("times", "2"))
                if not 1 <= times <= 8:
                    raise ValueError(msg)
                result.extend(result[start:] * (times - 1))
                start = len(result)
                opened = False
        if any(loc == "right" and r.get("direction") == "forward" for loc, r in repeats):
            if opened:
                raise ValueError(msg)
            opened = True
            start = len(result)
        if len(result) > MAX_BARS:
            raise ValueError("Unfolded score exceeds 4,000 measures.")
    if opened:
        raise ValueError(msg)
    return result


def _key(attr, transpose):
    mode = attr.findtext("mode", "major")
    if mode not in ("major", "minor", "none"):
        raise ValueError("Use a major or minor key signature.")
    scale = MINOR if mode == "minor" else MAJOR
    fifths = int(attr.findtext("fifths", "0"))
    if not -7 <= fifths <= 7:
        raise ValueError("Unsupported key signature.")
    if transpose % 12:
        # Each step around the circle of fifths advances seven semitones.
        fifths = min((f for f in range(-7, 8) if (7 * (f - fifths) - transpose) % 12 == 0), key=abs)
    return scale[7 + fifths] + (" minor" if scale is MINOR else " major")


def _duration(node, divisions, units=4):
    raw = node.findtext("duration")
    if not raw or not raw.strip().isdigit() or not divisions:
        raise ValueError("Missing divisions or duration.")
    ticks, remainder = divmod(int(raw) * units, divisions)
    if remainder or not 1 <= ticks <= 4 * units:
        raise ValueError("Duration is outside the supported sixteenth grid. Expand tuplets first.")
    return ticks


def _pitch(note):
    if note.find("rest") is not None:
        return "R"
    step = note.findtext("pitch/step", "").strip()
    alter = float(note.findtext("pitch/alter", "0"))
    octave = note.findtext("pitch/octave", "").strip()
    if not re.fullmatch("[A-G]", step) or not re.fullmatch("[1-7]", octave) or alter not in (-1, 0, 1):
        raise ValueError("Expected a pitched note in octaves 1–7 with at most one accidental.")
    return step + {-1: "b", 0: "", 1: "#"}[alter] + octave


def _transpose_bar(bar, source, target, semitones):
    """Move written letters and sounding pitches together, including altered figures."""
    degrees = LETTERS.index(target[0]) - LETTERS.index(source[0])

    def moved(i, acc):
        j = (i + degrees) % 7
        change = (NATURAL[i] + ACC[acc] + semitones - NATURAL[j]) % 12
        if change not in (0, 1, 11):
            raise ValueError("Transposition requires a double accidental. Respell the source first.")
        return LETTERS[j], {0: "", 1: "#", 11: "b"}[change]

    def pitch(name):
        letter, acc = moved(LETTERS.index(name[0]), name[1:-1])
        octave = (midi(name) + semitones - ACC[acc]) // 12 - 1
        if not 1 <= octave <= 7:
            raise ValueError("Transposed note exceeds the supported range.")
        return letter + acc + str(octave)

    bass = [n.p for n in bar.parts[3] for _ in range(n.d)]
    for tick, figure in bar.figures.items():
        terms = []
        for number, acc in parse_figure(figure):
            if acc:
                if tick >= len(bass) or bass[tick] == "R":
                    raise ValueError("Transposing altered figures needs a sounding bass.")
                _, acc = moved((LETTERS.index(bass[tick][0]) + number - 1) % 7, acc)
                acc = acc or "n"
            terms.append(acc + str(number))
        bar.figures[tick] = "/".join(terms)
    for line in bar.parts:
        for note in line:
            if note.p != "R":
                note.p = pitch(note.p)
            if note.grace:
                note.grace = pitch(note.grace)


def _stack(node):
    stack = []
    for f in node.findall("figure"):
        a = (f.findtext("prefix") or f.findtext("suffix") or "").strip()
        n = f.findtext("figure-number", "").strip()
        if a not in ACCIDENTAL or (n and not re.fullmatch("[2-9]", n)):
            raise ValueError("Unsupported figure. Use intervals 2–9 with flat, natural or sharp.")
        if a or n:
            stack.append(ACCIDENTAL[a] + (n or "3"))
    return "/".join(stack)


def _split(name, length, **extra):
    while length > 0:
        d = max(d for d in DURATIONS if d <= length)
        length -= d
        yield Note(
            p=name,
            d=d,
            tie=name != "R" and (length > 0 or extra.get("outgoing", False)),
            lyric=extra.get("lyric", ""),
            ornament=extra.get("ornament"),
            grace=extra.get("grace"),
        )
        extra = {"outgoing": extra.get("outgoing", False)}


def _measure(m, divisions, bass):
    notes = []
    figures = {}
    tick = delay = triplet = 0
    grace = None
    slurs = {}
    pairs = []
    for node in m:
        if node.tag == "attributes":
            divisions = int(node.findtext("divisions", str(divisions)))
            if divisions < 0:
                raise ValueError("Divisions must be positive.")
            if (
                node.find("transpose") is not None
                or node.find("measure-style/multiple-rest") is not None
            ):
                raise ValueError("Export in concert pitch with multimeasure rests expanded.")
        elif node.tag == "figured-bass" and bass:
            value = _stack(node)
            if value:
                figures[tick + round(delay / 3)] = value
            if node.find("duration") is not None:
                delay += _duration(node, divisions, 12)
        elif node.tag == "forward":
            d = _duration(node, divisions)
            notes.extend(_split("R", d))
            tick += d
        elif node.tag == "backup" or node.tag == "note" and node.find("chord") is not None:
            raise ValueError("Select one monophonic line per part or split chords and voices first.")
        elif node.tag == "note":
            name = _pitch(node)
            if node.find("grace") is not None:
                if grace or name == "R":
                    raise ValueError("Use a single grace note before a pitched note.")
                grace = name
                continue
            modification = node.find("time-modification")
            if modification is not None:
                if (
                    modification.findtext("actual-notes") != "3"
                    or modification.findtext("normal-notes") != "2"
                    or node.findtext("type", "eighth") != "eighth"
                    or _duration(node, divisions, 12) != 4
                ):
                    raise ValueError("Only complete 3:2 eighth-note triplets are supported.")
                triplet += 1
                d = (1, 2, 1)[triplet - 1]
            elif triplet:
                raise ValueError("Complete the triplet before the next note.")
            else:
                d = _duration(node, divisions)
            ornament = next(
                (MARKS[x.tag] for x in node.findall("notations/ornaments/*") if x.tag in MARKS), None
            )
            if grace:
                ornament = "appoggiatura"
            outgoing = any(
                t.get("type") == "start" for t in node.findall("tie") + node.findall("notations/tied")
            )
            stanza = node.find("lyric")
            lyric = (
                " ".join("".join(x.text or "" for x in stanza.findall("text")).split())
                if stanza is not None
                else ""
            )
            for slur in node.findall("notations/slur"):
                k = slur.get("number", "1")
                if slur.get("type") == "start":
                    slurs[k] = len(notes)
                elif k in slurs and slur.get("type") == "stop":
                    pairs.append((slurs.pop(k), len(notes)))
            notes.extend(
                _split(name, d, outgoing=outgoing, lyric=lyric, ornament=ornament, grace=grace)
            )
            if triplet:
                notes[-1].triplet = triplet
                notes[-1].shift = (0, 1 / 3, -1 / 3)[triplet - 1]
                triplet %= 3
            grace = None
            tick += d
            delay = 0
        if tick > 16:
            raise ValueError("Measure is too long for the supported meters.")
    if grace:
        raise ValueError("A grace note needs a principal note in the same measure.")
    if triplet:
        raise ValueError("Complete the triplet within the measure.")
    return notes, tick, figures, pairs, divisions


def read_musicxml(
    data: bytes,
    *,
    mapping: list[str] | None = None,
    order: list[int] | None = None,
    transpose: int = 0,
    tuning: float = 440,
    bpm: float | None = None,
) -> Project:
    """Parse an edition. Empty IDs are deliberate silent parts. An explicit order overrides repeats."""
    root, parts, info = _score(data)
    ids = info["mapping"] if mapping is None else mapping
    if (
        not isinstance(ids, list)
        or len(ids) != 4
        or any(type(pid) is not str or (pid and pid not in parts) for pid in ids)
    ):
        raise ValueError("Choose four staff roles using part IDs or leave an omitted role empty.")
    active = [parts[pid] for pid in ids if pid]
    if not active or len(active) != len(set(ids) - {""}):
        raise ValueError("Select each part only once and choose at least one part.")
    if type(transpose) is not int or not -24 <= transpose <= 24:
        raise ValueError("Transpose by an integer number of semitones between −24 and 24.")
    count = len(active[0])
    if not count or any(len(part) != count for part in active):
        raise ValueError("Selected parts need the same nonzero measure count.")
    seq = _sequence(active[0], order)
    if order is None:
        for part in active[1:]:
            other = _sequence(part, None)
            if other != seq and other != list(range(1, count + 1)):
                if seq != list(range(1, count + 1)):
                    raise ValueError("Conflicting repeats. Specify performance order.")
                seq = other
    meters = {
        f"{time.findtext('beats')}/{time.findtext('beat-type')}"
        for part in active
        for m in part
        for time in m.findall("attributes/time")
    }
    if len(meters) != 1 or not meters <= {"2/4", "3/4", "4/4", "6/8"}:
        raise ValueError(
            "Supply a single 2/4, 3/4, 4/4 or 6/8 meter. Split changing meters into sections."
        )
    meter = meters.pop()
    ticks = int(meter[0]) * 16 // int(meter[-1])
    keys = {_key(k, transpose) for part in active for m in part for k in m.findall("attributes/key")}
    if len(keys) > 1:
        raise ValueError("Split key signature changes into separate sections.")
    key = keys.pop() if keys else _key(ET.Element("key"), transpose)
    source_key = next(
        (_key(k, 0) for part in active for m in part for k in m.findall("attributes/key")), "C major"
    )
    divisions = [0] * 4
    bars = []
    tempi = []
    tempo = 72.0
    for i in range(count):
        if bpm is None:
            mark = next(
                (
                    s.get("tempo")
                    for part in active
                    for s in part[i].findall(".//sound")
                    if s.get("tempo")
                ),
                None,
            )
            if mark:
                tempo = float(mark)
        else:
            tempo = float(bpm)
        if not isfinite(tempo) or not 25 <= tempo <= 240:
            raise ValueError("Specify a tempo between 25 and 240 quarter notes per minute.")
        tempi.append(tempo)
        groups = []
        for v, pid in enumerate(ids):
            if not pid:
                groups.append(([], 0, {}, []))
                continue
            try:
                notes, length, figures, slurs, divisions[v] = _measure(
                    parts[pid][i], divisions[v], v == 3
                )
                if length > ticks:
                    raise ValueError("Written durations exceed the meter.")
            except ValueError as exc:
                raise ValueError(f"Measure {i + 1}, {PARTS[v]}. {exc}") from exc
            groups.append((notes, length, figures, slurs))
        lengths = {length for notes, length, _, _ in groups if any(n.p != "R" for n in notes)}
        if len(lengths) > 1:
            raise ValueError(
                f"Measure {i + 1} has inconsistent durations. Include rests in shorter parts."
            )
        length = next(iter(lengths), max(g[1] for g in groups) or ticks)
        pickup = ticks - length if i == 0 else 0
        if length < ticks and i not in (0, count - 1):
            raise ValueError(f"Measure {i + 1} is incomplete. Add the missing rests.")
        lines = []
        marks = []
        stack = {}
        for v, (notes, span, figures, slurs) in enumerate(groups):
            if span != length:
                notes = list(_split("R", length))
            lead = list(_split("R", pickup))
            lines.append(lead + notes + list(_split("R", ticks - length - pickup)))
            marks.extend((v, a + len(lead), b + len(lead)) for a, b in slurs)
            if v == 3:
                stack = {t + pickup: f for t, f in figures.items()}
        bars.append(
            Bar(
                parts=lines,
                slurs=marks,
                pickup=pickup,
                source_measure=i + 1,
                figures=stack,
                figures_edited=bool(stack),
            )
        )
        if transpose:
            _transpose_bar(bars[-1], source_key, key, transpose)
    unfolded = [bars[j - 1].model_copy(deep=True) for j in seq]
    for v in range(4):
        prev = None
        for i, bar in enumerate(unfolded):
            if prev and seq[i] != seq[i - 1] + 1:
                prev.tie = False
            for n in bar.parts[v]:
                if prev and prev.tie and n.p != prev.p:
                    prev.tie = False
                prev = n
        prev.tie = False
    starts = [0.0]
    for j in seq:
        starts.append(starts[-1] + ticks * 15 / tempi[j - 1])
    title = root.findtext("work/work-title") or root.findtext("movement-title") or "MusicXML reference"
    return Project(
        id=uuid.uuid4().hex,
        title=title.strip()[:120] or "MusicXML reference",
        key=key,
        meter=meter,
        tuning=tuning,
        bpm=tempi[seq[0] - 1],
        bars=unfolded,
        starts=starts,
        duration=starts[-1],
        model="MusicXML reference",
    )
