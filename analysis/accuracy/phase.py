"""Measure the same eight configurations and record the implementation fingerprint."""

import argparse
import hashlib
import json
from pathlib import Path

from .benchmark import run
from .probes import bass_pair, held_tone

BASE = Path(__file__).parent
NAMES = ["accuracy", "reference", "rhythm", "parts", "training", "review"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(number):
    name = f"{number:02}-{NAMES[number - 1]}"
    directory = BASE / "phases"
    scores = run()
    original = json.loads((directory / "00-baseline.json").read_text())
    if scores["input_sha256"] != original["input_sha256"]:
        raise ValueError("Study audio has changed, compare like-for-like inputs.")
    scores["phase"] = name
    scores["files"] = {
        str(f.relative_to(BASE.parents[1])): digest(f)
        for f in [BASE / "benchmark.py", *sorted((BASE.parents[1] / "server").glob("*.*"))]
        if f.suffix in (".py", ".npz")
    }
    scores["probes"] = [held_tone(0), held_tone(90), dict(bass=bass_pair())]
    path = directory / (name + ".json")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(scores, indent=2) + "\n")
    temp.replace(path)
    print(name, scores["probes"])
    for r in scores["runs"]:
        print(r["timing"], r["demucs"], r["grid"], f"{r['exact']['f1']:.2%}", f"{r['macro_f1']:.2%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", type=int, choices=range(1, 7))
    record(parser.parse_args().phase)
