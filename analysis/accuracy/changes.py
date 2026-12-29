"""Measure the effects of editing relative to independent performance annotations."""

from collections import Counter

from analysis.accuracy import corpus
from server.accuracy import _events
from server.music import Project


def events(score):
    return Counter((staff, *note.key) for staff in range(4) for note in _events(score, staff))


def effect(before, after, truth):
    """Count correct additions/deletions independently, including missing attacks."""
    a, b, r = map(events, (before, after, truth))
    good = a & r
    fixed = (b & r) - good
    damaged = good - b
    introduced = (b - r) - (a - r)
    removed = (a - r) - (b - r)
    return dict(
        recovered=fixed.total(),
        wrong_removed=removed.total(),
        correct_lost=damaged.total(),
        new_errors=introduced.total(),
        missing_after=(r - b).total(),
        extra_after=(b - r).total(),
        preserved=good.total() - damaged.total(),
        false_change_rate=damaged.total() / good.total() if good else None,
    )


def assess(path, split="test"):
    """Prior stage may be an audio-only draft or a simply aligned source edition."""
    rows = corpus.evaluate(path, split)
    manifest, _, references = corpus.load(path, split)
    for row in manifest.performances:
        if row.split != split:
            continue
        scores = {}
        for mode, source in row.estimates.items():
            if "error" not in corpus.score_one(path.parent, row, mode, references[row.recording]):
                scores[mode] = Project.model_validate_json((path.parent / source).read_bytes())
        for old, new in [("automatic", "assisted"), ("automatic", "edited"), ("assisted", "edited")]:
            if old in scores and new in scores:
                rows.setdefault("changes", []).append(
                    dict(
                        recording=row.recording,
                        before=old,
                        after=new,
                        **effect(scores[old], scores[new], references[row.recording]),
                    )
                )
    return rows


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--split", choices=["train", "dev", "test"], default="test")
    args = parser.parse_args()
    print(json.dumps(assess(args.manifest, args.split), indent=2))
