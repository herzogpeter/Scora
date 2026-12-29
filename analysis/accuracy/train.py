"""Train a small multi-label acoustic model on generated exercises and optional verified data."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.special import expit

from server import audio, learner, tracking

from .exercises import render


def examples(sample, split=True):
    mixture, voice, targets, attacks, edges, tuning = sample
    vocal = voice if split else None
    ensemble = mixture if vocal is None else mixture - vocal

    def encode(x):
        return audio.predict(x, tuning, lambda *_: None, 0, 1)

    inst, ons = audio.bins_at(encode(ensemble), edges)
    a = b = None
    if vocal is not None:
        model = encode(vocal)
        a, b = audio.bins_at(model, edges)
        tracking.sing(model, a, b, edges)
    ev = audio.harmonic_evidence(ensemble, edges, tuning, audio.SR)
    t, k, x = learner.features(inst, a, ons, b, ev)
    y = np.column_stack(
        [targets[t] == k[:, None] + 21, (attacks[t] == k[:, None] + 21).any(axis=1)]
    ).astype("float32")
    return x, y


def fit(x, y, epochs=35):
    """Five logistic outputs let different instruments share a pitch."""
    rng = np.random.default_rng(7127)
    mu = x.mean(axis=0)
    scale = np.maximum(0.05, x.std(axis=0))
    x = (x - mu) / scale
    w = rng.normal(0, 0.15, (x.shape[1], 32)).astype("float32")
    b = np.zeros(32, np.float32)
    u = rng.normal(0, 0.15, (32, 5)).astype("float32")
    c = np.zeros(5, np.float32)
    params = [w, b, u, c]
    m = [np.zeros_like(a) for a in params]
    v = [np.zeros_like(a) for a in params]
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(x))
        for j in range(0, len(x), 512):
            idx = order[j : j + 512]
            z = x[idx]
            h = np.tanh(z @ w + b)
            grad = (expit(h @ u + c) - y[idx]) / len(idx)
            back = (grad @ u.T) * (1 - h * h)
            step += 1
            for a, g, p, q in zip(
                params, [z.T @ back, back.sum(axis=0), h.T @ grad, grad.sum(axis=0)], m, v
            ):
                p[:] = 0.9 * p + 0.1 * g
                q[:] = 0.999 * q + 0.001 * g * g
                a -= 0.003 * (
                    p / (1 - 0.9**step) / (np.sqrt(q / (1 - 0.999**step)) + 1e-7) + 0.0001 * a
                )
    return [mu, scale, *params]


def write(path, weights):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as file:
        np.savez_compressed(
            file,
            schema=learner.SCHEMA,
            **dict(zip(("mu", "scale", "w", "b", "u", "c"), weights, strict=True)),
        )
    tmp.replace(path)


def collect(seeds):
    for i in seeds:
        mix, vocal, target, attack, edges, hz = render(i)
        # Vary cross-talk and stem dropout separately from timbre and tuning.
        rng = np.random.default_rng(90124 + i)
        bleed = rng.uniform(0.005, 0.24)
        stem = vocal + (mix - vocal) * bleed
        if i % 3 == 1:
            start = rng.integers(0, len(stem) // 2)
            stem[start : start + len(stem) // 4] *= 0.015
        yield examples((mix, stem, target, attack, edges, hz), split=(i // 4) % 2 == 0)


def run(count, manifest, output):
    if not 8 <= count <= 5000:
        raise ValueError("Choose between 8 and 5000 generated exercises.")
    samples = list(collect(range(count)))
    metadata = dict(
        exercises=count,
        first_seed=0,
        last_seed=count - 1,
        validation_seeds=[10001, 10016],
        verified_recordings=0,
        scope="Generated training signals. Validation scores are per candidate, not written note accuracy.",
    )
    if manifest:
        from .training_inputs import recordings, train_fingerprint

        metadata["train_sha256"] = train_fingerprint(manifest)
        for row in recordings(manifest):
            metadata["verified_recordings"] += 1
            samples.append(examples(row))
    x, y = map(np.vstack, zip(*samples))
    weights = fit(x, y)
    vx, vy = map(np.vstack, zip(*collect(range(10001, 10017))))
    prob = learner.infer(vx, weights)
    pred = prob >= 0.5
    write(output, weights)
    metrics = dict(
        metadata,
        sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
        training_candidates=len(x),
        validation_candidates=len(vx),
        brier=np.mean((prob - vy) ** 2, axis=0).tolist(),
        labels=["Soprano", "Violin I", "Violin II", "Basso continuo", "Attack"],
        candidate_f1=(
            2 * (pred * vy).sum(axis=0) / (pred.sum(axis=0) + vy.sum(axis=0)).clip(min=1)
        ).tolist(),
    )
    print(json.dumps(metrics, indent=2))
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=128)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path, default=learner.WEIGHTS)
    args = parser.parse_args()
    run(args.count, args.manifest, args.output)
