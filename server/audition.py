"""Recording-aligned ensemble playback using the MIDI exporter's performance grid."""

from bisect import bisect_right
from collections import defaultdict, deque

from .ensemble import EnsembleScore
from .ensemble_export import PPQ, _performed


def plan(score: EnsembleScore, *, identities=False, sustain=True) -> dict:
    """Schedule sounding pitches in absolute seconds. Preserve pickup and trailing silence."""
    piano = {track.id for track in score.tracks if track.family == "piano"}
    events, pedals, boundaries = [], [], []
    pending = defaultdict(deque)
    clock = 0
    for bar in score.bars:
        boundaries.append(clock)
        length = round(bar.quarters * PPQ)
        for n in sorted(bar.notes, key=lambda n: n.start):
            onset = clock + min(length - 1, _performed(bar, n.start + n.offset))
            end = clock + _performed(bar, n.start + n.duration)
            if n.track in piano and n.technique.strip().lower() == "pedal":
                pedals.append((clock + _performed(bar, n.start), end))
            # Ties join written positions even when the first attack was displaced.
            lane = (n.track, n.voice, n.pitch, n.cents)
            chain = pending.get((*lane, clock + round(n.start * PPQ)))
            if chain:
                event = chain.popleft()
            else:
                event = dict(
                    track=n.track,
                    pitch=n.pitch,
                    cents=n.cents,
                    velocity=n.velocity,
                    technique=n.technique,
                    start=onset,
                )
                if identities:
                    event.update(id=n.id, voice=n.voice)
                events.append(event)
            event["end"] = max(onset + 1, end)
            if n.tie:
                pending[(*lane, clock + round((n.start + n.duration) * PPQ))].append(event)
        clock += length
    boundaries.append(clock)

    def seconds(tick):
        if tick == clock:
            return score.bars[-1].end
        i = bisect_right(boundaries, tick) - 1
        bar = score.bars[i]
        return bar.start + (bar.end - bar.start) * (
            (tick - boundaries[i]) / (boundaries[i + 1] - boundaries[i])
        )

    # The pedal covers both hands. A fresh pedal down precedes a simultaneous key release.
    downs, ups = [], []
    for a, z in sorted(pedals):
        if downs and a <= ups[-1]:
            ups[-1] = max(ups[-1], z)
        else:
            downs.append(a)
            ups.append(z)
    for event in events:
        end = event["end"]
        if sustain and event["track"] in piano:
            i = bisect_right(downs, end) - 1
            if i >= 0:
                end = max(end, ups[i])
        event.update(start=seconds(event["start"]), end=seconds(end))
    events.sort(key=lambda event: event["start"])
    return dict(events=events, duration=score.bars[-1].end)
