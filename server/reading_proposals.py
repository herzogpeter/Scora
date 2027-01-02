"""Local differences between an independent passage and its exact saved source."""

from collections import Counter

from . import audio, phrase_review
from .ensemble_export import PPQ, _collect


def _same_grid(original, reading):
    # A recorded endpoint can differ by one sample after slicing the WAV.
    return (
        abs(original.start - reading.start) <= 1 / audio.SR
        and abs(original.end - reading.end) <= 1 / audio.SR
        and original.meter == reading.meter
        and original.key == reading.key
        and original.bpm == reading.bpm
        and original.swing == reading.swing
        and all(
            abs(at - i / (len(original.pulses) + 1)) < 1e-7 for i, at in enumerate(original.pulses, 1)
        )
    )


def _unmatched(notes, other):
    """Cancel identical attacks one-to-one, including repeated unisons."""

    def key(n):
        return n.track, n.voice, n.pitch, n.cents, round(n.start * PPQ), round(n.duration * PPQ)

    remaining = Counter(map(key, other))
    for n in notes:
        k = key(n)
        if remaining[k]:
            remaining[k] -= 1
        else:
            yield n


def _related(a, b):
    # Match an instrument move or pitch change at the same onset, or a timing
    # change to an overlapping instance of the same pitch on the same staff.
    if round(a.start * PPQ) == round(b.start * PPQ):
        return a.pitch == b.pitch or (a.track == b.track and a.voice == b.voice)
    return (
        a.track == b.track
        and a.pitch == b.pitch
        and a.start < b.start + b.duration
        and b.start < a.start + a.duration
    )


def compare(score, reading, draft):
    index = next((i for i, b in enumerate(score.bars) if b.start == reading.bars[0].start), None)
    count = len(reading.bars)
    if not score.audio or index is None or count > 8 or index + count > len(score.bars):
        raise ValueError("The passage boundaries differ.")
    if score.tracks != reading.tracks or score.tuning != reading.tuning:
        raise ValueError("The instruments or tuning differ.")
    req = phrase_review.Request(score=score, index=index, count=count)
    if not all(_same_grid(a, b) for a, b in zip(req.bars, reading.bars)):
        raise ValueError("The bar lines, key or timing differ. Check Rhythm before moving notes.")
    if sum(len(b.notes) for b in req.bars) > 1024:
        raise ValueError("Choose a shorter passage with at most 1,024 notes.")

    # Keep ties, uncertain attacks and microtones available for comparison only.
    _, incoming, _, _, _ = _collect(reading)
    uncertain = [n for n in draft.notes if n.uncertain]
    groups = []
    total = 0
    for i, (a, b) in enumerate(zip(req.bars, reading.bars), index):
        old = list(_unmatched(a.notes, b.notes))
        new = list(_unmatched(b.notes, a.notes))
        total += len(old) + len(new)
        for n in new:
            if n.tie or n.id in incoming or n.cents or len(groups) >= 64:
                continue
            at = b.start - reading.bars[0].start + n.start * (b.end - b.start) / b.quarters
            if any(
                abs(u.start - at) <= 0.00025
                and u.pitch == n.pitch
                and score.tracks[u.staff].id == n.track
                for u in uncertain
            ):
                continue
            # Do not erase a note just because the second listener omitted it.
            # Ambiguous many-to-one and one-to-many matches are comparison only.
            pair = [o for o in old if _related(o, n)]
            if len(pair) > 1 or (pair and sum(_related(pair[0], x) for x in new) > 1):
                continue
            reason = "The listener heard an additional note."
            if pair:
                fields = ("track", "pitch", "voice", "start", "duration")
                labels = {"track": "instrument", "start": "attack"}
                changes = [labels.get(k, k) for k in fields if getattr(pair[0], k) != getattr(n, k)]
                reason = "Check the " + ", ".join(changes) + " against the recording."
            groups.append(
                phrase_review.Group(
                    reason=reason,
                    remove=[o.id for o in pair],
                    add=[
                        phrase_review.Addition(
                            bar=i,
                            track=n.track,
                            voice=n.voice,
                            pitch=n.pitch,
                            start=n.start,
                            duration=n.duration,
                        )
                    ],
                )
            )
    result = phrase_review.validate(req, phrase_review.Result(heard=True, summary="", groups=groups))
    # Preserve the musician's dynamics on a one-to-one correction.
    dynamics = {n.id: n.velocity for b in req.bars for n in b.notes}
    for g in result["groups"]:
        if g["remove"]:
            g["add"][0]["note"]["velocity"] = dynamics[g["remove"][0]]
    offered = sum(len(g["remove"]) + len(g["add"]) for g in result["groups"])
    summary = "Review the proposed changes by ear." if offered else "No changes proposed."
    if offered < total:
        summary += " Other differences need manual review. Unmatched notes stay in place."
    return dict(index=index, count=count, summary=summary, groups=result["groups"])
