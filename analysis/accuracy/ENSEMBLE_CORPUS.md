# Independent recording checks for Scora ensembles

For real-performance claims use a private, independently verified collection of complete recordings. Keep the synthetic suite for regression checks. Create a manifest outside the public repository, using relative paths to local files. Use stable anonymized IDs made from letters, digits, hyphens or underscores.

```json
{
  "protocol": "v0.2.0 control with default import clock and full profile",
  "modes": ["automatic", "edition", "edited"],
  "performances": [{
    "work": "symphony_01",
    "session": "hall_a_01",
    "recording": "take_01",
    "split": "test",
    "profile": "orchestra",
    "audio": "audio/take_01.wav",
    "reference": "checked/take_01.json",
    "verified": true,
    "estimates": {
      "edition": "drafts/take_01.json",
      "edited": "final/take_01.json"
    }
  }]
}
```

1. Use a second editor to check each reference against the performance, including cuts, ornaments, ties, unisons and repeats. Use ensemble JSON version 2 and canonical staff IDs from the [profile catalog](../../server/profiles.py), e.g. `vn1` and `vn2`. Check concert pitch, each written part and recording-time boundaries. Align alternative spellings and annotate contested readings before freezing. Never use a score supplied to the recognizer as independent truth.
2. Group versions of a work and all performances from one session into the same `train`, `dev` or `test` split. Hold out performers, halls and libraries by design. Record the engine revision, settings and assistance in the protocol. Use `automatic` for one mix with a declared profile, `roster` for manual instrumentation, `edition` for score assistance, `assisted` for model-assisted and `edited` for manually corrected outputs. Keep all output paths distinct from references.
3. Run from the project root. Freeze once before tuning. The lock fingerprints the manifest, recordings and reference files and rejects input changes. Output files may be added after freezing.

```sh
.venv/bin/python -m analysis.accuracy.ensemble_corpus freeze /private/set.json
.venv/bin/python -m analysis.accuracy.ensemble_corpus evaluate /private/set.json --transcribe --split dev
.venv/bin/python -m analysis.accuracy.ensemble_corpus evaluate /private/set.json --transcribe > /private/report.json
```

Use `--split dev` only if development recordings are present. The default split is `test`. With `--transcribe`, automatic results are freshly computed in memory using just the mix and declared recording profile. The full profile is a prior about instrumentation. No reference clock, individual tracks, external service or additional roster is used. Without that flag, provide saved automatic estimates in the manifest too. Check provenance manually for saved outputs. No estimate files are overwritten. Missing or invalid estimates count as failures with zero exact F1 in the profile mean.

Exact matching compares bar, written onset, pitch with cents, staff ID and duration with duplicate counts. Tied continuations count as written symbols. The scheduled onset diagnostic matches playback attacks by pitch within 50 ms irrespective of staff and measure. The diagnostic error fields count discrepancies in written symbols and in pitch/onset pairs. Correction opportunities for staff and duration are separate upper bounds and may overlap.

A pass requires matching meter sequences and at least 90% precision and recall both overall and on every staff containing estimated or expected notes. Every included recording of a work must pass for the work to pass. The per-mode report gives a one-sided exact 95% lower bound across independent works and a second bound adjusted for the number of evaluated profiles using Bonferroni. The combined flag requires a 90% recording pass rate and at least 90% simultaneous lower bound in each included profile. A missing profile makes no claim for that profile. Small pilots, development runs and a single reference cannot establish general accuracy.
