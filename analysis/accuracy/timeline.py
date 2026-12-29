"""Compare drafts at common 10 ms recording instants without defining a ground truth."""

import json
from pathlib import Path

import numpy as np

from server import audio, listen, main
from server.alignment import edges_for
from server.music import PARTS, grid, midi


def timeline(p, t):
    edges = edges_for(p.starts, [bar.pulse for bar in p.bars], p.ticks)
    idx = np.searchsorted(edges, t, side="right") - 1
    states = np.array([[midi(x) or 0 for x in notes] for bar in p.bars for notes in zip(*grid(bar))])
    out = states[idx.clip(0, len(states) - 1)]
    out[(idx < 0) | (idx >= len(states))] = 0
    return out


def run(path):
    rows = json.loads(path.read_text())["projects"]
    scores = [main.load(row["project"])["project"] for row in rows]
    t = np.arange(0.005, min(p.duration for p in scores), 0.01)
    *others, now = [timeline(p, t) for p in scores]

    def delta(old):
        occupied = (old > 0) | (now > 0)
        same = (old == now) & occupied
        swap = (
            (old[:, 1] == now[:, 2])
            & (old[:, 2] == now[:, 1])
            & (old[:, 1] != old[:, 2])
            & (old[:, 1] > 0)
            & (old[:, 2] > 0)
        )
        differs = (abs(old[:, 3] - now[:, 3]) == 12) & (old[:, 3] > 0) & (now[:, 3] > 0)
        return dict(
            agreement_while_either_sounds=dict(
                zip(PARTS, (same.sum(axis=0) / occupied.sum(axis=0)).tolist())
            ),
            exchanged_violin_seconds=float(swap.sum() / 100),
            bass_octave_disagreement_seconds=float(differs.sum() / 100),
        )

    p = scores[-1]
    findings = listen.check(audio.DATA / p.id, p)["findings"]
    return dict(
        original=delta(others[0]),
        reviewed=delta(others[1]),
        signals=[
            dict(
                reason=reason,
                count=sum(f["reason"] == reason for f in findings),
                first_bars=list(dict.fromkeys(f["bar"] for f in findings if f["reason"] == reason))[:6],
            )
            for reason in sorted({f["reason"] for f in findings})
        ],
    )


if __name__ == "__main__":
    print(json.dumps(run(Path(__file__).parent / "phases" / "retake.json"), indent=2))
