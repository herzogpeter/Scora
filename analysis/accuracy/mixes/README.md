# Scora 0.3.0 · Single-recording results

**Real performance accuracy remains unverified.** These are regression and engineering tests on generated signals. The initial phase measures the earlier decoders. We used these tests while developing the changes, so the examples cannot estimate generalization. No private recording, live model response or downloaded work entered the benchmark. The automatic mix experiments use no isolated tracks or guide score.

## Eight consecutive runs

Exact written-note F1 counts a match only for the same bar, quarter-note onset, sounding pitch, staff and duration. Multiple simultaneous notes count separately. The formula is twice the number of matches divided by the total number of reference and estimated notes. A substitution counts as one extra and one missing note. Voice number within one staff, dynamics and engraving are outside this metric.

The first orchestra test has 48 reference notes. The second uses 68 notes in a different generator with stereo positions, acoustic overlap and quiet inner parts. The bank test combines isolated calibration tones from macOS General MIDI into one stereo signal before analysis. Each JSON link includes source and input fingerprints. Test counts cover Python tests. The interface also built at every phase.

| Phase | Tests | Orchestra, fixed | Orchestra, auto | Dense stereo | Second bank |
| --- | ---: | ---: | ---: | ---: | ---: |
| [1 · Measurement baseline](01.json) | 399 | 20.00% | 0.00% | 15.71% | 19.05% |
| [2 · Timing and stereo master](02.json) | 444 | 20.00% | 20.00% | 15.71% | 19.05% |
| [3 · Learned instrument evidence](03.json) | 491 | 38.00% | 38.00% | 28.57% | 26.92% |
| [4 · Phrase tracking and unisons](04.json) | 507 | 38.00% | 38.00% | 28.57% | 26.92% |
| [5 · Section listening and fusion](05.json) | 525 | 38.00% | 38.00% | 28.57% | 26.92% |
| [6 · Genre and duration models](06.json) | 547 | 41.67% | 41.67% | 32.35% | 30.77% |
| [7 · Editorial review](07.json) | 556 | 41.67% | 41.67% | 32.35% | 30.77% |
| [8 · Score guide](08.json) | 586 | 41.67% | 41.67% | 32.35% | 30.77% |

The fixed clock supplies tempo and grid. Auto fits tempo and beat alignment from the wave, with profile, meter, tuning and grid supplied. The 68-note mono fold-down and automatic-clock stereo results matched the dense stereo column in every run. A separately labeled, synchronized, individual-track comparison on the first test returned 98.97% throughout. It has strictly more information than any mix test.

### Where the notes went

In the final dense stereo test, pitch plus onset matched 58 of 68 attacks (85.29%). Adding duration left 48 matches (70.59%). Requiring the correct staff as well left 22 (32.35%). None of the eight reference notes belonging to doubled attacks was recovered as a correct doubled staff event. Even perfect staff labels on these detections would leave timing, duration and missed-note errors. At 41.67% on the simpler test, 20 of the 48 notes were exact.

## Single-mix profiles

Transposition stress repeats the fixed-clock probes at −3, +2 and +5 semitones with drum mappings unchanged. The last column shows the range over those three runs. Shifts can push parts beyond their configured register. These are related variants of short probes.

| Profile | Notes | Initial fixed | Final fixed | Final auto | Key shifts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Solo | 11 | 100.00% | 100.00% | 100.00% | 90.91%–100.00% |
| Piano | 22 | 79.17% | 86.96% | 86.96% | 86.96%–95.45% |
| Chamber | 26 | 49.06% | 78.43% | 78.43% | 54.90%–74.51% |
| SATB | 26 | 74.51% | 74.51% | 74.51% | 65.45%–78.43% |
| Renaissance | 30 | 70.00% | 70.00% | 70.00% | 63.49%–74.58% |
| Romantic | 21 | 64.00% | 87.80% | 87.80% | 72.73%–92.68% |
| Pop | 40 | 60.00% | 87.80% | 87.80% | 87.50%–91.14% |
| Rock | 38 | 62.07% | 96.00% | 96.00% | 82.67%–94.59% |
| Jazz | 38 | 65.85% | 98.67% | 98.67% | 93.51%–98.67% |
| Electronic | 38 | 56.00% | 85.71% | 85.71% | 80.00%–82.86% |
| Folk | 19 | 23.81% | 92.31% | 92.31% | 61.54%–97.44% |
| Orchestra | 48 | 20.00% | 41.67% | 41.67% | 32.00%–54.17% |

## Separation, review and supplied notation

Automatic section estimates use the same recording and pitch hypotheses. The recording menu defaults to mix transcription with listening tracks. Fusion is available on request. It did not improve exact F1 on these fixtures. The section-only comparison lost many notes on two of the three probes.

| Final input path | First test | Dense stereo | Second bank |
| --- | ---: | ---: | ---: |
| Mix | 41.67% | 32.35% | 30.77% |
| Sections | 29.85% | 32.82% | 17.78% |
| Fused | 41.67% | 32.35% | 30.77% |

- The local audit covered 66 of 68 estimates on the dense test. All 14 of the weakest fifth by minimum cue were among the 46 incorrect estimates. The audit ranks existing notes only. Confidence is an editorial aid. The opt-in GPT workflow was tested with simulated replies and excluded from the acoustic benchmark.
- The MusicXML alignment test provided all 68 reference notes. It recovered all 10 boundaries within 100 ms, including the endpoints, with 20 ms median and 40 ms maximum absolute error without anchors. The comparison detected a planted pitch change, omission, duration change and insertion. It reported no differences on the unchanged symbolic control. Supplied notes are excluded from automatic performance claims.
- The 24-bar Baroque study ran with and without Demucs, supplied and estimated timing, and eighth and sixteenth grids. The mix held at 80.82% on eighths and 72.55% on sixteenths. With Demucs, the values were 77.75% and 63.24% respectively. The figures are for written-note F1. Figured bass, critique and playback have separate regression tests.

## Reproduce

Check out the commit for the phase of interest in a clean worktree. Install Scora from the [project instructions](../../../README.md). Prepare Basic Pitch and the optional Demucs model as for the Baroque study. Use the corresponding phase number. Each run replaces that phase’s JSON in the worktree. The number labels a snapshot and selects diagnostics. It does not roll back the decoder.

```sh
.venv/bin/python -m pytest -q tests analysis/accuracy
npm run build
.venv/bin/python -m analysis.accuracy.mix_bench --phase 8
```

For the macOS bank arm prefix the last command with `SCORA_NATIVE_BANK=1`. It requires Swift and the system DLS sound bank. The other fixtures are portable. [Independent ensemble validation](../ENSEMBLE_CORPUS.md) describes the held-out recordings, checked reference scores and split controls needed before making a real-performance claim. Report assisted and edited results separately.
