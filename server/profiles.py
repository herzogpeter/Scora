"""Editable starting ensembles, with sounding ranges and zero-based General MIDI programs."""

from .ensemble import Track

INSTRUMENTS = {}


def add(id, name, family, prog, low, high, clef="treble", shift=0, strings=()):
    INSTRUMENTS[id] = Track(
        id=id,
        name=name,
        family=family,
        program=prog,
        low=low,
        high=high,
        clef=clef,
        transpose=shift,
        strings=list(strings),
    )


add("line", "Melody", "other", 0, 0, 127)
add("lead", "Lead voice", "voice", 53, 40, 91)
add("s", "Soprano", "voice", 52, 60, 84)
add("a", "Alto", "voice", 52, 53, 77)
add("t", "Tenor", "voice", 52, 48, 72, "treble", -12)
add("b", "Bass", "voice", 52, 36, 64, "bass")
add("rh", "Piano · right", "piano", 0, 36, 108)
add("lh", "Piano · left", "piano", 0, 21, 84, "bass")
add("keys", "Keys", "piano", 4, 28, 100)
add("vn1", "Violin I", "strings", 40, 55, 103)
add("vn2", "Violin II", "strings", 40, 55, 103)
add("va", "Viola", "strings", 41, 48, 88, "alto")
add("vc", "Cello", "strings", 42, 36, 81, "bass")
add("gtr", "Guitar", "guitar", 25, 40, 88, "treble", -12, (64, 59, 55, 50, 45, 40))
add("eg", "Electric guitar", "guitar", 29, 40, 88, "tab", -12, (64, 59, 55, 50, 45, 40))
add("bass", "Electric bass", "bass", 33, 28, 67, "bass", -12, (43, 38, 33, 28))
add("kit", "Drum kit", "drums", 0, 35, 81, "percussion")
add("reed", "Tenor sax", "woodwind", 66, 44, 78, "treble", -14)
add("db", "Double bass", "bass", 43, 28, 67, "bass", -12)
add("synth", "Synth lead", "synth", 80, 36, 104)
add("pad", "Pad", "synth", 89, 36, 91)
add("sub", "Synth bass", "bass", 38, 24, 60, "bass")
add("fl", "Flute", "woodwind", 73, 60, 96)
add("ob", "Oboe", "woodwind", 68, 58, 91)
add("cl", "B♭ clarinet", "woodwind", 71, 50, 94, "treble", -2)
add("bn", "Bassoon", "woodwind", 70, 34, 75, "bass")
add("hn", "Horn in F", "brass", 60, 34, 77, "treble", -7)
add("tp", "B♭ trumpet", "brass", 56, 52, 82, "treble", -2)
add("tb", "Trombone", "brass", 57, 40, 72, "bass")
add("tuba", "Tuba", "brass", 58, 26, 60, "bass")
add("timp", "Timpani", "other", 47, 38, 57, "bass")
add("hp", "Harp", "other", 46, 23, 103)
add("solo", "Solo line", "other", 73, 21, 108)

# Keep templates independent from the list of available acoustic decoders.
TEMPLATES = {
    "general": ("General", "A single line to start a custom arrangement.", "line"),
    "solo": ("Solo instrument", "One melodic line with a configurable instrument.", "solo"),
    "piano": ("Piano", "Two hands with independent chords and overlapping notes.", "rh lh"),
    "chamber": (
        "Classical chamber",
        "A string quartet with individual ranges and clefs.",
        "vn1 vn2 va vc",
    ),
    "satb": ("SATB choir", "Four independent vocal parts with editable text.", "s a t b"),
    "renaissance": (
        "Renaissance",
        "Four-part vocal counterpoint and a modal listening context.",
        "s a t b",
    ),
    "romantic": ("Romantic", "Melody with a two-staff keyboard accompaniment.", "vn1 rh lh"),
    "pop": ("Pop", "Lead vocal, keys, guitar, bass and kit.", "lead keys gtr bass kit"),
    "rock": ("Rock", "Vocal, electric guitar with tablature, bass and kit.", "lead eg bass kit"),
    "jazz": ("Jazz", "Reed lead, keys, double bass and kit.", "reed keys db kit"),
    "folk": ("Folk", "Vocal or instrumental melody, fiddle and guitar.", "lead vn1 gtr"),
    "electronic": (
        "Electronic",
        "Lead, sustained pad, synth bass and programmed drums.",
        "synth pad sub kit",
    ),
    "orchestra": (
        "Orchestra",
        "Woodwinds, brass, timpani, harp and a five-part string section.",
        "fl ob cl bn hn tp tb tuba timp hp vn1 vn2 va vc db",
    ),
}


def tracks(profile):
    return [INSTRUMENTS[k].model_copy(deep=True) for k in TEMPLATES[profile][2].split()]


def catalog():
    return [
        dict(id=k, name=name, description=description, tracks=tracks(k))
        for k, (name, description, _) in TEMPLATES.items()
    ]


def orchestra_desks():
    """Every available staff has its own stable ID, written transposition and range."""
    result = []
    for part in tracks("orchestra"):
        result.append(part)
        for n in range(2, 5):
            result.append(
                part.model_copy(
                    deep=True, update={"id": f"{part.id}_{n}", "name": f"{part.name} · {n}"}
                )
            )
    result.extend(INSTRUMENTS[k].model_copy(deep=True) for k in ("lead", "kit"))
    return result
