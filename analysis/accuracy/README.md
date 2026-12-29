# What Scora needs to reach 90% transcription accuracy

This is the pre-implementation assessment. See the [subsequent six-phase results](RESULTS.md) for the updated engine and recording comparison.

**Build a reference-assisted workflow for known arias first.** A reliable MusicXML edition supplies the written parts, rhythmic structure and any original figures. Scora can then focus on where this performance departs from the edition. Keep a separate audio-only workflow for unknown works and measure it independently. I found no published demonstration of consistent 90% accuracy for complete, mixed Baroque arias under the staff, pitch, rhythm and duration test proposed here.

The strongest immediate investment for **both** workflows is better detection of note attacks, releases and beat positions. In a controlled test on Scora’s own study, one configuration reached **90.6%** for sounding pitches by staff and only **60.9%** for complete written notes. Upgrading the model that reviews individual pitches leaves many of those errors untouched.

## What the numbers mean

**Scora’s historical score measures editorial concerns.** [The evaluator](../../server/rules.py#L394) counts severity-weighted findings, scales the penalties by bar count, floors each category at zero and averages available categories. It never compares the transcription with a recording or an independent edition. An expressive passage can trigger an alert even when correctly transcribed. A wrong but consonant passage can pass.

Use three separate displays.

| Display | What it measures | When it can be shown |
|---|---|---|
| Transcription accuracy | Agreement with independent, performance-specific annotations | Only when a reference has been checked |
| Confidence and coverage | Calibrated risk of a wrong note, wrong staff, missing note or timing error | On new material, with the applicable validation set and uncertainty |
| Historical review | Specific concerns about figures, voice leading, dissonance and cadences | On every draft, with severity, source and musical context |

### A practical definition of 90%

Match each estimated note to at most one reference note. Require **the same written staff, pitch including octave, performed bar occurrence, onset within the bar and notated duration**. Split the score into actual performance order before evaluation. Normalize ties to one event for matching, but test their correct display and playback separately. Agree on equivalent ornament spellings before scoring. A trill written with a sign and a measured realization may belong to different layers of the same event. Report accidental spelling separately.

Calculate precision as matches divided by emitted notes, recall as matches divided by reference notes and F1 as twice the matches divided by the sum of those two counts. F1 penalizes both spurious notes and omissions. Publish counts, precision, recall, F1 by staff and the equal-weight mean across active staves. Count each violin separately, including at unisons. Report also a pitch-only diagnostic for ambiguous doublings. Mark genuinely unresolvable passages in advance and publish their coverage.

**Proposed release criterion.** At least 90% of previously unseen complete performances should achieve at least 90% precision and 90% recall on the strict note test, with each active named staff reaching 90% F1. Publish the pass rate and an uncertainty interval by independent work. A mean can hide failures in Violin II or a difficult recording. Define the scope as one singer, two violin lines and written continuo bass. Denser orchestrations need explicit additional parts or a clearly labeled reduction with its own reference.

Treat figured bass as a second release criterion. Match position, normalized interval stack, accidentals and resolutions against an independently annotated bass. Require at least 90% precision and recall on applicable decisions before claiming this capability. Also report literal source agreement and expert acceptance of alternative realizations. Keep unfigured positions out of the positive-match count so blank cells cannot inflate accuracy. Preserve original, inferred, and editorial figures separately.

## Measurements on this installation

### Controlled study

I ran eight configurations on the 80-second, 24-bar [Ombra di sera study](../../server/study.py#L36) with 384 written notes. The singer, both violins and continuo bass are scored. The rendered keyboard is audible in the mix but omitted from the four-staff target. The seeded historical issues in the study do not affect the fact that its written note events generated the test recording. Key, tuning and meter were supplied in every run. The timing comparison uses either the known beat map or Scora’s own tempo estimator and attack alignment, which recovered 72 BPM and 24 bars.

All cells below are pooled F1 percentages. Sounding slots match pitch and staff in each written sixteenth. The next two columns count written attacks. Exact notes additionally require the correct duration.

| Timing | Demucs | Grid | Sounding slots | Pitch + onset, any staff | Pitch + onset + staff | Exact notes |
|---|---|---|---:|---:|---:|---:|
| Detected | On | Eighths | 90.6 | 81.8 | 78.8 | **60.9** |
| Known | On | Eighths | 90.0 | 87.0 | 84.0 | **74.2** |
| Detected | Off | Eighths | 86.6 | 83.0 | 77.3 | 60.7 |
| Known | Off | Eighths | 86.6 | 88.9 | 82.8 | 74.9 |
| Detected | On | Sixteenths | 87.4 | 76.5 | 73.1 | 55.7 |
| Known | On | Sixteenths | 86.6 | 76.6 | 72.3 | 57.2 |
| Detected | Off | Sixteenths | 82.9 | 77.7 | 69.1 | 52.1 |
| Known | Off | Sixteenths | 82.4 | 78.8 | 69.8 | 55.3 |

With Demucs, detected timing and eighths, **227 of 362 estimates** matched **384 reference notes** exactly. That gives 62.7% precision and 59.1% recall. With known timing there were **295 matches among 411 estimates**. The improvement of 68 matches makes timing a high-value experiment. Changing separation alone had little effect on pooled exact-note F1 in this particular study.

| Staff | Reference notes | Exact F1, detected timing | Exact F1, known timing | Onset F1, known timing |
|---|---:|---:|---:|---:|
| Soprano | 104 | 67.0 | 62.8 | 81.4 |
| Violin I | 132 | 79.8 | 82.6 | 88.6 |
| Violin II | 71 | 32.3 | 55.0 | 64.4 |
| Continuo bass | 77 | 40.9 | 94.9 | 98.7 |
| Equal-weight mean, exact notes | | **55.0** | **73.8** | |

All staff rows use Demucs and eighths. The bass benefits most from correct timing. Violin II remains weak even with perfect timing. The soprano does slightly better under automatic timing, so test improvements on each part. All written study attacks fall on eighth boundaries. This favors eighths and gives no reason to force that grid on an ornamented aria.

These are **one synthetic study’s results**. The mono test WAV was upsampled and duplicated for Demucs. The benchmark uses the current inference and quantization code directly, excluding file import, automatic key recognition, editing and human intervention. It scores exact written positions, not millisecond tolerances. It cannot estimate accuracy on a real singer and orchestra.

### The Pergolesi recording

For *Stizzoso, mio stizzoso*, the original project and Ultra copy are both drafts. The recording has no independently corrected reference in this workspace. **Actual transcription accuracy is unknown.**

| Observation | Interpretation |
|---|---|
| The automatic tempo estimate was 82 BPM. The import used 122 BPM in 2/4. Those settings imply 142 or 211 bars over 207.45 seconds. | The pipeline fixes the bar count before local alignment. Neither count has been verified against an edition or hand-marked downbeats. Verify the first downbeat, pickup and repeated sections before editing more pitches. |
| Ultra reviewed 2,855 estimates, 372 edits were accepted, and 2,483 estimates remain below the confidence cutoff. All original beat positions, note starts and durations were preserved. | The review could change pitches or remove detections. It could not repair existing timing errors, split or join notes, or add missed attacks in this pass. |
| 34 original soprano events overlapped extremely quiet vocal-stem intervals below −85 dBFS RMS. Two surviving events in bars 115 and 116 were rated 70.4% and 76.3% confident. | Inspect outliers above the threshold and check the full mix for separator failure. A quiet stem alone cannot prove silence. The review also highlighted possible missing entries in bars 74, 77–78, 80, 124, 159–160 and 205. |
| All 211 bars’ figures match Scora’s own automatic inference in each draft. The overall score rose from 52 to 53 as open findings fell from 211 to 183. | [Figure inference](../../server/music.py#L269) and the [interval check](../../server/rules.py#L177) reuse the same pitches. Figured bass at 100 measures internal agreement here. The source figures still need independent verification. |

## What other systems demonstrate

The measures differ across studies. These numbers are useful for choosing designs, not for ranking all products on a single scale.

| System or study | Evidence and limits | What to borrow |
|---|---|---|
| [Klangio’s five-product benchmark](https://klang.io/blog/music-transcription-benchmark-2026/) | The vendor reports 0.94 score F1 for fingerpicking guitar, 0.86 for violin and piano, 0.72 for chamber ensembles and 0.22 for orchestra. Ten one-minute clips per set. Its score comparison allows global timing adjustments and omits duration and named staff. | Use separate ensemble and solo modes. Evaluate meter and downbeats apart from pitch. Keep a test set independent of the developer. |
| [Kong and colleagues, Table I](https://arxiv.org/pdf/2010.01815#page=8) | High-resolution solo piano transcription reached 96.72% onset F1 on MAESTRO. Requiring offsets brought this to 82.47%. | Estimate attacks and releases explicitly. A 90% onset result leaves the notated duration question open. |
| [YourMT3+, Table 2](https://arxiv.org/pdf/2407.04822#page=5) | One variant reached 81.79% instrument-agnostic onset F1 on URMP ensembles and 67.98% when pitch, onset, offset and instrument type were required. Instrument class still does not distinguish the violin desks. | Trial an instrument-aware event model, followed by a separate identity tracker for the two violins. |
| [Beethoven Symphony Excerpt Dataset, Table 5](https://reference-global.com/article/10.5334/tismir.343?tab=article) | On BSED with a 50 ms onset tolerance, Basic Pitch reached 24.9% F1, YMT3+ 42.3% and the model trained on combined orchestral and MusicNet data 70.8%. These are standalone systems on different repertoire. | Train or fine-tune with realistic, carefully aligned ensembles and compare on recordings absent from training. A generic model swap alone is risky. |
| [QuartetA2S, Lu and colleagues](https://futuremirex.com/portal/wp-content/uploads/2026/audio-to-score-transcription/Lu.pdf) | Fine-tuned note detection, learned four-part assignment, then a correction model trained on actual first-pass errors and deterministic notation. Composite MV2H was 0.8796 on the main set and 0.8179 on the cross-composer set. The task supplied staff information and used synthetic excerpts. | Start with a small classifier over pitch, duration, neighboring notes and staff range. Preserve identity through crossings. Test the correction model on the errors Scora actually makes. |
| [Soundslice](https://www.soundslice.com/help/en/creating/syncing/296/automatic-syncpoints/), [Brazier and Widmer, Table 2](https://aclanthology.org/2021.nlp4musa-1.1.pdf#page=4) | Soundslice can align a recording to notation or detect beats when no notation exists. In a separate opera study, combined music and lyrics tracking placed 94.1% and 91.6% of bar boundaries within one second in two productions. One second is roughly an entire Scora bar here. | Offer both workflows, editable within-bar anchors, and optional lyric cues. Grade synchronization separately from note recovery. |
| [Melodyne](https://helpcenter.celemony.com/M5/doc/melodyneEditor5/en/M5tour_NA_Mode_1?env=standAlone), [AnthemScore](https://lunaverus.com/faq), [ScoreCloud](https://scorecloud.com/learn/audio-to-score-transcription/) | Product documentation describes alternative note candidates, restricting detection to specified instruments, and interpreting note timing with phrases and meter. These are workflow examples without a comparable aria accuracy claim. | Make alternative readings audible, capture the expected ensemble before inference and let a user confirm a whole repeated passage. |
| [Ju and colleagues, ISMIR 2020](https://archives.ismir.net/ismir2020/paper/000040.pdf) | On 120 selected Bach chorales with symbolic inputs, figure classification reached 85.3% with rules and 85.9% with a learned system under musical equivalences. | Evaluate figures using normalized alternatives, suspensions and line movement. Source figures can omit tones or depend on an improvised keyboard part. |

## Recommended development order

### 1. Establish the reference and separate the workflows

Start with an expert-marked pilot of the Pergolesi performance. Include the opening, a fast vocal passage, a violin doubling or crossing, a cadence, a rest with false detections and a repeated section. Annotate all four lines in consecutive passages, including notes missing from both drafts. Have a second reader independently check disputed entries. Use the pilot to debug and reserve different works for final evaluation.

* **Reference-assisted.** Accept a user-supplied MusicXML score. Map parts and transposition, unfold repeats and cuts, identify the first downbeat, then align in two passes. Match sections using chroma and onset probabilities, then refine beat and note timing locally. Let the editor place anchors, confirm the return of the A section and mark cadenzas. Keep edition, performance and editorial readings distinct. [Research on labeling repeats](https://arxiv.org/abs/2411.07428) supports this targeted human input.
* **Audio-only.** Preserve the stereo recording. Estimate pitch reference and multiple tempo, meter, pickup and beat-phase candidates. Allow beat insertions, deletions and local tempo changes. Mark accompaniment-free recitative and fermatas as flexible passages. Provide an early preview of plausible grids, with a tap for the first downbeat and a later check point.
* **Proof of improvement.** Compare automatic timing, a few editor anchors and a full reference map on identical audio. For assisted runs, compare with the simply aligned edition and measure recovery of actual performance differences, including the false-change rate for unchanged notes. Otherwise a copied edition could score highly without hearing the performance.

### 2. Fix note segmentation and rhythmic representation

[The current decoder](../../server/audio.py#L269) selects a pitch per grid slot, then groups slots into notes inside each bar. [Beat fitting](../../server/alignment.py#L23) can move each anchor only 36% of a nominal beat. The [score model](../../server/music.py#L166) represents durations in sixteenths. An eight-second continuous test tone at 120 BPM in 2/4 yielded **eight MIDI attacks and zero MusicXML ties**. With a deliberately wide ±90-cent vibrato at 5.6 Hz it yielded 20 attacks and marked 34 of 64 slots as rests. These are signal tests, not estimates of singer behavior.

* Store continuous start, release, pitch contour, attack probability, source evidence and candidate identities before choosing written durations. Track the sung pitch through vibrato, distinguish fresh syllable attacks from held vowels, and retain competing ornament interpretations.
* Score candidate rhythms for whole phrases using the beat map and onset evidence. Allow mixed subdivisions, ties, pickups, changing meter, triplets and explicit rests. A held event split for engraving must retain one playback attack in the synth and MIDI. Test MusicXML and LilyPond round trips for the same meaning.
* **Acceptance checks.** A sustained tone crossing eight bars plays once with a continuous tie chain. A genuinely repeated tone keeps its separate attacks. A tempo ramp, an initial pickup and a pause preserve the next downbeat. Reproduce both grids on the study and verify improvement on real annotated passages before changing defaults.

### 3. Recover the correct voice, bass octave and violin identity

Scora [extracts a mono vocal estimate](../../server/audio.py#L73) and runs Basic Pitch on the voice and the remaining ensemble. [Demucs](https://github.com/facebookresearch/demucs) targets broad stems. [Spotify describes Basic Pitch](https://github.com/spotify/basic-pitch) as strongest on isolated instruments. Scora’s [violin audition tracks](../../server/strings.py#L62) are reconstructed using the estimated score. They cannot independently validate which violin played a note.

* Add a vocal activity and pitch-contour model, compare stem and mixture, and surface cases where an energy drop disagrees with a confident note or singing is audible in an estimated rest. Use independent thresholds per recording and voice.
* Replace the [fixed low-bass preference](../../server/audio.py#L183) with an octave-aware trajectory using fundamental and upper-harmonic evidence, continuity, onset timing and the surrounding progression. The current octave bonus is 0.264. In the supplied probe, a lower candidate scoring 0.20 beats its upper octave at 0.46. Test heard bass sounding octaves separately from any written octave convention.
* The [part decoder](../../server/audio.py#L172) deletes the sung pitch from instrumental candidates and disallows equal or crossed violins. Permit doublings, silence, unisons and crossings. Use stereo position where useful, note overlap, attack shape, timbre and phrase continuity. Include a keyboard or other-instrument category so surplus peaks need not occupy either violin line. [Unison evaluation research](https://www.audiolabs-erlangen.de/content/05_fau/professor/00_mueller/03_publications/2026_BerendesAMM_UnisonNotes_DAGA_ePrint.pdf) explains the intrinsic ambiguity.
* **Controlled comparison.** Keep the existing recognizer fixed and replace only assignment. Next compare the winning assignment with Basic Pitch, an ensemble-aware model and an in-domain fine-tune. Track Violin II exact F1, cross-staff swaps, unison recall, bass octave errors, false vocal notes per silent minute, peak RAM and processing time on the target Mac. This isolates the value of each change.

### 4. Improve figures, confidence and review

* Infer figures from structural bass events and upper voices across time. Evaluate passing notes, prepared suspensions, resolutions and cadences in context. Preserve explicit figures and allow more than one plausible realization. Have a continuo specialist review examples where the source omits figures. Keep historical checks advisory. Rewarding fewer dissonances can erase correctly transcribed ornamentation.
* Calibrate [the current weighted confidence](../../server/audio.py#L234) on separate recordings. Distinguish pitch, onset, duration, staff and missed-event risk. In the study with known timing, Demucs and eighths, **137 of 216** low-confidence estimates were exact matches, while **37 of 195** above or at the cutoff were wrong. A confidence threshold is an editing queue. It cannot label ground truth.
* Give [Ultra review](../../server/ultra.py#L125) confidence values, competing hypotheses, comparable passages and short audio evidence. Allow explicit insert, split, join, tie and timing suggestions with undo, including challenges to rests. Separate automatic approvals from human decisions and preserve pinned edits. The previous batch review used a custom confidence-aware path. Its accepted proposals remain provisional labels.
* **Acceptance checks.** Compare local-only, assisted and editor-approved results on the same recordings. Report correct fixes, introduced errors, missed errors and minutes of editing per minute of music. Reject a change that systematically damages a weaker part even when the overall average rises.

## Evidence needed before claiming 90%

1. Build independent performance annotations from permitted recordings and editions. Include different singers, pitches, rooms, compression, tempos, ornaments, instrument balance and ensemble sizes. Use separately captured rehearsal tracks where available to adjudicate identities. [URMP](https://labsites.rochester.edu/air/projects/URMP.html) is useful for preliminary ensemble tests but does not establish Baroque vocal accuracy.
2. Keep every version and rendering of a work in one split. Also reserve unfamiliar singers, ensembles and composers. Tune on development examples, freeze settings, then run full recordings once on a blind test. Count failed imports and abstentions. Report automatic, reference-assisted and manually edited scores separately.
3. Use a separate acoustic diagnostic alongside the strict written test. Match by staff within 50 ms and 50 cents, then require offsets within the greater of 50 ms and 20% of the reference duration, following [mir_eval](https://mir-eval.readthedocs.io/latest/api/transcription.html). Also measure barline and downbeat errors, pickup handling, tie fidelity, spelling and ornaments. A performance-specific reference should identify differences from the printed source.
4. Publish the per-work distribution, worst staff, reference coverage and confidence bounds. For illustration, with independent representative works, 27 passes out of 30 estimates a 90% pass rate but provides weak assurance. Even 30 passes out of 30 only gives a one-sided 95% exact lower bound of about 90.5% (0.05 raised to the power 1/30). More recordings are needed to support separate claims for difficult subgroups. Multiple excerpts from the same aria are not independent works.

## Reproduce the local assessment

From the Scora repository root with its existing local environment and models installed, run the commands below. The scripts read only the supplied synthetic study or generated test tones and do not submit model requests, fetch recordings or modify projects.

```sh
.venv/bin/python -m analysis.accuracy.benchmark
.venv/bin/python -m analysis.accuracy.probes
.venv/bin/python -m pytest -q tests analysis/accuracy/test_benchmark.py
```

The [measured results](study_results.json) include exact counts, component scores, the audio checksum and dependency versions. [The benchmark](benchmark.py) compares multisets of events, so a single estimate cannot receive credit for two unison notes. The two confidence-bin entries use the full reference as a denominator for recall. Use their precision when interpreting correctness within each bin. The [unit checks](test_benchmark.py) cover matching, duplicates, staff swaps and false reattacks. [The signal probes](probes.py) exercise actual pitch detection and MIDI and MusicXML export, plus the isolated bass choice. This assessment leaves Scora’s production code and both Pergolesi projects unchanged.
