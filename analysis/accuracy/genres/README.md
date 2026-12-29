# Scora 0.2.0 accuracy results

The original 24-bar study produced the same results in every phase across all eight combinations of source, tempo and grid. Exact note F1 was **80.82%** for the mix on an eighth-note grid. The new orchestra test shows why the source matters. The mixed take scored **20.00%** and the same material with one supplied track per player scored **98.97%**. Instrument identity is provided in the second case.

These are small synthetic development tests. The results do not establish accuracy for live performances, the Pergolesi recording or a new genre in general. The hardest cases include assigning a pitch to a particular instrument, identifying doubles and estimating releases. Use the original Baroque editor for figured bass and historical critique.

## Regression checks after each phase

The phase number links to the recorded run. Scores below use detected tempo. The separate known-tempo runs gave identical F1 in each case. Each phase also preserved all 384 pitched symbols when copying an existing score into the new editor. This measures file conversion only. Playback scheduling matched 5/5 hand-timed events in phases 7 and 8.

| Phase | Scope | Python tests passed | Mix eighths | Mix sixteenths | Separated eighths | Separated sixteenths | Additional audio cases |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [0](./00.json) | Baseline | — | 80.82% | 72.55% | 77.75% | 63.24% | 0 |
| [1](./01.json) | Score model and interchange | 259 | 80.82% | 72.55% | 77.75% | 63.24% | 0 |
| [2](./02.json) | Profiles and evaluation | 284 | 80.82% | 72.55% | 77.75% | 63.24% | 0 |
| [3](./03.json) | Rhythm and harmony | 303 | 80.82% | 72.55% | 77.75% | 63.24% | 0 |
| [4](./04.json) | Piano and solo | 317 | 80.82% | 72.55% | 77.75% | 63.24% | 2 |
| [5](./05.json) | Chamber and choir | 336 | 80.82% | 72.55% | 77.75% | 63.24% | 6 |
| [6](./06.json) | Bands and electronic music | 359 | 80.82% | 72.55% | 77.75% | 63.24% | 11 |
| [7](./07.json) | Playback and samples | 363 | 80.82% | 72.55% | 77.75% | 63.24% | 11 |
| [8](./08.json) | Orchestral parts and aligned tracks | 381 | 80.82% | 72.55% | 77.75% | 63.24% | 13 |

## Ensemble diagnostics

Each case is a separate set of test tones and prescribed events. The clock is supplied at 120 BPM in 4/4 with A440 and a sixteenth grid. Scora receives audio and the profile. Only the last row also supplies the individual players’ audio. Each earlier case retained its input checksum and exact result in subsequent phases. The additional cases are excluded from the Baroque comparison.

| Recording profile | Pitch and onset F1 | With staff F1 | Exact F1 | Matched | Output | Reference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Solo | 100.00% | 100.00% | 100.00% | 11 | 11 | 11 |
| Piano | 91.67% | 91.67% | 79.17% | 19 | 26 | 22 |
| Chamber | 94.34% | 60.38% | 49.06% | 13 | 27 | 26 |
| SATB | 98.04% | 78.43% | 74.51% | 19 | 25 | 26 |
| Renaissance | 96.67% | 80.00% | 70.00% | 21 | 30 | 30 |
| Romantic | 80.00% | 76.00% | 64.00% | 16 | 29 | 21 |
| Pop | 84.44% | 62.22% | 60.00% | 27 | 50 | 40 |
| Rock | 85.06% | 64.37% | 62.07% | 27 | 49 | 38 |
| Jazz | 90.24% | 68.29% | 65.85% | 27 | 44 | 38 |
| Electronic | 85.33% | 61.33% | 56.00% | 21 | 37 | 38 |
| Folk | 90.48% | 28.57% | 23.81% | 5 | 23 | 19 |
| Orchestra mix | 88.00% | 20.00% | 20.00% | 10 | 52 | 48 |
| Orchestra with supplied tracks | 98.97% | 98.97% | 98.97% | 48 | 49 | 48 |

Exact F1 is twice the number of matched written notes divided by the sum of output notes and reference notes. A match requires the same bar, onset, pitch, staff and duration. Each occurrence counts once, including unisons. The first column of results omits staff and duration. The second includes staff but omits duration. The orchestral mix scores 24.00% when section replaces exact staff. Per-staff results, clock settings and input hashes are in [the final run](08.json).

A high style rating, a confident estimate, spectral agreement and good playback timing each answer a different question. None substitutes for an independent reference. For your own evaluation, use **Ensembles → Review** with a checked ensemble JSON in matching bar and staff order.

## Reproduce

Use [source setup](../../../README.md#build-from-source) with the optional Demucs weights and start Scora once to generate its original study. Stop the server and run the following in a clean checkout of the phase being compared. The last command replaces that phase's local JSON. For the current release use phase 8.

```sh
.venv/bin/python -m pytest -q tests analysis/accuracy
npm run test:ui
.venv/bin/python -m analysis.accuracy.genre_bench --phase 8
```

The phase setting selects applicable tests. To reproduce earlier behavior use its Git revision. Each snapshot records source and model hashes, runtime versions and the preceding Git tree. The baseline used the [original benchmark](../benchmark.py). [The ensemble test generator](../genre_cases.py) is independent of score playback. [The phase runner](../genre_bench.py) verifies the study checksum, all eight settings and reference counts before writing the report. It performs no external model calls.
