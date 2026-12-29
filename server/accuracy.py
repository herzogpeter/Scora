"""Compare two independent, performance-ordered scores without changing either.

Measures use the four named parts. Exact written matching never shifts a bar to
make a draft fit. Acoustic time is measured on the two supplied beat maps, which
must refer to the same recording. No generated keyboard or ornament playback is
counted as additional reference notes.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from heapq import merge
from itertools import groupby
from math import log2
from operator import itemgetter

from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching

from .music import LETTERS, PARTS, Project, degree, grid, midi, offsets, parse_figure, signature


def summary(p: Project) -> dict:
    """Assignment coverage, independent of historical rules and reference data."""
    notes = scored = pinned = low = 0
    confidence = 0.0
    uncertain = set()
    for i, b in enumerate(p.bars):
        for part in b.parts:
            for n in part:
                if n.p == "R":
                    continue
                notes += 1
                if n.locked:
                    pinned += 1
                elif n.confidence is not None:
                    scored += 1
                    confidence += n.confidence
                    if n.confidence < 0.65:
                        low += 1
                        uncertain.add(i)
    return dict(
        notes=notes,
        scored=scored,
        pinned=pinned,
        low=low,
        uncertain_bars=len(uncertain),
        coverage=scored / notes if notes else None,
        mean_confidence=confidence / scored if scored else None,
    )


def _metric(matched, estimated, reference, applicable=True):
    return dict(
        matched=matched,
        estimated=estimated,
        reference=reference,
        precision=matched / estimated if estimated and applicable else None,
        recall=matched / reference if reference and applicable else None,
        f1=2 * matched / (estimated + reference) if estimated + reference and applicable else None,
    )


def _overlap(estimated, reference, applicable=True):
    est, ref = Counter(estimated), Counter(reference)
    return _metric((est & ref).total(), est.total(), ref.total(), applicable)


@dataclass(frozen=True)
class _Event:
    """Integer notation times in twelfths of a quarter, independent of playback shifts."""

    bar: int
    tick: int
    pitch: str
    duration: int
    start: float
    end: float
    confidence: float | None

    @property
    def onset(self):
        return self.bar, self.tick, midi(self.pitch)

    @property
    def key(self):
        return (*self.onset, self.duration)


def _events(p, staff):
    events = []
    tied = False
    for i, bar in enumerate(p.bars):
        pulse = [0.0, *bar.pulse, 1.0]
        a, b = p.starts[i : i + 2]

        def time(t):
            phase = t / p.ticks * (len(pulse) - 1)
            beat = min(int(phase), len(pulse) - 2)
            fraction = pulse[beat] + (phase - beat) * (pulse[beat + 1] - pulse[beat])
            return a + (b - a) * fraction

        part = list(offsets(bar.parts[staff]))
        edges = [time(t + n.shift) for t, n in part] + [b]
        for j, (t, n) in enumerate(part):
            tick = _written_tick(t, n)
            duration = 4 if n.triplet else n.d * 3
            if tied and events[-1].pitch == n.p:
                old = events[-1]
                events[-1] = _Event(
                    old.bar,
                    old.tick,
                    n.p,
                    old.duration + duration,
                    old.start,
                    edges[j + 1],
                    None if n.locked else old.confidence,
                )
            elif n.p != "R":
                events.append(
                    _Event(
                        i + 1,
                        tick,
                        n.p,
                        duration,
                        edges[j],
                        edges[j + 1],
                        None if n.locked else n.confidence,
                    )
                )
            tied = n.p != "R" and getattr(n, "tie", False)
    return events


def _written_tick(t, n):
    return 3 * t + (0, 0, 1, -1)[n.triplet]


def _calibration(parts, shared):
    """Pair written attacks once, independent of model confidence.

    Match unisons to the same staff first, then equal lengths, then staff order.
    All attacks participate before filtering out editor-pinned or unscored notes.
    This avoids awarding the same reference note to several estimated voices.
    """
    breaks = (0.0, 0.5, 0.65, 0.8, 0.9, 1.0)
    bins = [
        dict(low=a, high=b, count=0, mean_confidence=0.0, pitch_attack=0, duration=0, staff=0, exact=0)
        for a, b in zip(breaks, breaks[1:])
    ]

    def stream(notes, side, voice):
        for n in notes:
            if n.bar > shared:
                break
            yield n.onset, side, voice, n

    streams = [
        stream(notes, side, v) for v, pair in enumerate(parts) for side, notes in enumerate(pair)
    ]
    reference = estimates = missed = extra = scored = 0
    for _, group in groupby(merge(*streams, key=itemgetter(0)), key=itemgetter(0)):
        est, ref = {}, {}
        for _, side, voice, event in group:
            (ref if side else est)[voice] = event
        estimates += len(est)
        reference += len(ref)
        matched = {v: (v, ref.pop(v)) for v in est if v in ref}
        for same_length in (True, False):
            for v, e in est.items():
                if v in matched:
                    continue
                staff = next(
                    (s for s, r in ref.items() if not same_length or e.duration == r.duration), None
                )
                if staff is not None:
                    matched[v] = (staff, ref.pop(staff))
        missed += len(ref)
        extra += len(est) - len(matched)
        for v, e in est.items():
            if e.confidence is None:
                continue
            scored += 1
            row = bins[bisect_right(breaks[1:-1], e.confidence)]
            row["count"] += 1
            row["mean_confidence"] += e.confidence
            if v in matched:
                staff, r = matched[v]
                row["pitch_attack"] += 1
                row["duration"] += e.duration == r.duration
                row["staff"] += v == staff
                row["exact"] += v == staff and e.duration == r.duration
    if not reference:
        return None
    for row in bins:
        n = row["count"]
        row["mean_confidence"] = row["mean_confidence"] / n if n else None
    return dict(
        shared_bars=shared,
        reference=reference,
        estimates=estimates,
        scored=scored,
        missed=missed,
        extra=extra,
        bins=bins,
    )


def _acoustic_matches(est, ref, cents):
    """Maximum one-to-one matches, including clusters of close repeated attacks."""
    if not est or not ref:
        return 0, 0
    starts = [e.start for e in ref]
    onsets, full = [], []
    window = 0.05 + 1e-9
    for i, e in enumerate(est):
        lo = bisect_left(starts, e.start - window)
        hi = bisect_right(starts, e.start + window)
        for j in range(lo, hi):
            r = ref[j]
            if abs((midi(e.pitch) - midi(r.pitch)) * 100 + cents) > 50 + 1e-9:
                continue
            onsets.append((i, j))
            if abs(e.end - r.end) <= max(0.05, 0.2 * (r.end - r.start)) + 1e-9:
                full.append((i, j))

    def matched(edges):
        if not edges:
            return 0
        graph = csr_matrix(([1] * len(edges), tuple(zip(*edges))), shape=(len(est), len(ref)))
        return int((maximum_bipartite_matching(graph, perm_type="column") >= 0).sum())

    return matched(onsets), matched(full)


def _normalized(figure, bass, key):
    """Expand conventional missing intervals, preserving alterations and ninths."""
    terms = set(parse_figure(figure))
    numbers = {n for n, _ in terms}
    if 2 in numbers:
        implied = {4, 6}
    elif {4, 3} <= numbers:
        implied = {6}
    elif 6 in numbers:
        implied = set() if 4 in numbers else {3}
    elif 4 in numbers:
        implied = {5}
    else:
        implied = {3, 5}
    terms.update((n, "") for n in implied - numbers)
    sig = signature(key)

    # A bare accidental applies to the third. Resolve unmarked degrees against
    # the signature so a supplied natural remains significant in a sharp key.
    def alteration(n, acc):
        letter = LETTERS[(degree(bass) + n - 1) % 7]
        return acc or sig.get(letter, "n")

    return tuple(sorted({(n, alteration(n, acc)) for n, acc in terms}))


def _figures(p, normalized):
    for i, b in enumerate(p.bars):
        bass = grid(b)[3]
        times = {t: _written_tick(t, n) for t, n in offsets(b.parts[3])}
        for t, f in b.figures.items():
            pitch = bass[t]
            value = _normalized(f, pitch, p.key) if normalized and pitch != "R" else f
            yield i, times.get(t, 3 * t), midi(pitch), value


def _diagnostics(p, reference, pairs):
    def marks(score, field):
        for i, bar in enumerate(score.bars):
            for v, part in enumerate(bar.parts):
                for t, n in offsets(part):
                    if n.p == "R":
                        continue
                    value = getattr(n, field)
                    if value:
                        yield (
                            i,
                            v,
                            _written_tick(t, n),
                            n.p,
                            value,
                            n.grace if field == "ornament" else None,
                        )

    def chords(side):
        counts = Counter(e.onset for pair in pairs for e in pair[side])
        return [k for k, count in counts.items() if count > 1]

    delta = [abs(a - b) for a, b in zip(p.starts, reference.starts)]
    est = [e.key for row, _ in pairs for e in row]
    ref = [e.key for _, row in pairs for e in row]
    return dict(
        meter_matches=p.meter == reference.meter,
        pickup_matches=p.bars[0].pickup == reference.bars[0].pickup,
        timing=dict(
            paired=len(delta),
            mean_ms=sum(delta) * 1000 / len(delta),
            maximum_ms=max(delta) * 1000,
            within_100ms=sum(d <= 0.10000001 for d in delta),
            unpaired=abs(len(p.starts) - len(reference.starts)),
        ),
        spelling=_overlap(marks(p, "p"), marks(reference, "p")),
        ties=_overlap(marks(p, "tie"), marks(reference, "tie")),
        ornaments=_overlap(marks(p, "ornament"), marks(reference, "ornament")),
        unison_attacks=_overlap(chords(0), chords(1)),
        exact_without_staff=_overlap(est, ref),
    )


def compare(p: Project, reference: Project) -> dict:
    """Return fractions in [0, 1]. Undefined rates are null, including silent pairs."""
    by_staff, examples = {}, []
    pairs = []
    onset = acoustic_onset = acoustic = 0
    cents = 1200 * log2(p.tuning / reference.tuning)
    for v, staff in enumerate(PARTS):
        est, ref = _events(p, v), _events(reference, v)
        pairs.append((est, ref))
        by_staff[staff] = _overlap((e.key for e in est), (e.key for e in ref))
        onset += _overlap((e.onset for e in est), (e.onset for e in ref))["matched"]
        attacks, complete = _acoustic_matches(est, ref, cents)
        acoustic_onset += attacks
        acoustic += complete
        for kind, side, other in (("extra", est, ref), ("missing", ref, est)):
            available = Counter(e.key for e in other)
            count = 0
            for e in side:
                if available[e.key]:
                    available[e.key] -= 1
                else:
                    examples.append(
                        dict(
                            bar=e.bar,
                            tick=e.tick / 3,
                            staff=staff,
                            kind=kind,
                            pitch=e.pitch,
                            duration=e.duration / 3,
                        )
                    )
                    count += 1
                    if count >= 12:
                        break
    matched, estimated, expected = (
        sum(m[key] for m in by_staff.values()) for key in ("matched", "estimated", "reference")
    )
    rates = [m["f1"] for m in by_staff.values() if m["f1"] is not None]
    has_figures = any(b.figures for b in reference.bars)
    shared = min(len(p.bars), len(reference.bars))
    return dict(
        diagnostics=_diagnostics(p, reference, pairs),
        calibration=_calibration(pairs, shared) if p.meter == reference.meter else None,
        exact=_metric(matched, estimated, expected),
        by_staff=by_staff,
        macro_f1=sum(rates) / len(rates) if rates else None,
        onset=_metric(onset, estimated, expected),
        acoustic_onset=_metric(acoustic_onset, estimated, expected),
        acoustic=_metric(acoustic, estimated, expected),
        figures={
            name: _overlap(_figures(p, normalize), _figures(reference, normalize), has_figures)
            for name, normalize in (("literal", False), ("normalized", True))
        },
        coverage=dict(
            bars=len(p.bars),
            reference_bars=len(reference.bars),
            shared_bars=shared,
            reference_notes=expected,
        ),
        examples=sorted(examples, key=lambda e: (e["bar"], e["tick"], e["staff"]))[:24],
    )
