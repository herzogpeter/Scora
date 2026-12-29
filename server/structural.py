"""Local review proposals refer to original note boundaries, never array positions."""

from pydantic import BaseModel, ConfigDict, Field

from .music import DURATIONS, PITCH_PATTERN, Note, Project, grid, offsets


class Event(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    pitch: str = Field(pattern=PITCH_PATTERN)
    duration: int = Field(ge=1, le=16, json_schema_extra={"enum": list(DURATIONS)})
    shift: float = Field(ge=-0.49, le=0.49, allow_inf_nan=False)
    tie: bool


class Line(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    part: int = Field(ge=0, le=3)
    notes: list[Event] = Field(min_length=1, max_length=16)


class Edit(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    duration: int = Field(ge=1, le=16)
    lines: list[Line] = Field(min_length=1, max_length=2)


def _replace(bar, start, end, line):
    original = bar.parts[line.part]
    boundary = {t: j for j, (t, _) in enumerate(offsets(original))}
    boundary[sum(n.d for n in original)] = len(original)
    if (
        start not in boundary
        or end not in boundary
        or sum(n.duration for n in line.notes) != end - start
    ):
        raise ValueError
    first, last = boundary[start], boundary[end]
    prior = dict(offsets(original))
    replacement = []
    tick = start
    unchanged = set()
    for event in line.notes:
        if event.duration not in DURATIONS or (tick == 0 and event.shift):
            raise ValueError
        old = prior.get(tick)
        if old and (old.p, old.d, old.shift, old.tie) == (
            event.pitch,
            event.duration,
            event.shift,
            event.tie,
        ):
            replacement.append(old)
            unchanged.add(tick)
        else:
            replacement.append(
                Note(
                    p=event.pitch,
                    d=event.duration,
                    shift=event.shift,
                    tie=event.tie,
                    locked=True,
                    ai_edited=True,
                )
            )
        tick += event.duration
    if replacement == original[first:last]:
        raise ValueError
    for t, n in prior.items():
        if (
            start <= t < end
            and t not in unchanged
            and (n.locked or n.lyric or n.ornament or n.grace or n.triplet)
        ):
            raise ValueError
    new = original[:first] + replacement + original[last:]
    # Slurs index events. Translate both ends by onset or decline a destructive change.
    pos = {t: j for j, (t, n) in enumerate(offsets(new)) if n.p != "R"}
    ticks = list(prior)
    for idx, (v, x, y) in enumerate(bar.slurs):
        if v == line.part:
            if not 0 <= x < y < len(ticks) or ticks[x] not in pos or ticks[y] not in pos:
                raise ValueError
            bar.slurs[idx] = (v, pos[ticks[x]], pos[ticks[y]])
    bar.parts[line.part] = new


def _links(payload, project, i, staff):
    """Validate only changed links, including both edges of the requested range."""
    before = payload.project.bars[i].parts[staff]
    after = project.bars[i].parts[staff]
    if i and project.bars[i - 1].parts[staff][-1].tie:
        if after[0].p != project.bars[i - 1].parts[staff][-1].p:
            raise ValueError
    old = {t + n.d: n.p for t, n in offsets(before) if n.tie}
    new = {t + n.d: n.p for t, n in offsets(after) if n.tie}
    original = dict(offsets(before))
    following = dict(offsets(after))
    if i + 1 < len(project.bars):
        original[project.ticks] = payload.project.bars[i + 1].parts[staff][0]
        following[project.ticks] = project.bars[i + 1].parts[staff][0]
    for t in old.keys() | new.keys():
        target = following.get(t)
        if t in new and (new[t] == "R" or not target or target.p != new[t]):
            raise ValueError
        if old.get(t) != new.get(t):
            if t == project.ticks and i == payload.end:
                raise ValueError
            prior = original.get(t)
            if prior and (prior.lyric or prior.ornament or prior.triplet or prior.locked):
                raise ValueError


def apply(payload, review, selected):
    """A validated preview on a copy. Never mutate the submitted draft."""
    p = payload.project.model_copy(deep=True)
    used = set()
    touched = set()

    def reserve(i, v, a, b):
        keys = {(i, v, t) for t in range(a, b)}
        if keys & used or b > p.ticks or a < p.bars[i].pickup:
            raise ValueError
        used.update(keys)
        if v is not None:
            touched.add((i, v))

    for idx in selected:
        item = review.suggestions[idx]
        i = payload.index if item.bar is None else item.bar - 1
        b = p.bars[i]
        tick = item.tick
        if item.edit is not None:
            if not payload.audio or any(x is not None for x in (item.part, item.pitch, item.figure)):
                raise ValueError
            end = tick + item.edit.duration
            for line in item.edit.lines:
                reserve(i, line.part, tick, end)
                _replace(b, tick, end, line)
        elif item.figure is not None:
            if (
                item.part is not None
                or item.pitch is not None
                or b.figures.get(tick) == item.figure
                or grid(payload.project.bars[i])[3][tick] == "R"
            ):
                raise ValueError
            reserve(i, None, tick, tick + 1)
            b.figures[tick] = item.figure
            b.figures_edited = True
            b.ai_figures = True
        elif item.part is not None or item.pitch is not None:
            if item.part is None or item.pitch is None:
                raise ValueError
            current = dict(offsets(b.parts[item.part]))
            n = current.get(tick)
            if not n or n.p == item.pitch or n.locked or n.p == "R" and not payload.audio:
                raise ValueError
            if item.pitch == "R" and (
                n.lyric
                or n.ornament
                or n.grace
                or any(v == item.part and list(current).index(tick) in (x, y) for v, x, y in b.slurs)
            ):
                raise ValueError
            reserve(i, item.part, tick, tick + n.d)
            n.p = item.pitch
            n.locked = True
            n.ai_edited = True
            n.confidence = None
    for i, v in touched:
        _links(payload, p, i, v)
        if v == 3:
            bass = grid(p.bars[i])[3]
            original = grid(payload.project.bars[i])[3]
            for t in p.bars[i].figures.keys() | p.bars[i].keyboard.keys():
                if bass[t] == "R" and (original[t] != "R" or (i, None, t) in used):
                    raise ValueError
    return Project.model_validate(p.model_dump())
