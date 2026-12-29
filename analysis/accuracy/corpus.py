"""Reproducible, local comparison of frozen independent Scora reference performances."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from scipy.stats import beta

from server.accuracy import compare
from server.music import Project

Mode = Literal["automatic", "assisted", "edited"]
Split = Literal["train", "dev", "test"]
TARGET = 0.90


class Performance(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    work: str = Field(min_length=1)
    recording: str = Field(min_length=1)
    split: Split
    audio: Path
    reference: Path
    verified: Literal[True]
    figures_verified: bool = False
    estimates: dict[Mode, Path] = Field(default_factory=dict)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol: str = Field(min_length=1)
    modes: list[Mode] = Field(min_length=1)
    performances: list[Performance] = Field(min_length=1)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path, split=None):
    raw = path.read_bytes()
    manifest = Manifest.model_validate_json(raw)
    if len(set(manifest.modes)) != len(manifest.modes):
        raise ValueError("Duplicate mode")
    recordings, audio_files, splits = set(), set(), {}
    references = {}
    fingerprint = hashlib.sha256(raw)
    for row in manifest.performances:
        if not set(row.estimates) <= set(manifest.modes):
            raise ValueError("An estimate uses an undeclared mode")
        if row.recording.casefold() in recordings:
            raise ValueError(f"Repeated recording ID {row.recording}")
        recordings.add(row.recording.casefold())
        audio = path.parent / row.audio
        if not audio.stat().st_size:
            raise ValueError(f"Empty recording {row.recording}")
        audio_hash = digest(audio)
        if audio_hash in audio_files:
            raise ValueError(f"Reused audio for {row.recording}")
        audio_files.add(audio_hash)
        data = (path.parent / row.reference).read_bytes()
        truth = Project.model_validate_json(data)
        if not any(n.p != "R" for b in truth.bars for part in b.parts for n in part):
            raise ValueError(f"Reference contains no notes for {row.recording}")
        if row.figures_verified and not any(b.figures for b in truth.bars):
            raise ValueError(f"Missing verified figures for {row.recording}")
        ref_hash = hashlib.sha256(data).hexdigest()
        for key in (("work", row.work.casefold()), ("reference", ref_hash)):
            if splits.setdefault(key, row.split) != row.split:
                raise ValueError(f"{key[0]} spans multiple splits at {row.recording}")
        if row.split == split:
            references[row.recording] = truth
        fingerprint.update((audio_hash + ref_hash).encode())
    return manifest, fingerprint.hexdigest(), references


def freeze(path):
    _, fingerprint, _ = load(path)
    with path.with_suffix(".lock").open("x", encoding="utf-8") as lock:
        lock.write(fingerprint + "\n")
    return fingerprint


def gate(score):
    return (score["precision"] or 0) >= TARGET and (score["recall"] or 0) >= TARGET


def score_one(root, row, mode, truth):
    result = dict(
        work=row.work,
        recording=row.recording,
        passed=False,
        figures_passed=False if row.figures_verified else None,
    )
    if mode not in row.estimates:
        return dict(result, error="No output supplied")
    try:
        path = root / row.estimates[mode]
        if path.samefile(root / row.reference):
            return dict(result, error="Estimate aliases the reference")
        data = path.read_bytes()
        result["estimate_sha256"] = hashlib.sha256(data).hexdigest()
        estimate = Project.model_validate_json(data)
        if estimate == truth:
            return dict(result, error="Output duplicates the complete reference project")
        score = compare(estimate, truth)
    except (OSError, ValueError) as exc:
        return dict(result, error=f"Unreadable or invalid output ({type(exc).__name__})")
    staff = score["by_staff"]
    ok = (
        score["diagnostics"]["meter_matches"]
        and score["diagnostics"]["pickup_matches"]
        and gate(score["exact"])
        and all(m["f1"] is None or m["f1"] >= TARGET for m in staff.values())
    )
    if row.figures_verified:
        result.update(figures=score["figures"], figures_passed=gate(score["figures"]["normalized"]))
    return dict(
        result,
        exact=score["exact"],
        diagnostics=score["diagnostics"],
        by_staff=staff,
        passed=ok,
        macro_f1=score["macro_f1"],
        onset=score["onset"],
        acoustic=score["acoustic"],
    )


def summarize(results, key):
    # Versions of one work do not constitute independent successes.
    per_work = {}
    passed = total = 0
    for row in results:
        if row[key] is None:
            continue
        work = row["work"].casefold()
        per_work[work] = per_work.get(work, True) and row[key]
        passed += int(row[key])
        total += 1
    if not total:
        return None
    n = len(per_work)
    k = sum(per_work.values())
    lower = float(beta.ppf(0.05, k, n - k + 1)) if k else 0.0
    return dict(
        passed=passed,
        total=total,
        pass_rate=passed / total,
        works=n,
        works_passed=k,
        work_lower_95=lower,
        meets_target=passed / total >= TARGET and lower >= TARGET,
    )


def evaluate(path, split="test"):
    manifest, fingerprint, references = load(path, split)
    if path.with_suffix(".lock").read_text().strip() != fingerprint:
        raise ValueError("Manifest or frozen inputs changed")
    rows = [row for row in manifest.performances if row.split == split]
    if not rows:
        raise ValueError(f"No {split} performances")
    modes = {}
    for mode in manifest.modes:
        results = [
            score_one(
                path.parent,
                row,
                mode,
                references[row.recording],
            )
            for row in rows
        ]
        modes[mode] = dict(
            notes=summarize(results, "passed"),
            figures=summarize(results, "figures_passed"),
            performances=results,
        )
    return dict(protocol=manifest.protocol, split=split, fingerprint=fingerprint, modes=modes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "evaluate"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    args = parser.parse_args()
    try:
        if args.action == "freeze":
            print(freeze(args.manifest))
        else:
            print(json.dumps(evaluate(args.manifest, args.split), indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
