"""Exchange spans without erasing occupied destinations. Preserve reviewed intervals on new passes."""

from pydantic import BaseModel, Field, model_validator

from .figure_context import contextual_suggestions
from .music import DURATIONS, Bar, Project, offsets, suggested


class Exchange(BaseModel):
    bar: Bar
    source: int = Field(ge=0, le=3)
    index: int = Field(ge=0, le=15)
    target: int = Field(ge=0, le=3)

    @model_validator(mode="after")
    def valid(self):
        lengths = {sum(n.d for n in part) for part in self.bar.parts}
        if len(lengths) != 1 or not 0 < lengths.pop() <= 16:
            raise ValueError("Finish the durations before moving notes.")
        if self.source == self.target or self.index >= len(self.bar.parts[self.source]):
            raise ValueError("Choose a note and a different destination.")
        return self


def span(part, start, stop, pin=False):
    """Cut across a duration only when necessary. Keep legal dotted durations."""
    for t, note in offsets(part):
        length = min(t + note.d, stop) - max(t, start)
        while length > 0:
            d = max(x for x in DURATIONS if x <= length)
            update = {
                "d": d,
                "tie": note.p != "R" and (d < length or (note.tie and t + note.d <= stop)),
            }
            if start > t or length < min(t + note.d, stop) - max(t, start):
                update.update(ornament=None, grace=None, shift=0, lyric="")
            if pin:
                update.update(locked=True, confidence=None, ai_edited=False)
            yield note.model_copy(update=update)
            length -= d


def exchange(req: Exchange):
    bar = req.bar.model_copy(deep=True)
    src, dst = req.source, req.target
    start, n = list(offsets(bar.parts[src]))[req.index]
    end = start + n.d
    for staff in (src, dst):
        for t, item in offsets(bar.parts[staff]):
            if item.triplet and t < end and t + item.d > start:
                raise ValueError("Remove the triplet grouping before exchanging individual notes.")
    for v, w in ((src, dst), (dst, src)):
        old = req.bar.parts[v]
        bar.parts[v] = [
            *span(old, 0, start),
            *span(req.bar.parts[w], start, end, True),
            *span(old, end, 16),
        ]
    if 0 in (src, dst):
        # Lyrics belong to the singer. Retain a syllable at the same onset,
        # even if a different instrument supplied the replacement pitch.
        lyrics = {t: n.lyric for t, n in offsets(req.bar.parts[0]) if n.lyric}
        vocal = dict(offsets(bar.parts[0]))
        for t, lyric in lyrics.items():
            if t not in vocal or vocal[t].p == "R":
                raise ValueError(
                    "Move or clear the affected syllable in Lyrics before exchanging this passage."
                )
            vocal[t].lyric = lyric
        for note in bar.parts[dst if src == 0 else src]:
            note.lyric = ""
    bar.slurs = [s for s in bar.slurs if s[0] not in (src, dst)]
    return bar


def preserve(part, estimate):
    notes = []
    pos = 0
    for t, n in offsets(part):
        if n.locked:
            notes.extend(span(estimate, pos, t))
            notes.append(n)
            pos = t + n.d
    notes.extend(span(estimate, pos, 16))
    return notes


def merge(project: Project, estimates: list[Bar]):
    result = project.model_copy(deep=True)
    refresh = [
        i
        for i, b in enumerate(project.bars)
        if not b.figures_edited
        and not b.source_measure
        and b.figures
        in (suggested(b, project.key), contextual_suggestions(project.bars, project.key, i))
    ]
    # Preserve entire reviewed links, including their endpoint across a barline.
    # A partial tuplet would no longer fit the duration model.
    for v in range(4):
        continuation = None
        for bar in result.bars:
            for t, n in offsets(bar.parts[v]):
                if n.triplet or t < bar.pickup or n.lyric or n.ornament or n.p == continuation:
                    n.locked = True
                continuation = n.p if n.locked and n.tie else None
    for bar, new in zip(result.bars, estimates, strict=True):
        for v, part in enumerate(bar.parts):
            merged = preserve(part, new.parts[v])
            if [(n.p, n.d) for n in part] != [(n.p, n.d) for n in merged]:
                bar.slurs = [s for s in bar.slurs if s[0] != v]
            bar.parts[v] = merged
    for v in range(4):
        previous = None
        for b in result.bars:
            for n in b.parts[v]:
                if previous is not None and previous.tie and previous.p != n.p:
                    previous.tie = False
                previous = n
    for i in refresh:
        result.bars[i].figures = contextual_suggestions(result.bars, result.key, i)
    return Project.model_validate(result.model_dump())
