"""Frame-level pitch evidence and phrase decoding before written durations are chosen."""

import numpy as np
from scipy import fft, ndimage, signal


class Frames(tuple):
    """Also behaves like the original (notes, onsets, frame period) tuple."""

    def __new__(cls, notes, attacks, dt, signal, tuning, sr):
        obj = super().__new__(cls, (notes, attacks, dt))
        obj.signal, obj.tuning, obj.sr = signal, tuning, sr
        obj.contour = None
        return obj

    def track(self):
        if self.contour is None:
            self.contour = contour(self.signal, self.sr, self.tuning)
        return self.contour

    def events(self):
        notes, attacks, dt = self
        # Hysteresis admits low amplitude tails without starting events from them.
        pitched = ndimage.binary_closing(notes > 0.145, structure=np.ones((3, 1)), border_value=0)
        fresh = (attacks > 0.5) & (attacks == ndimage.maximum_filter1d(attacks, 9, axis=0))
        starts = pitched & (~np.roll(pitched, 1, axis=0) | fresh)
        stops = pitched & (~np.roll(pitched, -1, axis=0) | np.roll(fresh, -1, axis=0))
        for k in range(88):
            for a, b in zip(np.flatnonzero(starts[:, k]), np.flatnonzero(stops[:, k])):
                if b - a < 2 or notes[a : b + 1, k].max() < 0.21:
                    continue
                mean = notes[a : b + 1].mean(axis=0)
                yield (
                    a * dt,
                    (b + 1) * dt,
                    k + 21,
                    mean[k],
                    attacks[max(a - 4, 0) : a + 2, k].max(),
                    *list(np.argsort(mean)[-3:] + 21),
                )


def archive(path, inst, voice):
    """Store time, MIDI, support, attack and the three strongest staff candidates."""
    data = {"ensemble": np.asarray(list(inst.events()), dtype=np.float32).reshape(-1, 8)}
    if voice is not None:
        data.update(
            singing=np.asarray(list(voice.events()), dtype=np.float32).reshape(-1, 8),
            contour=np.asarray(voice.track(), dtype=np.float32),
        )
    np.savez_compressed(path / "evidence.npz", **data)


def contour(y, sr, tuning):
    """YIN cumulative mean difference with sub-sample lag refinement, every 10 ms."""
    x = signal.sosfilt(signal.butter(3, [105, 3800], fs=sr, btype="bandpass", output="sos"), y)
    hi, lo = round(sr / 119), round(sr / 1250)
    hop, w = round(0.01 * sr), round(0.044 * sr)
    samples = np.arange(0, len(x), hop)
    views = np.lib.stride_tricks.sliding_window_view(np.pad(x, (w // 2, w + hi)), w + hi)[::hop][
        : len(samples)
    ]
    result = []
    nfft = fft.next_fast_len(2 * w + hi)
    for i in range(0, len(views), 256):
        f = views[i : i + 256]
        ac = fft.irfft(fft.rfft(f, nfft) * fft.rfft(f[:, :w], nfft).conj(), nfft)[:, : hi + 1]
        cs = np.pad((f * f).cumsum(axis=1), ((0, 0), (1, 0)))
        energy = cs[:, w:] - cs[:, : hi + 1]
        diff = np.maximum(0, energy + energy[:, :1] - 2 * ac)[:, 1:]
        d = np.ones_like(ac)
        d[:, 1:] = diff * np.arange(1, hi + 1) / (1e-14 + diff.cumsum(axis=1))
        d[:, :lo] = 1
        peaks = (d < 0.22) & (d < np.roll(d, 1, axis=1)) & (d < np.roll(d, -1, axis=1))
        k = np.where(peaks.any(axis=1), peaks.argmax(axis=1), d.argmin(axis=1)).clip(lo, hi - 1)
        n = np.arange(len(f))
        left, m, r = d[n, k - 1], d[n, k], d[n, k + 1]
        lag = k + np.clip(0.5 * (left - r) / (left + r - 2 * m + 1e-12), -0.5, 0.5)
        result.append([69 + 12 * np.log2(sr / lag / tuning), 1 - m, np.sqrt(energy[:, 0] / w)])
    pitch, q, rms = np.concatenate(result, axis=1)
    return samples / sr, pitch, q, rms


def sing(frames, voice, att, edges):
    if not isinstance(frames, Frames):
        return
    times, pitch, q, rms = frames.track()
    gate = max(0.00006, min(np.percentile(rms, 95) * 0.007, np.percentile(rms, 10) * 0.8))
    active = (rms > gate) & (q > 0.68)
    # Center a vibrato cycle, capping the influence of adjacent syllables.
    med = ndimage.median_filter(pitch, 9)
    smooth = ndimage.uniform_filter1d(np.clip(pitch, med - 1.2, med + 1.2), 19, mode="mirror")
    centered = np.where(abs(smooth - med) < 1.05, smooth, med)
    indices = np.searchsorted(times, edges)
    for i, (a, b) in enumerate(zip(indices, indices[1:])):
        if b <= a or np.max(rms[a:b]) < gate:
            voice[i, :] = 0
            continue
        valid = active[a:b]
        if valid.mean() < 0.55:
            continue
        f = centered[a:b][valid]
        n = round(float(np.median(f)))
        if not 48 <= n <= 91 or np.median(abs(f - n)) > 0.5:
            continue
        k = n - 21
        certainty = q[a:b][valid].mean() * valid.mean()
        if (voice[i, k] > 0.08 or certainty > 0.85) and voice[i].max() < max(0.35, voice[i, k] + 0.08):
            voice[i, k] = max(voice[i, k], 0.69 * certainty)
        if (
            i
            and a > 3
            and rms[max(0, a - 4) : min(len(rms), a + 5)].min() < rms[a:b].max() * 0.12
            and 0.4 * gate < rms[max(0, a - 9) : a - 3].max()
            and att[i, k] > 0.32
        ):
            att[i, k] = max(att[i, k], 0.71)


def phrase(decoded, inst, voice, ons, att, step):
    """Prefer stable durations over brief weak flicker. Strong attacks always survive."""
    if step > 1:
        return
    for v in range(4):
        prob, attack = (voice, att) if v == 0 and voice is not None else (inst, ons)
        seq = [r[v] for r in decoded]
        for k in range(1, len(seq) - 1):
            left, n, right = seq[k - 1 : k + 2]
            if n in (left, right) or not left or left != right:
                continue
            if n and (attack[k, n - 21] > 0.4 or prob[k, n - 21] > 0.35):
                continue
            if prob[k, left - 21] > 0.105 and attack[k + 1, left - 21] < 0.5:
                decoded[k][v] = left


def subdivisions(decoded, step, ticks):
    """Infer which subdivisions have recurring pitch changes across nearby beats."""
    size = ticks // step
    order = np.arange(len(decoded)) * step
    changes = np.array(
        [
            sum(a != b for a, b in zip(row, after))
            for row, after in zip([decoded[0], *decoded[:-1]], decoded)
        ]
    )
    weights = np.ones(len(decoded)) * 0.55
    for div in (2, 4):
        if step >= div:
            continue
        weak = order % div != 0
        local = ndimage.uniform_filter1d((changes * weak).astype(float), max(3, size * 2))
        total = ndimage.uniform_filter1d(changes.astype(float), max(3, size * 2))
        weights[weak] += np.where(local[weak] < 0.33 * total[weak], 0.065, 0.0)
    return weights
