"""Score-assisted synchronization tests. Never mix with audio-only note F1."""

from collections import Counter

import numpy as np

from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.ensemble_export import xml_bytes
from server.profiles import tracks

from . import concert_probe
from .genre_cases import SR, _checksum


def known_score(ref):
    roster = tracks("orchestra")
    bars = [Measure(start=i * 2, end=i * 2 + 2) for i in range(len(concert_probe.CASES))]
    for i, start, pitch, j, d in ref:
        bars[i].notes.append(EnsembleNote(track=roster[j].id, start=start, pitch=pitch, duration=d))
    return EnsembleScore(tracks=roster, bars=bars)


def boundaries(aligned, truth):
    found = np.asarray([b.start for b in aligned.bars] + [aligned.bars[-1].end])
    error = abs(found - truth)
    return dict(
        count=len(error),
        within_100ms=int(sum(error <= 0.1)),
        median_ms=round(float(np.median(error) * 1000), 1),
        max_ms=round(float(error.max() * 1000), 1),
    )


def run():
    from server import ensemble_alignment as sync
    from server import ensemble_import

    x, ref = concert_probe.fixture()
    # The user supplies the entire symbolic reference including its unisons.
    source = known_score(ref)
    guide = ensemble_import.read_score(xml_bytes(source))
    y = x.mean(axis=1)
    truth = np.arange(len(guide.bars) + 1) * 2.0
    aligned = sync.align(guide, y)
    anchored = sync.align(guide, y, {1: 0, len(guide.bars) + 1: len(y) / SR})
    draft = source.model_copy(deep=True)
    draft.bars[0].notes[0].pitch += 1
    draft.bars[1].notes.pop(0)
    draft.bars[2].notes[0].duration *= 0.5
    draft.bars[-1].notes.append(EnsembleNote(track="fl", start=0.125, duration=0.125, pitch=94))
    rows = sync.differences(guide, draft)
    return dict(
        scope="Supplied MusicXML on the synthetic stereo concert, original tempo. Includes initial and final boundaries. Changes compare controlled symbolic variants on a common clock. No transcription accuracy inferred.",
        input_sha256=_checksum(x),
        provided_notes=len(ref),
        parsed_notes=sum(len(b.notes) for b in guide.bars),
        unconstrained=boundaries(aligned, truth),
        endpoints_given=boundaries(anchored, truth),
        control_differences=len(sync.differences(guide, source)),
        planted_changes=["pitch", "missing", "duration", "extra"],
        reported_changes=dict(Counter(r["kind"] for r in rows)),
    )
