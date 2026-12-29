# Scora accuracy and Pergolesi retake

**28 December 2026 · The 90% release target remains unmet.** Scora recovered 311 of the 384 written notes at the correct staff, pitch, bar, onset and duration in its standard separated eighth-note study run. The original engine recovered 227. The new run proposed 416 notes, giving 74.76% precision, 80.99% recall and **77.75% exact-note F1**. The strongest final configuration scored **80.82%** on the same study without separation.

For Pergolesi, there is no independently checked score for this performance. **Transcription accuracy is unverified.** The counts below measure what changed and where an editor should listen first.

## Synthetic study after each phase

The same 80-second original study, four named lines, 384 reference symbols and [benchmark code](benchmark.py) were used in all six phases. Every linked run records its audio hash, dependencies, source hashes, precision, recall, per-staff results, coverage of the two confidence bins and separate diagnostic probes. Eight configurations ran after each phase. The model with separation used Demucs and Basic Pitch. The mix-only run used Basic Pitch on the complete recording. All detected-timing runs recovered 72 BPM and 24 bars.

| Exact written F1 in percent | Detected, separated 8ths | Detected, separated 16ths | Detected, mix 8ths | Detected, mix 16ths | Known, separated 8ths | Known, separated 16ths | Known, mix 8ths | Known, mix 16ths |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Original](phases/00-baseline.json) | 60.86 | 55.66 | 60.67 | 52.10 | 74.21 | 57.21 | 74.90 | 55.30 |
| [1 · Reference metrics](phases/01-accuracy.json) | 60.86 | 55.66 | 60.67 | 52.10 | 74.21 | 57.21 | 74.90 | 55.30 |
| [2 · Edition alignment](phases/02-reference.json) | 60.86 | 55.66 | 60.67 | 52.10 | 74.21 | 57.21 | 74.90 | 55.30 |
| [3 · Timing and durations](phases/03-rhythm.json) | 68.56 | 49.42 | 74.90 | 55.37 | 68.56 | 49.42 | 74.90 | 55.37 |
| [4 · Part assignment](phases/04-parts.json) | 77.02 | 62.96 | 80.92 | 70.21 | 77.02 | 62.96 | 80.92 | 70.21 |
| [5 · Trained classifier](phases/05-training.json) | 77.75 | 63.24 | 80.82 | 72.55 | 77.75 | 63.24 | 80.82 | 72.55 |
| [6 · Review and figures](phases/06-review.json) | 77.75 | 63.24 | 80.82 | 72.55 | 77.75 | 63.24 | 80.82 | 72.55 |

The benchmark tests the automatic path with no edition, model suggestions or human edits. That explains the flat results in phases 1, 2 and 6. It preserves the original symbol-based protocol for comparability. The separate independent-reference tool joins tied chains and can measure attacks in recorded time. The study is a development regression test, not an unseen sample of opera recordings. Its mono audio is duplicated into stereo for separation. The phase benchmark uses the count-preserving beat fitter. Real imports also use adaptive bar counting and retain stereo data.

### Which parts improved

| Staff | Original separated 8ths | Final separated 8ths | Original separated 16ths | Final separated 16ths |
|---|---:|---:|---:|---:|
| Soprano | 66.97 | 72.17 | 29.50 | 41.06 |
| Violin I | 79.85 | 82.96 | 70.92 | 73.38 |
| Violin II | 32.31 | 56.94 | 45.24 | 51.90 |
| Basso continuo | 40.91 | 96.15 | 85.90 | 93.67 |

All four rows use detected timing. Phase 3 improved bar placement while temporarily hurting several separated results. Phase 4 reduced confusion between the separated voice and ensemble and restored those scores. The learned component improved Violin II in both grids. It also cost Violin I 2.71 points in separated sixteenths relative to phase 4 and reduced the mix-only eighths result by 0.10 points. A model trained on real aligned performances should be tested against both paths. No single setup has demonstrated reliable 90% scores across these parts.

### Additional checks

- On the study, aligning the supplied score to the reference audio placed all 25 boundaries within 100 ms, averaging 42.4 ms absolute error. This is a separate test of synchronization with known notation.
- On eight-second steady and ±90-cent vibrato signals, both outputs now have one MIDI attack, seven ties and no missing slots. The original had 8 and 20 attacks respectively. The bass probe now selects the stronger upper candidate. A separate harmonic test checks a true lower fundamental under a louder second partial.
- The [local classifier](../../server/learner.py) trained on 46,762 candidates from 128 generated signal exercises. Its [validation results](phases/training.json) use 16 distinct generated exercises. The [32-exercise comparison](phases/ablation.json) with simulated vocal leakage or no separation improved pooled event F1 from 56.13% to 57.16%. That comparison is separate from the study. Its signals came from the same generator as the training data.
- The classifier informs violin assignments and repeated string attacks. The packaged model saw zero verified recordings. It does not constitute a trained opera separator. Confidence bins compare observed results against estimates when a verified performance is available. They are not calibrated probabilities for this aria.

## Pergolesi · Stizzoso, mio stizzoso

The new editable project is **Pergolesi · Stizzoso, mio stizzoso · New transcription**. The import reused A major, 2/4, A4 at 438 Hz, 122 quarter notes per minute, sixteenths, beat fitting and Demucs. The adaptive import retained 211 bars. The fresh pass took 35.64 seconds on this machine. The first boundary is at 0.279 seconds. Corresponding boundaries moved a median of 249 ms and at most 559 ms relative to the earlier drafts. Automatic tempo alone suggested 123 BPM and 213 bars, including a short tail. Neither count is independently confirmed.

All three projects have the same decoded mono audio SHA-256. Both earlier score hashes match the local pre-run snapshot. The new take used local inference. The earlier Ultra copy includes provisional edits. No fresh model suggestions were applied to the new take.

| Measure | Original | Earlier Ultra copy | New local take |
|---|---:|---:|---:|
| Bars | 211 | 211 | 211 |
| Written pitched symbols | 3,066 | 2,968 | 3,310 |
| Tie links | 0 | 0 | 402 |
| Distinct attacks | 3,066 | 2,968 | 2,908 |
| Below 0.65 / scored, unpinned symbols | 2,855 / 3,066 | 2,483 / 2,694 | 2,818 / 3,310 |
| Share below threshold | 93.1% | 92.2% | 85.1% |
| Soprano symbols over a stem below −85 dBFS RMS | 34 | 2 | 2 |
| Inferred figure positions | 810 | 791 | 926 |
| Open historical findings | 211 | 183 | 193 |
| Unexplained dissonances | 83 | 67 | 100 |
| Parallel octaves | 54 | 51 | 34 |
| Seventh resolution findings | 55 | 47 | 34 |
| Current historical score / 100 | 36 | 37 | 43 |

**Why the earlier scores changed.** The old evaluator awarded 100 for figured bass when it agreed with figures derived from the same notes. The earlier displayed scores were 52 and 53. The updated evaluation leaves that category unscored in all three drafts. Rescoring under the same rules gives the values above. The new take has fewer open findings than the original but ten more than the Ultra copy. The increase in dissonance findings merits listening. Some may reflect ornaments or voice assignment errors.

### Where to listen first

In **Accuracy → Recording evidence**, inspect bars **78, 89, 163 and 180**. Each has a sustained vocal pitch inside a written rest. The detector also found 8 unassigned attacks in rests and 8 vocal contour disagreements. Use the full recording to decide whether a singer or another part is audible. The adaptive quiet-stem warning is more sensitive than the fixed −85 dBFS test in the table. It flags 54 intervals. The queue contains 490 review prompts in total.

The [time-based comparison](phases/timeline.json) sampled the same recording every 10 ms. The new and original drafts assign the same soprano pitch at only 47.7% of instants where either has a sounding soprano. Their written bass lines differ by exactly one octave for 24.77 seconds. These differences can reflect timing, staff selection or pitch. No draft serves as a truth label.

Project identifiers, recording hashes and raw retake data stay local. The [export checks](phases/export_checks.json) confirm a MusicXML round trip of all 2,908 attacks and 926 figure positions. MIDI has the same number of attacks on the four main staves and begins at the first written bar. The additional keyboard track is excluded from the note benchmark. LilyPond compiled the score to PDF. These are interchange checks only.

## Remaining evidence and scope

The [corpus protocol](CORPUS.md) requires independently annotated performance-specific references, separate works for training and testing, and separate reporting of automatic, edition-assisted and edited output. No such real corpus was supplied. The tooling supports measuring harmful edits and missed notes once those data exist. For a first independent pilot, mark the opening, vocal entries, crossings, rests, a repeat and a cadence before looking at any of the drafts. Keep those passages out of the final blind set.

The app makes a four-line reduction with optional keyboard realization. It still uses one key signature and meter per project. The MusicXML reader expects four mapped monophonic lines or deliberate empty roles. Complex repeats and cuts need an explicit order. Pickup and triplet editing is available, while automatic recognition of varied tuplets, arbitrary meter changes, cadenzas and all ornaments is incomplete. Stereo and continuity are cues for violin identity. The audition stems are estimates derived from the result. No independently verified source figures or historical performance choices were inferred from this recording.

The optional model reviewer uses the [Codex app server](https://learn.chatgpt.com/docs/app-server). Structural proposals were exercised with controlled replies against the actual local validation and staging endpoints. The engineering workflow used scoped changes, repeatable commands and independent checks in line with [OpenAI’s Codex engineering guidance](https://learn.chatgpt.com/guides/best-practices). The playback and comparison paths work locally.
