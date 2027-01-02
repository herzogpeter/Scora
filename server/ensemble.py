"""Version 2 documents. Local offsets in quarter notes, timestamps in recording seconds.

A part has a stable identifier, independent of score order. Rests are gaps.
The original Baroque document remains the authority for its editorial apparatus.
"""

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from .music import PARTS, Project, fifths, midi, offsets


def uid():
    return uuid4().hex


Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Text = Annotated[str, Field(max_length=160, pattern=r"^[^\x00-\x1f]*$")]
Midi = Annotated[int, Field(ge=0, le=127)]
Family = Literal[
    "voice", "strings", "woodwind", "brass", "piano", "guitar", "bass", "drums", "synth", "other"
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Track(Record):
    id: Identifier
    name: Text
    family: Family = "other"
    program: Midi = 0
    clef: Literal["treble", "bass", "alto", "tenor", "percussion", "tab"] = "treble"
    low: Midi = 0
    high: Midi = 127
    transpose: int = Field(0, ge=-36, le=36)
    strings: list[Midi] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def playable(self):
        if self.low > self.high or not self.name.strip():
            raise ValueError("Give every instrument a name and an ordered pitch range.")
        if self.clef == "tab" and not self.strings:
            raise ValueError("Enter open-string pitches for tablature.")
        return self


class Alternative(Record):
    track: Identifier
    support: float = Field(ge=0, le=1)


class EnsembleNote(Record):
    alternatives: list[Alternative] = Field(default_factory=list, max_length=8)
    id: Identifier = Field(default_factory=uid)
    track: Identifier
    voice: int = Field(1, ge=1, le=128)
    pitch: Midi
    start: float = Field(ge=0)
    duration: float = Field(gt=0)
    cents: float = Field(0, ge=-100, le=100)
    velocity: int = Field(80, ge=1, le=127)
    lyric: Text = ""
    tie: bool = False
    confidence: float | None = Field(None, ge=0, le=1)
    locked: bool = False
    string: int | None = Field(None, ge=1, le=16)
    fret: int | None = Field(None, ge=0, le=48)
    technique: Text = ""
    tuplet: int = Field(0, ge=0, le=32)
    offset: float = Field(0, ge=-1, le=1)


class Symbol(Record):
    start: float = Field(ge=0)
    symbol: Text


class Measure(Record):
    protected: bool = Field(False, strict=True)
    meter: str = Field("4/4", pattern=r"^([1-9]|[12][0-9]|3[0-2])/(1|2|4|8|16|32)$")
    key: Text = "C major"
    bpm: float = Field(120, ge=10, le=500)
    start: float = Field(0, ge=0)
    end: float = Field(2, gt=0)
    notes: list[EnsembleNote] = Field(default_factory=list, max_length=8192)
    chords: list[Symbol] = Field(default_factory=list, max_length=128)
    section: Text = ""
    pulses: list[float] = Field(default_factory=list, max_length=31)
    swing: float = Field(0.5, ge=0.5, le=0.75)

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        # Keep unprotected v2 files and their original regrid fingerprints unchanged.
        data = handler(self)
        if not self.protected:
            data.pop("protected", None)
        return data

    @property
    def quarters(self):
        a, b = map(int, self.meter.split("/"))
        return 4 * a / b

    @model_validator(mode="after")
    def validate_measure(self):
        try:
            fifths(self.key)
        except (KeyError, ValueError):
            raise ValueError("Choose a standard major or minor key signature.") from None
        if self.end <= self.start:
            raise ValueError("Bar boundaries must increase.")
        if self.pulses:
            edges = [0, *self.pulses, 1]
            if len(edges) != int(self.meter.split("/")[0]) + 1 or any(
                b <= a for a, b in zip(edges, edges[1:])
            ):
                raise ValueError("Check the beat positions within the bar.")
        q = self.quarters
        if any(
            n.start + n.duration > q + 1e-6
            or n.tuplet == 1
            or n.start + n.offset < -1e-6
            or n.offset >= n.duration
            or n.start + n.offset >= q
            for n in self.notes
        ):
            raise ValueError("Check note positions, lengths and tuplet counts against the meter.")
        if any(c.start >= q or not c.symbol.strip() for c in self.chords):
            raise ValueError("Chord symbols must fall within the measure.")
        return self


class EnsembleScore(Record):
    version: Literal[2] = 2
    accepted: list[Identifier] = Field(default_factory=list, max_length=50000)
    id: str = Field(default_factory=uid, pattern=r"^[0-9a-f]{32}$")
    title: Text = "Untitled ensemble"
    profile: Identifier = "general"
    tuning: float = Field(440, ge=300, le=550)
    tracks: list[Track] = Field(min_length=1, max_length=64)
    bars: list[Measure] = Field(min_length=1, max_length=4000)
    audio: bool = False
    captured: bool = False
    assisted: bool = False
    revision: int = Field(0, ge=0)

    @model_validator(mode="after")
    def validate_document(self):
        tracks = {t.id: t for t in self.tracks}
        if len(tracks) != len(self.tracks) or not self.title.strip():
            raise ValueError("Name the score and use distinct instrument IDs.")
        ids = set()
        for index, b in enumerate(self.bars):
            if index and abs(self.bars[index - 1].end - b.start) > 1e-5:
                raise ValueError(f"Bar {index + 1} must start at the preceding boundary.")
            for n in b.notes:
                if n.track not in tracks or n.id in ids:
                    raise ValueError("Check note IDs and staff assignments.")
                ids.add(n.id)
                t = tracks[n.track]
                if (n.string is None) != (n.fret is None) or (
                    n.string
                    and (n.string > len(t.strings) or t.strings[n.string - 1] + n.fret != n.pitch)
                ):
                    raise ValueError("String and fret must correspond to the sounding pitch.")
        return self


def from_aria(p: Project) -> EnsembleScore:
    tracks = [
        Track(
            id=f"v{i}", name=name, family=family, program=program, clef="bass" if i == 3 else "treble"
        )
        for i, (name, family, program) in enumerate(
            zip(PARTS, ("voice", "strings", "strings", "bass"), (53, 40, 40, 42))
        )
    ]
    measures = []
    for j, bar in enumerate(p.bars):
        notes = []
        for v, line in enumerate(bar.parts):
            for tick, n in offsets(line):
                if n.p == "R":
                    continue
                attack = tick / 4
                if n.triplet:
                    attack = (tick - [0, 1, 3][n.triplet - 1]) / 4 + (n.triplet - 1) / 3
                notes.append(
                    EnsembleNote(
                        track=tracks[v].id,
                        pitch=midi(n.p),
                        start=attack,
                        duration=1 / 3 if n.triplet else n.d / 4,
                        offset=0 if n.triplet else n.shift / 4,
                        tuplet=3 if n.triplet else 0,
                        tie=n.tie,
                        technique=n.ornament or "",
                        lyric=n.lyric,
                        locked=n.locked,
                        confidence=n.confidence,
                    )
                )
        measures.append(
            Measure(
                start=p.starts[j], end=p.starts[j + 1], key=p.key, bpm=p.bpm, meter=p.meter, notes=notes
            )
        )
    return EnsembleScore(
        title=p.title[:142] + " · Ensemble", tracks=tracks, bars=measures, tuning=p.tuning
    )
