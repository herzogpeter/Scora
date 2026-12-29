"""Fit compact instrument probabilities on synthetic training sounds and optional train-only recordings."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.special import softmax

from server.instruments import CLASSES, infer


def synthetic(per_class, rng):
    from server.timbre import features

    from .instrument_training import example

    for i, name in enumerate(CLASSES):
        for _ in range(per_class):
            y, h = example(rng, name)
            yield features(y, h), i


def verified(manifest):
    from server.audition import plan
    from server.performance import Hit
    from server.recordings import pcm
    from server.timbre import features

    from .ensemble_corpus import load

    rows, _, scores = load(manifest, "train")
    for item in rows.performances:
        if item.split != "train" or item.profile != "orchestra":
            continue
        score = scores[item.recording]
        with TemporaryDirectory() as tmp:
            shutil.copyfile(manifest.parent / item.audio, Path(tmp) / "upload")
            y, _ = pcm(Path(tmp))
        for event in plan(score)["events"]:
            h = Hit(**event, confidence=1.0)
            label = "vn1" if h.track == "vn2" else h.track
            if label in CLASSES:
                yield features(y, h, score.tuning), CLASSES.index(label)


def fit(x, labels, rng, epochs=52):
    x = np.asarray(x, np.float32)
    mu, scale = x.mean(axis=0), np.maximum(0.0001, x.std(axis=0))
    x = np.clip((x - mu) / scale, -6, 6)
    n, m = x.shape
    k = len(CLASSES)
    target = np.eye(k, dtype=np.float32)[labels] * 0.98 + 0.02 / k
    arrays = [
        rng.normal(0, 1 / np.sqrt(m), (m, 80)),
        np.zeros(80),
        rng.normal(0, 0.11, (80, k)),
        np.zeros(k),
    ]
    arrays = [a.astype(np.float32) for a in arrays]
    w, b, v, c = arrays
    first = [a * 0 for a in arrays]
    second = [a * 0 for a in arrays]
    step = 0
    for epoch in range(epochs):
        order = rng.permutation(n)
        for index in range(0, n, 128):
            step += 1
            ids = order[index : index + 128]
            u = x[ids]
            hidden = np.tanh(u @ w + b)
            error = (softmax(hidden @ v + c, axis=1) - target[ids]) / len(ids)
            delta = (error @ v.T) * (1 - hidden * hidden)
            grads = [u.T @ delta + 1e-4 * w, delta.sum(0), hidden.T @ error + 1e-4 * v, error.sum(0)]
            for j, (a, g) in enumerate(zip(arrays, grads)):
                first[j] = 0.9 * first[j] + 0.1 * g
                second[j] = 0.999 * second[j] + 0.001 * g * g
                a -= (
                    0.004
                    * (1 - 0.75 * epoch / epochs)
                    * first[j]
                    / (1 - 0.9**step)
                    / (np.sqrt(second[j] / (1 - 0.999**step)) + 1e-8)
                )
    return mu, scale, *arrays


def train(output, n, seed, manifest):
    rng = np.random.default_rng(seed)
    data = list(synthetic(n, rng))
    if manifest:
        extra = list(verified(manifest))
        if not extra:
            raise ValueError("No authorized train split orchestral events.")
        data.extend(extra)
    x, labels = zip(*data)
    params = fit(np.asarray(x), np.asarray(labels), rng)
    check, truth = zip(*synthetic(max(10, n // 8), np.random.default_rng(seed + 1)))
    accuracy = float(np.mean(np.argmax(infer(np.asarray(check), params), axis=1) == np.asarray(truth)))
    np.savez_compressed(
        output, schema=1, classes=CLASSES, **dict(zip(("mean", "scale", "w", "b", "v", "c"), params))
    )
    print(
        json.dumps(
            dict(
                examples=len(x),
                validation=len(check),
                synthetic_class_accuracy=accuracy,
                seed=seed,
                per_class=n,
            )
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-class", type=int, default=512)
    parser.add_argument("--seed", type=int, default=8031)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    train(args.output, args.per_class, args.seed, args.manifest)
