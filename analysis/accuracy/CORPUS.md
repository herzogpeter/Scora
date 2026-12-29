# Independent aria validation

Run the synthetic study after each development phase. Use a separate corpus for claims about real performances. The evaluator reads existing Scora project JSON exports, validates the split and reports one result per performance and mode. It does not train a model or transmit any audio.

## Prepare an evaluation

Create a private manifest with distinct work and recording IDs, one row per complete recording. Use one work ID for every rendering or version of a composition. Assign each work to exactly one of `train`, `dev` and `test`. Reserve unseen performers and recording sessions when curating the test set. Use `verified` only for independently checked performance-specific annotations, with the correct beat map and repeated sections in performance order. A draft or the same source edition used to guide alignment cannot supply independent truth. Mark `figures_verified` only where the figures were independently annotated.

Paths below are relative to the manifest file. Use the `protocol` field to identify the model revisions, settings and permitted human input. Output paths may be reserved before transcription. Each output should have its own project identity and provenance. Keep the recordings, scores and manifest outside version control.

```json
{
  "protocol": "model-r1, configuration-r1, four-staff performance order",
  "modes": ["automatic", "assisted", "edited"],
  "performances": [
    {
      "work": "aria-01",
      "recording": "ensemble-a-take-01",
      "split": "test",
      "audio": "audio/take-01.wav",
      "reference": "annotations/take-01.json",
      "verified": true,
      "figures_verified": true,
      "estimates": {
        "automatic": "runs/take-01-automatic.json",
        "assisted": "runs/take-01-assisted.json",
        "edited": "runs/take-01-edited.json"
      }
    }
  ]
}
```

Run from the Scora repository. Freeze the manifest before generating held-out outputs. The fingerprint covers manifest bytes, source recordings and annotations. Retain the generated sibling `manifest.lock` with the protocol. A new cohort or experiment should have a new manifest filename.

```sh
.venv/bin/python -m analysis.accuracy.corpus freeze /path/to/manifest.json
.venv/bin/python -m analysis.accuracy.corpus evaluate /path/to/manifest.json --split test > result.json
```

Use `--split dev` for development runs where the manifest includes development data. Publish only blind test results, preserving the report with its model protocol and output hashes. The lock detects accidental changes. It cannot prove blinding or identify every re-encoding, alternate work title or overlap with a model’s pretraining corpus.

## Interpret the report

Each mode is evaluated separately. Keep audio-only runs in `automatic`, reference-guided runs in `assisted`, and human corrections in `edited`. Missing, malformed and reference-duplicate outputs count as failures for that mode.

* A performance passes the note test when exact staff-aware precision and recall both reach 90% and every active staff reaches 90% F1. Silent pairs are excluded. Onset and acoustic diagnostics remain separate.
* The independent figures test checks normalized precision and recall against 90% and also reports literal agreement. With no verified figures it returns null.
* Each work passes only if all its applicable performances pass. The conservative target requires a performance pass rate of at least 90% and a one-sided 95% exact lower confidence bound of at least 90% across independent works. Even a perfect result on one work gives a lower bound of just 5%. Thirty independent successes give about 90.5%. The statistical interpretation requires representative independent works.

## Prepare training inputs

Use the same frozen manifest and mark independently checked training performances with `"split": "train"` and `"verified": true`. Supply a mono or stereo PCM or floating-point WAV at 8–384 kHz. The project duration must agree with the WAV within 40 ms, and the last bar boundary must fit the recording. Check the pulse map, rests, repeated sections, ties, octave placement and staff identities before freezing. A reference should cover every written part, including silence.

`analysis.accuracy.training_inputs.recordings(path)` validates the corpus lock and work, reference and audio separation across the entire manifest. Only training rows are decoded into examples. Each example contains the unmodified mix downmixed to mono at 22,050 Hz, the optional isolated vocal at the same rate, sustained pitches, attacks, slot boundaries in seconds and concert A in Hz. Scora runs its local Demucs model when installed. An absent model yields no vocal stem. An invalid stem raises an error.

Pitch and attack arrays have one row per written sixteenth and columns for soprano, first violin, second violin and continuo. MIDI zero represents silence or no new attack. Tied notes sustain across barlines. Boundaries include recorded beat adjustments. The grid represents written notes, including the editor’s integer triplet slots. It does not add ornament playback or synthesize extra training notes.

Save `train_fingerprint(path)` with the fitted model. It identifies ordered training work IDs, recording IDs, audio bytes and reference bytes. The separate corpus lock also protects the held-out entries. Record the model and separation settings alongside the fingerprint.

To fit a candidate model without overwriting the installed weights, select a new output path and retain the run summary.

```sh
.venv/bin/python -m analysis.accuracy.train --manifest /path/to/manifest.json --output /path/to/candidate.npz > training.json
```

The summary describes candidate classification on generated exercises. Use the frozen corpus evaluator separately to measure performance-level note accuracy.
