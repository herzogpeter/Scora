"""Rescore the three saved Pergolesi drafts and an Ultra-reviewed retake read-only."""

import argparse
import json
import re
from itertools import combinations
from pathlib import Path

import numpy as np

from server import audio
from server.accuracy import _events
from server.music import PARTS, Project, midi, offsets

from .retake import checksum, compare

BASE = Path(__file__).parent
LABELS = ("Original", "First Ultra", "New local", "New Ultra")


def profiles(project, times):
    """Sample sounding pitches at the same recording times, honoring pulse, shift and ties."""
    sound = np.zeros((len(times), len(PARTS)), dtype=int)
    attacks = {}
    for v, staff in enumerate(PARTS):
        events = _events(project, v)
        attacks[staff] = len(events)
        for ev in events:
            a, b = np.searchsorted(times, [ev.start, ev.end])
            sound[a:b, v] = midi(ev.pitch)
    return sound, attacks


def rhythm(bar, v):
    # Replacing a false detection with an equal-length rest leaves the division intact.
    return [(t, n.d, n.shift, n.triplet, n.tie) for t, n in offsets(bar.parts[v])]


def difference(a, b, left, right):
    occupied = (left != 0) | (right != 0)
    same = ((left == right) & occupied).sum(axis=0)
    total = occupied.sum(axis=0)
    shared = min(len(a.bars), len(b.bars))
    delta = np.abs(np.array(a.starts[: shared + 1]) - b.starts[: shared + 1])
    changed = {
        staff: [i + 1 for i in range(shared) if rhythm(a.bars[i], v) != rhythm(b.bars[i], v)]
        for v, staff in enumerate(PARTS)
    }
    both = (left > 0) & (right > 0)
    swaps = (
        both[:, 1]
        & both[:, 2]
        & (left[:, 1] != left[:, 2])
        & (left[:, 1] == right[:, 2])
        & (left[:, 2] == right[:, 1])
    )
    return {
        "agreement": {s: float(k / n) if n else None for s, k, n in zip(PARTS, same, total)},
        "violin_exchange_seconds": float(swaps.sum() / 100),
        "bass_octave_seconds": float((both[:, 3] & (abs(left[:, 3] - right[:, 3]) == 12)).sum() / 100),
        "rhythm_bars_by_staff": changed,
        "rhythm_bars": len(set().union(*changed.values())),
        "pulse_bars": sum(x.pulse != y.pulse for x, y in zip(a.bars, b.bars)),
        "moved_boundaries": int(np.count_nonzero(delta > 1e-6)),
        "max_boundary_ms": round(float(delta.max()) * 1000, 1),
        "unpaired_bars": abs(len(a.bars) - len(b.bars)),
    }


def collect(fourth):
    snapshot = json.loads((BASE / "phases/retake.json").read_text())["projects"]
    ids = [s["project"] for s in snapshot] + [fourth]
    if len(ids) != 4 or len(set(ids)) != 4 or not all(re.fullmatch("[0-9a-f]{32}", i) for i in ids):
        raise ValueError("Supply a distinct saved fourth Scora project ID.")
    rows = compare(ids)
    if {r["audio_sha256"] for r in rows} != {snapshot[-1]["audio_sha256"]}:
        raise ValueError("The source recordings differ. Compare only copies of the original take.")
    scores = []
    signals = []
    times = np.arange(0.005, min(r["seconds"] for r in rows), 0.01)
    for i, (row, name) in enumerate(zip(rows, LABELS, strict=True)):
        path = audio.DATA / row["project"] / "project.json"
        p = Project.model_validate_json(path.read_text())
        if p.id != row["project"] or checksum(path) != row["score_sha256"]:
            raise ValueError("The draft ID or contents changed during the comparison.")
        if i < len(snapshot) and row["score_sha256"] != snapshot[i]["score_sha256"]:
            raise ValueError(f"{name} no longer matches the saved retake snapshot.")
        sound, counts = profiles(p, times)
        notes = [n for b in p.bars for part in b.parts for n in part]
        row.update(
            label=name,
            attacks_by_staff=counts,
            attack_count=sum(counts.values()),
            pinned_pitches=sum(n.locked and n.p != "R" for n in notes),
            pinned_rests=sum(n.locked and n.p == "R" for n in notes),
        )
        if not row["scored_notes"]:
            row["uncertain_fraction"] = None
        scores.append(p)
        signals.append(sound)
    pairs = {
        f"{LABELS[i]} vs {LABELS[j]}": difference(scores[i], scores[j], signals[i], signals[j])
        for i, j in combinations(range(4), 2)
    }
    return dict(projects=rows, pairs=pairs, reference=None, sample_period_ms=10)


def percentage(value):
    return "—" if value is None else f"{value:.1%}"


def markdown(report):
    drafts = report["projects"]
    pairs = report["pairs"]
    source, reviewed = drafts[-2:]
    primary = pairs["New local vs New Ultra"]
    lines = [
        "# Pergolesi · Stizzoso, mio stizzoso",
        "",
        "**Transcription accuracy is unverified.** The four drafts have identical decoded recording "
        "hashes. All were reevaluated with the same Scora engine. The score reflects open historical "
        "concerns and the categories available for each draft.",
        "",
        f"The new local draft scored **{source['historical_score']}/100** with **{source['flags']}** "
        f"open findings. After review it scored **{reviewed['historical_score']}/100** with "
        f"**{reviewed['flags']}** open findings. Written rhythm differs in "
        f"**{primary['rhythm_bars']} bars**.",
        "",
    ]

    def table(title, entries):
        lines.extend([f"| {title} | " + " | ".join(LABELS) + " |", "|---|---:|---:|---:|---:|"])
        for label, values in entries:
            lines.append(
                f"| {label} | " + " | ".join("—" if v is None else str(v) for v in values) + " |"
            )
        lines.append("")

    table(
        "Measure",
        [
            ("Historical score / 100", [r["historical_score"] for r in drafts]),
            *[(key, [r["metrics"].get(key) for r in drafts]) for key in drafts[0]["metrics"]],
            ("Open findings", [r["flags"] for r in drafts]),
            ("Dismissed findings", [r["dismissed"] for r in drafts]),
            ("Figured positions", [r["figured_locations"] for r in drafts]),
            ("Figure basis", [r["figure_source"] for r in drafts]),
        ],
    )
    lines.append(
        "A dash means that category lacks an applicable check. Automatically inferred figures "
        "alone do not provide an independent reference.\n"
    )
    flags = sorted(set().union(*(r["open_by_type"] for r in drafts)))
    table("Open finding", [(f, [r["open_by_type"].get(f, 0) for r in drafts]) for f in flags])
    table(
        "Score contents",
        [
            ("Bars", [r["bars"] for r in drafts]),
            ("Written pitched symbols", [r["notes"] for r in drafts]),
            ("Ties", [r["tied_continuations"] for r in drafts]),
            ("Pitched attacks", [r["attack_count"] for r in drafts]),
            *[(s + " attacks", [r["attacks_by_staff"][s] for r in drafts]) for s in PARTS],
            ("Pinned pitched symbols", [r["pinned_pitches"] for r in drafts]),
            ("Pinned rests", [r["pinned_rests"] for r in drafts]),
            ("Below 65% / eligible", [f"{r['low_confidence']} / {r['scored_notes']}" for r in drafts]),
            ("Share below 65%", [percentage(r["uncertain_fraction"]) for r in drafts]),
        ],
    )
    lines.extend(
        [
            "Each tied chain counts as a single attack. The confidence queue counts unpinned pitched symbols "
            "with a numeric estimate, including tie segments. A model edit can pin or remove a note and "
            "change the denominator. A smaller queue cannot establish higher accuracy.",
            "",
            "## Timing and staff comparison",
            "",
            "| Draft pair | Soprano | Violin I | Violin II | Bass | Bars with rhythm changes | Moved boundaries | Largest shift (ms) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for label, data in pairs.items():
        values = " | ".join(map(percentage, data["agreement"].values()))
        lines.append(
            f"| {label} | {values} | {data['rhythm_bars']} | {data['moved_boundaries']} "
            f"| {data['max_boundary_ms']} |"
        )
    lines.extend(
        [
            "",
            "Pitch agreement samples the same recording every 10 ms on each staff while either draft sounds. "
            "A rest against a sounding pitch counts as disagreement. The sampling uses each draft’s own "
            "bar boundaries, beat timing and onset offsets. It excludes the generated keyboard.",
            "",
            "The rhythm count covers shared measures with changes to event boundaries, durations, "
            "onset offsets, triplets or ties. Replacing a false detection with an equal-length "
            "rest preserves the division. The boundary count includes the first and last barlines.",
            "",
            f"The two newest drafts place the same pair of distinct violin pitches on opposite "
            f"staves for {primary['violin_exchange_seconds']:.2f} seconds. The bass differs by "
            f"one octave for {primary['bass_octave_seconds']:.2f} seconds. These are differences "
            "between drafts, and neither draft establishes the correct reading.",
            "",
            "[Full measurements, project hashes and bar lists](phases/four_drafts.json)",
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fourth")
    parser.add_argument("--output-dir", type=Path, default=BASE)
    args = parser.parse_args()
    report = collect(args.fourth)
    body = markdown(report)
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    (args.output_dir / "phases").mkdir(parents=True, exist_ok=True)
    (args.output_dir / "phases/four_drafts.json").write_text(payload + "\n")
    (args.output_dir / "FOUR_DRAFTS.md").write_text(body)
    print(body)
