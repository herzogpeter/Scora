"""Measure whether listen-first suggestions concentrate actual written errors."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from server import audio, recognition
from server.phrase_evidence import evidence

from . import concert_probe, genre_bench, genre_cases


def summarize(score, ref, rows):
    truth = Counter(ref)
    errors = {}
    notes = [n for b in score.bars for n in b.notes]
    for n, event in zip(notes, genre_bench.written_events(score), strict=True):
        errors[n.id] = truth[event] <= 0
        truth[event] -= 1
    result = dict(estimated=len(notes), incorrect=sum(errors.values()), audited=len(rows))
    for key in ("any", "pitch", "onset", "release", "staff"):

        def strength(row, name=key):
            fields = ("pitch", "onset", "release", "staff") if name == "any" else (name,)
            return min((row[k] for k in fields if row[k] is not None), default=1.0)

        ranked = sorted([r for r in rows if key == "any" or r[key] is not None], key=strength)
        take = ranked[: (len(ranked) + 4) // 5]
        result[key] = dict(
            available=len(ranked), reviewed=len(take), incorrect=sum(errors[r["id"]] for r in take)
        )
    return result


def run():
    x, ref = concert_probe.fixture()
    y = x.mean(axis=1)
    score = recognition.decode(y, "orchestra", stereo=x, **genre_cases.CLOCK)
    with TemporaryDirectory() as folder:
        audio.save_wav(Path(folder) / "audio.wav", y)
        rows = []
        for i in range(0, len(score.bars), 8):
            rows.extend(evidence(score, Path(folder), i, min(8, len(score.bars) - i)))
    return dict(
        scope="Offline review ranking on the concert stereo fixture. Weakest fifth per cue. Missing notes cannot be ranked. No model review or correction.",
        **summarize(score, ref, rows),
    )
