"""Bounded-window spectral analysis, Demucs stem separation, Basic Pitch decoding."""

import json
import math
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import signal
from scipy.io import wavfile

from . import alignment, learner, tracking
from .alignment import edges_for
from .figure_context import populate
from .music import DURATIONS, Bar, Note, Project, fifths, spell
from .strings import harmonic_evidence, write_strings

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = (
    Path.home() / "Library/Application Support/Scora/Projects"
    if sys.platform == "darwin"
    else ROOT / ".data"
)
DATA = Path(os.environ.get("SCORA_DATA", DEFAULT_DATA))
MODEL = ROOT / ".data" / "models" / "htdemucs.onnx"
SR = 22050


def save_wav(path, audio):
    wavfile.write(path, SR, (np.clip(audio, -1, 1) * 32767).astype("int16"))


def spectrogram(path, y, tuning):
    # Log-frequency bins in written pitch space, C7 to C2. 50 frames/second.
    frame = 4096
    win = np.hanning(frame).astype("float32")
    freq = tuning * 2 ** ((np.linspace(96, 36, 360) - 69) / 12)
    bins = freq * frame / SR
    ix = bins.astype(int)
    mix = bins - ix
    steps = min(56000, math.ceil(len(y) * 50 / SR))
    centers = np.linspace(0, len(y), steps, endpoint=False).astype(int)
    samples = np.pad(y, frame // 2)
    power = np.zeros((360, steps), dtype="float32")
    for start in range(0, steps, 512):
        x = samples[centers[start : start + 512, None] + np.arange(frame)] * win
        amps = abs(np.fft.rfft(x, axis=-1))
        power[:, start : start + len(x)] = (amps[:, ix] * (1 - mix) + amps[:, ix + 1] * mix).T
    db = 20 * np.log10(power + 1e-6)
    peak = np.percentile(db, 99.94)
    z = np.clip((db - peak + 64) / 65, 0, 1)
    Image.fromarray((z * 255).astype("uint8")).save(path / "spectrum.png", compress_level=2)
    step = math.ceil(len(y) / min(120000, max(1600, len(y) * 80 / SR)))
    wave = np.max(abs(np.pad(y, (0, (-len(y)) % step)).reshape(-1, step)), axis=1)
    (path / "peaks.json").write_text(
        json.dumps(np.round(255 * wave / max(wave.max(), 1e-6)).astype(int).tolist())
    )


@lru_cache(maxsize=2)
def onnx(path):
    import onnxruntime as ort

    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    return ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])


def separate(mix, progress):
    model = onnx(MODEL)
    size = 343980
    fade = size // 4
    ramp = np.linspace(0, 1, fade, dtype="float32")
    vocals = np.zeros(len(mix), np.float32)
    for t in range(0, len(mix), size - fade):
        progress(5 + int(50 * t / len(mix)), "Isolating voice and accompaniment")
        chunk = mix[t : t + size]
        s = np.pad(chunk, ((0, size - len(chunk)), (0, 0))).T
        voice = model.run(["stems"], {"mix": s[None]})[0][0, 3, :, : len(chunk)].mean(axis=0)
        if t:
            voice[:fade] = voice[:fade] * ramp + vocals[t : t + fade] * (1 - ramp)
        vocals[t : t + len(chunk)] = voice
        if t + size >= len(mix):
            break
    return signal.resample_poly(vocals, 1, 2).astype(np.float32)


def predict(y, tuning, progress, start, end):
    source = y
    folder = Path(find_spec("basic_pitch").origin).parent
    m = onnx(folder / "saved_models/icassp_2022/nmp.onnx")
    # Retune the model input to concert A. Restore the original time axis afterwards.
    if tuning != 440:
        y = signal.resample_poly(y, round(tuning * 2), 880)
    y = y / max(np.max(abs(y)), 0.03)
    pad, hop = 15 * 256, 43844 - 30 * 256
    a = np.pad(y, (pad, 43844))
    outputs = []
    for t in range(0, len(y), hop):
        progress(int(start + (end - start) * t / len(y)), "Estimating polyphonic pitches")
        result = m.run(
            ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
            {"serving_default_input_2:0": a[None, t : t + 43844, None]},
        )
        outputs.append(np.stack([r[0, 15:-15] for r in result]))
    probs, onsets = np.concatenate(outputs, axis=1)
    return tracking.Frames(probs, onsets, hop / 142 / SR * 440 / tuning, source, tuning, SR)


def estimate_bpm(y):
    return alignment.tempo_candidates(y, SR)[0]


def bins_at(model, edges):
    probs, onsets, dt = model
    centers = edges[:-1] / dt
    unit = np.diff(edges)[:, None]
    # Aggregate over the core of each slot, avoiding contamination from adjacent attacks.
    idx = np.floor(centers[:, None] + np.linspace(0.15, 0.82, 8) * unit / dt).astype(int)
    return (
        np.pad(probs, ((0, 1), (0, 0)))[np.minimum(idx, len(probs))].mean(axis=1),
        np.pad(onsets, ((0, 1), (0, 0)))[np.minimum(np.maximum(0, idx - 3), len(probs))].max(axis=1),
    )


def separate_parts(inst, voice, evidence=None, ons=None, pan=None, learned=None):
    from .bass import bass_line
    from .parts import violins
    from .vocal import soprano

    top = soprano(inst, voice, evidence)
    bass = bass_line(inst, evidence, ons, top)
    outer = [[s, None, None, b] for s, b in zip(top, bass, strict=True)]
    pairs = violins(inst, voice, evidence, outer, ons, pan, learned=learned)
    for row, pair in zip(outer, pairs, strict=True):
        row[1:3] = pair
    return outer


def strengths(decoded, inst, voice, evidence):
    """Editorial confidence combines neural support, partials and assignment margin.

    These are relative listening priorities, not calibrated probabilities.
    """
    confidence = np.zeros((len(decoded), 4), np.float32)
    for k, row in enumerate(decoded):
        for v, n in enumerate(row):
            if n is None:
                continue
            vocal = v == 0 and voice is not None
            probs = voice[k] if vocal else inst[k]
            lo, hi = [(48 if vocal else 57, 92), (55, 94), (55, 94), (30, 60)][v]
            alternatives = probs[lo - 21 : hi - 20].copy()
            for m in [n] if vocal else row:
                if m and lo <= m <= hi:
                    alternatives[m - lo] = 0
            strength = float(probs[n - 21])
            margin = np.clip((strength - float(alternatives.max())) * 2, 0, 1)
            spectral = (
                min(1.0, float(evidence[k, n - 21]) * 1.7)
                if evidence is not None and not vocal
                else strength
            )
            quality = 0.60 * strength + 0.22 * spectral + 0.18 * margin
            if v in (1, 2):
                other = row[3 - v]
                if other is None and 62 <= n <= 72:
                    quality *= 0.8
                if voice is not None:
                    quality *= 1 - min(0.50, float(voice[k, n - 21]))
            confidence[k, v] = min(1.0, quality)
    return confidence


def quantize(
    mix,
    vox,
    count,
    ticks,
    unit,
    step,
    key,
    *,
    starts=None,
    audio=None,
    tuning=440,
    pulses=None,
    stereo=None,
    trained=True,
):
    if step not in (1, 2, 4) or ticks % step:
        raise ValueError("Choose a grid that evenly divides the measure.")
    if starts is None:
        starts = np.arange(count + 1) * unit * ticks
    edges = edges_for(starts, pulses or [[]] * count, ticks // step)
    inst, ons = bins_at(mix, edges)
    voice, att = bins_at(vox, edges) if vox else (None, None)
    if vox:
        tracking.sing(vox, voice, att, edges)
    evidence = harmonic_evidence(audio, edges, tuning, SR) if audio is not None else None
    from .vocal import panorama

    pan = panorama(stereo, SR, edges, tuning)
    trained = trained and isinstance(mix, tracking.Frames) and audio is not None
    learned = learner.predict(inst, voice, ons, att, evidence) if trained else None
    decoded = separate_parts(inst, voice, evidence, ons, pan, learned)
    tracking.phrase(decoded, inst, voice, ons, att, step)
    thresholds = tracking.subdivisions(decoded, step, ticks)
    confidence = strengths(decoded, inst, voice, evidence)
    bars = []
    prev = [None] * 4
    for i in range(count):
        parts = [[] for _ in prev]
        for tick in range(0, ticks, step):
            k = (i * ticks + tick) // step
            notes = decoded[k]
            for v, n in enumerate(notes):
                p = "R" if n is None else spell(n, key)
                repeat = (
                    n and prev[v] == n and (att if v == 0 and vox else ons)[k, n - 21] > thresholds[k]
                )
                if v in (1, 2) and n and prev[v] == n and learned is not None:
                    # A second attack on a held note needs independent corroboration.
                    fresh = learned[k, n - 21, 4]
                    strength = (att if v == 0 and vox else ons)[k, n - 21]
                    repeat = (repeat and (fresh > 0.12 or strength > 0.69)) or (
                        strength > 0.47 and fresh > 0.91
                    )
                if tick == 0 and i and n and prev[v] == n and not repeat:
                    bars[-1].parts[v][-1].tie = True
                if not parts[v] or repeat or parts[v][-1][0] != p:
                    parts[v].append([p, []])
                parts[v][-1][1].append(confidence[k, v])
            prev = notes
        written = [[] for _ in prev]
        for j, part in enumerate(parts):
            for p, slots in part:
                while slots:
                    d = max(v for v in DURATIONS if v <= len(slots) * step)
                    quality = round(float(np.mean(slots[: d // step])), 3) if p != "R" else None
                    written[j].append(
                        Note(p=p, d=d, confidence=quality, tie=(p != "R" and len(slots) * step > d))
                    )
                    slots = slots[d // step :]
        bar = Bar(parts=written, pulse=pulses[i] if pulses else [])
        bars.append(bar)
    populate(bars, key)
    return bars


def reassign(path: Path, project: Project, step: int = 2, progress=lambda *_: None) -> list[Bar]:
    """Re-decode existing local audio on the edited grid. Does not write project files."""

    def read(name):
        sr, y = wavfile.read(path / name)
        if sr != SR or y.ndim != 1 or y.dtype != np.int16:
            raise ValueError("Incompatible local recording. Reimport the source audio.")
        return y.astype(np.float32) / 32768

    voice = predict(read("voice.wav"), project.tuning, progress, 0, 43) if project.stems else None
    y = read("ensemble.wav" if project.stems else "audio.wav")
    inst = predict(y, project.tuning, progress, 43 if voice else 0, 88)
    progress(90, "Reassigning on the edited timing grid")
    return quantize(
        inst,
        voice,
        len(project.bars),
        project.ticks,
        15 / project.bpm,
        step,
        project.key,
        starts=project.starts,
        stereo=wavfile.read(path / "stereo.wav", mmap=True)[1]
        if (path / "stereo.wav").is_file()
        else None,
        pulses=[b.pulse for b in project.bars],
        audio=y,
        tuning=project.tuning,
    )


def transcribe(
    path,
    title,
    bpm,
    meter,
    key,
    tuning,
    split,
    step,
    video,
    offset,
    progress,
    align_beats=True,
    first=None,
    later=None,
):
    import imageio_ffmpeg

    fifths(key)
    exe = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    progress(1, "Decoding recording")
    raw = path / "decoded.f32"
    subprocess.run(
        [
            exe,
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path / "upload"),
            "-vn",
            "-t",
            "7201",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-f",
            "f32le",
            str(raw),
        ],
        check=True,
        stderr=subprocess.PIPE,
    )
    mix = np.memmap(raw, dtype="float32", mode="r").reshape(-1, 2)
    duration = len(mix) / 44100
    if not 0.25 <= duration <= 7200:
        raise ValueError("Choose a recording between 0.25 seconds and two hours.")
    y = signal.resample_poly(mix.mean(axis=1), 1, 2).astype("float32")
    if not np.isfinite(y).all() or np.max(abs(y)) < 0.00001:
        raise ValueError("No audible signal found.")
    save_wav(path / "audio.wav", y)
    bpm = bpm or estimate_bpm(y)
    unit = 15 / bpm
    ticks = int(meter[0]) * 16 // int(meter[-1])
    count = math.ceil(duration / unit / ticks - 1e-6)
    if count > 4000:
        raise ValueError("Score exceeds 4,000 bars. Split the recording into sections.")
    if split:
        v = separate(mix, progress)
        save_wav(path / "voice.wav", v)
        save_wav(path / "ensemble.wav", y - v)
        vocal = predict(v, tuning, progress, 55, 72)
        ensemble = y - v
        instrument = predict(ensemble, tuning, progress, 72, 93)
    else:
        vocal = None
        ensemble = y
        instrument = predict(y, tuning, progress, 5, 93)
    stereo = signal.resample_poly(mix, 1, 2, axis=0).astype("float32")
    save_wav(path / "stereo.wav", stereo)
    del mix
    raw.unlink()
    progress(94, "Quantizing parts and deriving figures")
    starts = [i * unit * ticks for i in range(count + 1)]
    pulses = None
    if align_beats:
        progress(94, "Aligning beat attacks")
        starts, pulses = alignment.fit_recording(y, SR, bpm, meter, first, later)
        count = len(starts) - 1
    bars = quantize(
        instrument,
        vocal,
        count,
        ticks,
        unit,
        step,
        key,
        starts=starts,
        pulses=pulses,
        audio=ensemble,
        stereo=stereo,
        tuning=tuning,
    )
    tracking.archive(path, instrument, vocal)
    if split:
        write_strings(path, ensemble, bars, starts, tuning, SR, progress)
    progress(97, "Rendering spectrum")
    spectrogram(path, y, tuning)
    return Project(
        id=path.name,
        title=title,
        bpm=bpm,
        meter=meter,
        key=key,
        tuning=tuning,
        video=video,
        offset=offset,
        starts=starts,
        duration=duration,
        bars=bars,
        stems=split,
        strings=split,
        model="Demucs + Basic Pitch" if split else "Basic Pitch",
    )
