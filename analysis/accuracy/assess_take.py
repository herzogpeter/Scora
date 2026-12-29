"""Read-only project comparison. No reference accuracy can be inferred from two drafts."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from server.alignment import edges_for
from server.audio import DATA
from server.music import PARTS, Project, offsets
from server.rules import evaluate


def inspect(folder: Path):
    path = folder / "project.json"
    project = Project.model_validate_json(path.read_text())
    report = evaluate(project)
    frames = edges_for(project.starts, [bar.pulse for bar in project.bars], project.ticks)
    sparsity = None
    if (folder / "voice.wav").exists():
        sr, y = wavfile.read(folder / "voice.wav")
        sparsity = 0
        for i, b in enumerate(project.bars):
            for pos, n in offsets(b.parts[0]):
                if n.p == "R":
                    continue
                t = i * project.ticks + pos
                samples = y[round(frames[t] * sr) : round(frames[t + n.d] * sr)] / 32768
                if samples.size and np.mean(samples**2) < 10 ** (-85 / 10):
                    sparsity += 1
    notes = [[n for b in project.bars for n in b.parts[v] if n.p != "R"] for v in range(4)]
    counted = [n for part in notes for n in part if n.confidence is not None and not n.locked]
    return {
        "score_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "audio_sha256": hashlib.sha256((folder / "audio.wav").read_bytes()).hexdigest(),
        "seconds": project.duration,
        "key": project.key,
        "tuning": project.tuning,
        "meter": project.meter,
        "bpm": project.bpm,
        "bars": len(project.bars),
        "pitched_symbols": dict(zip(PARTS, map(len, notes))),
        "notes": sum(map(len, notes)),
        "tied_continuations": sum(getattr(n, "tie", False) for part in notes for n in part),
        "low_confidence": sum(n.confidence < 0.65 for n in counted),
        "scored_notes": len(counted),
        "below_minus85db_vocal_stem": sparsity,
        "historical_score": report["score"],
        "metrics": report["metrics"],
        "flags": len(report["flags"]),
        "open_by_type": dict(Counter(f["title"] for f in report["flags"])),
        "dismissed": len(report["dismissed"]),
        "accuracy": None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="+", help="Scora project ids, in desired order")
    args = parser.parse_args()
    print(json.dumps([inspect(DATA / k) for k in args.projects], indent=2))
