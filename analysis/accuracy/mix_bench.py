"""Benchmark one Scora 0.3 development phase on the same synthetic inputs.

Run from source with python -m analysis.accuracy.mix_bench --phase 1.
Requires the original study audio, Basic Pitch and the installed Demucs model.
No user recording, score, or external review service is used.
"""

import argparse
import hashlib
import json
import os

from server import recognition

from . import benchmark, genre_bench, genre_cases

OUT = genre_bench.BASE / "mixes"
MODELS = {".npz", ".npy", ".onnx", ".safetensors", ".pt", ".tflite", ".bin", ".json"}


def augment_provenance(code):
    """Include additional model artifacts packaged with the engine, excluding user data."""
    root = genre_bench.ROOT
    files = code["files"]
    for swift in (root / "analysis/accuracy").glob("*.swift"):
        files[swift.relative_to(root).as_posix()] = genre_bench.digest(swift)
    for path in sorted((root / "server").rglob("*")):
        if path.suffix in MODELS and path.is_file() and not path.is_symlink():
            name = path.relative_to(root).as_posix()
            if name not in files:
                files[name] = genre_bench.digest(path)
    code["source_sha256"] = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def compare(ref, est):
    """An exact substitution counts as one missing and one extra written symbol."""
    metrics = genre_bench.compare_events(ref, est)
    exact = metrics["exact"]
    metrics["missing"] = exact["reference"] - exact["matched"]
    metrics["extra"] = exact["estimated"] - exact["matched"]
    # Remove just staff from the match key, preserving durations and multiplicity.
    metrics["ideal_staff"] = benchmark.compare(
        [e[:3] + e[4:] for e in ref], [e[:3] + e[4:] for e in est]
    )
    return metrics


def auto_measure(profile, probe, checksum):
    y, ref = genre_cases.fixture(probe)
    if genre_cases._checksum(y) != checksum:
        raise ValueError(f"Different input for {profile} in the automatic tempo experiment.")
    options = dict(genre_cases.CLOCK, bpm=0, align=True)
    result = dict(
        input_sha256=checksum,
        clock=options,
        expected_bars=len(probe.cases),
        estimated_bars=0,
        estimated_bpm=None,
    )
    try:
        score = recognition.decode(y, profile, **options)
        if tuple(t.id for t in score.tracks) != probe.staves:
            raise ValueError("Unexpected staff order")
        est = genre_bench.written_events(score)
    except (ValueError, RuntimeError, OSError) as exc:
        # Record a failed transcription as all misses. Avoid exposing local paths or inputs.
        result["error"] = type(exc).__name__
        est = []
    else:
        result.update(estimated_bars=len(score.bars), estimated_bpm=score.bars[0].bpm)
    return dict(**result, **compare(ref, est))


def section_trials(bank):
    from functools import partial

    from .concert_probe import fixture, measure

    stereo, ref = fixture()
    results = {}
    for mode in ("sections", "fused"):
        decode = partial(recognition.decode, section_mode=mode)
        row = results[mode] = dict(
            concert=measure(stereo.mean(axis=1), stereo, ref, decode),
            orchestra=genre_cases.measure("orchestra", genre_cases.PROBES["orchestra"], decode),
        )
        if bank:
            from .bank_probe import CLOCK, build

            other, truth = build()
            score = decode(other.mean(axis=1), "orchestra", stereo=other, **CLOCK)
            row["bank"] = compare(truth, genre_bench.written_events(score))
    return results


def transpose(probe, shift):
    cases = {
        name: [e if e.staff == "kit" else e._replace(pitch=e.pitch + shift) for e in seq]
        for name, seq in probe.cases.items()
    }
    return probe._replace(cases=cases)


def transposition_trials():
    """Stress shifts retain the labels, even if a voice moves outside its customary range."""
    results = {}
    for name, probe in genre_cases.PROBES.items():
        arm = results[name] = {}
        for shift in (-3, 2, 5):
            take = genre_cases.measure(name, transpose(probe, shift), recognition.decode)
            arm[str(shift)] = {k: take[k] for k in ("input_sha256", "exact", "onset_without_part")}
    return results


def evaluate(phase):
    if phase not in range(1, 9):
        raise ValueError("Choose a phase between 1 and 8.")
    from .concert_probe import run

    report = genre_bench.evaluate(8)
    report["phase"] = phase
    report["series"] = "0.3"
    report["scope"] = (
        "Synthetic diagnostics. The legacy genres use known timing. Auto estimates tempo and "
        "fits beats on the same mono signals with meter, tuning and profile supplied. "
        "Ideal staff is an upper bound with fixed pitch, onset and duration. "
        "The isolated orchestra comparator alone receives labeled individual recordings."
    )
    augment_provenance(report["provenance"])
    frozen = json.loads((genre_bench.BASE / "genres/08.json").read_text())["genres"]
    if report["genres"].keys() != frozen.keys():
        raise ValueError("Incomplete legacy genre test set.")
    for name, prior in frozen.items():
        current = report["genres"][name]
        if (
            prior["input_sha256"] != current["input_sha256"]
            or prior.get("stems_sha256") != current.get("stems_sha256")
            or prior["exact"]["reference"] != current["exact"]["reference"]
        ):
            raise ValueError(f"The legacy input or reference count changed for {name}.")
    report["auto"] = {
        name: auto_measure(name, probe, frozen[name]["input_sha256"])
        for name, probe in genre_cases.PROBES.items()
    }
    report["concert"] = run()
    if os.environ.get("SCORA_NATIVE_BANK") == "1":
        from .bank_probe import run as native_bank

        report["bank"] = native_bank()
    if phase >= 5:
        report["section_trials"] = section_trials("bank" in report)
    if phase >= 6:
        report["transposed"] = transposition_trials()
    if phase >= 7:
        from .review_probe import run as review_trial

        report["review_trial"] = review_trial()
    if phase >= 8:
        from .guide_probe import run as guide_trial

        report["guide_trial"] = guide_trial()
    return report


def record(phase):
    report = evaluate(phase)
    known = report["genres"]
    auto = report["auto"]
    failures = [f"{k} ({v['error']})" for k, v in auto.items() if "error" in v]
    study = [r for r in report["baroque"]["runs"] if r["timing"] == "detected" and r["grid"] == 8]
    rows = {"Study separated" if r["demucs"] else "Study mix": r for r in study}
    rows.update(
        {
            "Orchestra, fixed": known["orchestra"],
            "Orchestra, fitted": auto["orchestra"],
            "Concert mono": report["concert"]["mono"],
            "Concert stereo": report["concert"]["stereo"],
            "Labeled tracks": known["orchestra_isolated"],
        }
    )
    if "bank" in report:
        rows["Native bank"] = report["bank"]
    body = json.dumps(report, indent=2, allow_nan=False) + "\n"
    OUT.mkdir(exist_ok=True)
    path = OUT / f"{phase:02}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(body)
    temp.replace(path)
    print(f"Phase {phase} · {path.name} · exact written-note F1")
    for label, row in rows.items():
        print(f"{label:20} {row['exact']['f1']:.2%}")
    print(f"Automatic tempo · {len(auto)} profiles · {len(failures)} errors", ", ".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", type=int, required=True, choices=range(1, 9))
    record(parser.parse_args().phase)
