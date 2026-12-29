"""Freeze independent ensemble references, then evaluate local single-mix outputs."""

import argparse
import hashlib
import json
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field
from scipy.stats import beta

from server import recognition
from server.audition import plan
from server.ensemble import EnsembleScore, Identifier, Record

from .benchmark import compare
from .corpus import TARGET, Split, digest, gate, summarize

Mode = Literal["automatic", "roster", "edition", "assisted", "edited"]


class Performance(Record):
    work: Identifier
    session: Identifier
    recording: Identifier
    profile: Identifier
    split: Split
    audio: Path
    reference: Path
    verified: Literal[True]
    estimates: dict[Mode, Path] = Field(default_factory=dict)


class Manifest(Record):
    protocol: str = Field(min_length=1)
    modes: list[Mode] = Field(min_length=1)
    performances: list[Performance] = Field(min_length=1)


def symbols(score):
    # Canonical staff IDs allow a scorer to count a missing or extra staff even
    # if a roster is reordered. Never find a convenient permutation by pitch.
    return [
        (i, round(n.start, 6), round(n.pitch + n.cents / 100, 6), n.track, round(n.duration, 6))
        for i, b in enumerate(score.bars)
        for n in b.notes
    ]


def load(path, split=None):
    raw = path.read_bytes()
    manifest = Manifest.model_validate_json(raw)
    if len(set(manifest.modes)) != len(manifest.modes):
        raise ValueError("Duplicate mode")
    unique, assignments, references = set(), {}, {}
    fingerprint = hashlib.sha256(raw)
    for row in manifest.performances:
        if not set(row.estimates) <= set(manifest.modes):
            raise ValueError("An estimate uses an undeclared mode")
        audio = path.parent / row.audio
        if not audio.stat().st_size:
            raise ValueError("Missing audio content")
        audio_hash = digest(audio)
        for key in (("recording", row.recording.casefold()), ("audio", audio_hash)):
            if key in unique:
                raise ValueError(f"Reused {key[0]} at {row.recording}")
            unique.add(key)
        data = (path.parent / row.reference).read_bytes()
        truth = EnsembleScore.model_validate_json(data)
        events = symbols(truth)
        if not events:
            raise ValueError(f"Empty reference at {row.recording}")
        # Ignore random note IDs and titles in the split-leak check.
        content = hashlib.sha256(json.dumps(sorted(events)).encode()).hexdigest()
        for key in (
            ("work", row.work.casefold()),
            ("session", row.session.casefold()),
            ("reference", content),
        ):
            if assignments.setdefault(key, row.split) != row.split:
                raise ValueError(f"{key[0]} spans multiple splits at {row.recording}")
        if row.split == split:
            references[row.recording] = truth
        fingerprint.update((audio_hash + hashlib.sha256(data).hexdigest()).encode())
    return manifest, fingerprint.hexdigest(), references


def freeze(path):
    _, fingerprint, _ = load(path)
    with path.with_suffix(".lock").open("x", encoding="utf-8") as stream:
        stream.write(fingerprint + "\n")
    return fingerprint


def acoustic_onsets(reference, estimate):
    """Match pitch and scheduled attack within 50 ms, independent of staff and bar number."""

    def times(score):
        grouped = defaultdict(list)
        for e in plan(score)["events"]:
            grouped[round(e["pitch"] + e["cents"] / 100, 6)].append(e["start"])
        return grouped

    ref, est = times(reference), times(estimate)
    r = sum(map(len, ref.values()))
    p = sum(map(len, est.values()))
    matched = 0
    for pitch, events in ref.items():
        candidates = est[pitch]
        j = 0
        for t in events:
            while j < len(candidates) and candidates[j] < t - 0.050001:
                j += 1
            if j < len(candidates) and candidates[j] <= t + 0.050001:
                matched += 1
                j += 1
    return dict(matched=matched, estimated=p, reference=r, f1=2 * matched / (r + p) if r + p else None)


def diagnostics(reference, estimate):
    ref, est = symbols(reference), symbols(estimate)
    expected, actual = Counter(ref), Counter(est)
    staff = {
        track: compare((e for e in ref if e[3] == track), (e for e in est if e[3] == track))
        for track in sorted({t.id for s in [reference, estimate] for t in s.tracks})
    }

    def projection(indices):
        def keys(items):
            return (tuple(item[i] for i in indices) for item in items)

        return compare(keys(ref), keys(est))

    exact = compare(ref, est)
    onset = projection((0, 1, 2))
    same_length = projection((0, 1, 2, 4))
    same_part = projection((0, 1, 2, 3))

    def meter(score):
        return [b.meter for b in score.bars]

    return dict(
        exact=exact,
        by_staff=staff,
        meter_matches=meter(reference) == meter(estimate),
        bars=dict(reference=len(reference.bars), estimated=len(estimate.bars)),
        scheduled_onsets_50ms=acoustic_onsets(reference, estimate),
        onset_without_part=onset,
        onset_with_part=same_part,
        exact_without_part=same_length,
        # These are separate counterfactuals. Never sum them as disjoint errors.
        errors=dict(
            extra_symbols=(actual - expected).total(),
            omitted_symbols=(expected - actual).total(),
            extra_attacks=len(est) - onset["matched"],
            omitted_attacks=len(ref) - onset["matched"],
            recoverable_by_staff_only=same_length["matched"] - exact["matched"],
            recoverable_by_duration_only=same_part["matched"] - exact["matched"],
        ),
        passed=meter(reference) == meter(estimate)
        and gate(exact)
        and all(gate(s) for s in staff.values() if s["estimated"] or s["reference"]),
    )


def from_mix(source, profile):
    """Feed only the recording and declared profile to the normal local decoder."""
    from server.recordings import pcm

    with TemporaryDirectory(prefix="scora-check-") as tmp:
        folder = Path(tmp)
        shutil.copyfile(source, folder / "upload")
        y, stereo = pcm(folder)
        return recognition.decode(y, profile, bpm=0, align=True, stereo=stereo)


def score_one(root, row, mode, truth, transcribe):
    result = dict(work=row.work, recording=row.recording, profile=row.profile, passed=False)
    try:
        if transcribe and mode == "automatic":
            estimate = from_mix(root / row.audio, row.profile)
        else:
            if mode not in row.estimates:
                return dict(result, error="No output supplied")
            path = root / row.estimates[mode]
            if path.samefile(root / row.reference):
                return dict(result, error="Estimate aliases reference")
            data = path.read_bytes()
            result["estimate_sha256"] = hashlib.sha256(data).hexdigest()
            estimate = EnsembleScore.model_validate_json(data)
            if estimate == truth:
                return dict(result, error="Estimate duplicates reference")
        result.update(diagnostics(truth, estimate))
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result["error"] = f"Invalid output or failed import ({type(exc).__name__})"
    return result


def evaluate(path, split="test", transcribe=False):
    manifest, fingerprint, refs = load(path, split)
    if path.with_suffix(".lock").read_text().strip() != fingerprint:
        raise ValueError("Manifest or frozen inputs changed")
    if transcribe and "automatic" not in manifest.modes:
        raise ValueError("Live transcription requires automatic mode")
    rows = [row for row in manifest.performances if row.split == split]
    if not rows:
        raise ValueError(f"No {split} performances")
    profiles = sorted({row.profile for row in rows})
    modes = {}
    for mode in manifest.modes:
        results = [score_one(path.parent, row, mode, refs[row.recording], transcribe) for row in rows]
        groups = {}
        for profile in profiles:
            subset = [r for r in results if r["profile"] == profile]
            report = summarize(subset, "passed")
            k, n = report["works_passed"], report["works"]
            lower = float(beta.ppf(0.05 / len(profiles), k, n - k + 1)) if k else 0.0
            report.update(
                work_lower_95_simultaneous=lower,
                mean_exact_f1=sum(r.get("exact", {}).get("f1") or 0 for r in subset) / len(subset),
                failures=sum("error" in r for r in subset),
            )
            groups[profile] = report
        modes[mode] = dict(
            source="profile and mix" if mode == "automatic" and transcribe else "saved outputs",
            by_profile=groups,
            performances=results,
            evaluated_profiles_pass=all(
                r["meets_target"] and r["work_lower_95_simultaneous"] >= TARGET for r in groups.values()
            ),
        )
    return dict(protocol=manifest.protocol, split=split, fingerprint=fingerprint, modes=modes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "evaluate"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    parser.add_argument(
        "--transcribe", action="store_true", help="Decode automatic estimates from each mix in memory."
    )
    args = parser.parse_args()
    try:
        if args.action == "freeze":
            print(freeze(args.manifest))
        else:
            print(
                json.dumps(
                    evaluate(args.manifest, args.split, args.transcribe), indent=2, allow_nan=False
                )
            )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
