# Scora

Scora is a local transcription, notation and review studio. Open **Ensembles** for solo, piano, choral, chamber, band and orchestral recordings. The original Baroque workspace starts with solo voice, two violin parts and basso continuo. The included 24-bar *Ombra di sera* is an original diagnostic study. It contains intentional errors and a synthesized reference take so you can try the local workflow offline.

[Ensemble walkthrough](#ensemble-studio) · [Eight-phase accuracy results](analysis/accuracy/genres/README.md) · [Baroque workflow](#first-pass-through-an-aria)

## Try the preview

Download **[Scora-Preview.zip](https://github.com/herzogpeter/Scora/releases/latest/download/Scora-Preview.zip)** from [Releases](https://github.com/herzogpeter/Scora/releases), or use the copy shared with you. Extract the whole ZIP into a writable folder. The automatic GitHub source archives are for development and require the build steps below.

1. Have [Python](https://www.python.org/downloads/) 3.11 or 3.12 with pip, or uv, installed. The first launch uses the internet to set up the Python libraries and Basic Pitch in the extracted folder.
2. On Mac open **Start Scora.command**. On Windows open **Start Scora.cmd**. On Linux run `python3 start_scora.py` with Python's venv module installed. The [quick start](preview/START%20HERE.txt) includes terminal alternatives.
3. A browser opens on this computer. Play *Ombra di sera*, select a finding, loop its bar and try **Edit bar** and **Undo**. Use **Import audio** to try your own recording. Press **Ctrl+C** in the terminal to close the server.

The preview stores projects in a separate folder shown at startup. The basic workflow needs no account. Use `python3 start_scora.py --demucs` (Windows `py -3 start_scora.py --demucs`) to install the optional separation model. PDF preview needs LilyPond. GPT review requires a compatible signed-in Codex installation and sends selected material to the model when requested.

## Build from source

For a clean checkout, install Node 24, npm, and uv or Python 3.11. Run `./setup.sh` from this directory. On macOS the Xcode command line tools build the app. On other platforms with Bash, or for a browser session on Mac, run `npm start` after setup and visit [the local studio](http://127.0.0.1:8765). For UI development, start the Python server and run `npm run dev` in a second terminal.

On macOS, double-click **Scora.app** after setup. It uses a native Swift window with a WebKit view, file chooser and export dialog. The build installs a runtime under `~/Library/Application Support/Scora/Runtime`. Rebuild with `./setup.sh` after changing source code or moving to another Mac. The app starts a local Python process on 127.0.0.1 port 8765 and closes it on quit. It reuses any Scora server already running on that port.

To rebuild the shareable ZIP from source, run `npm ci`, `npm run build` and `python3 preview/package.py`. The archive and SHA-256 checksum are written to `releases/`. The packager includes the compiled interface, license notices, server and launcher. Personal recordings, projects, external weights and credentials stay on the local machine.

Setup installs the [Basic Pitch](https://github.com/spotify/basic-pitch) 0.4.0 package without its framework dependencies. Scora loads only the packaged ONNX weights. The script also downloads and verifies a pinned [HT-Demucs ONNX model](https://huggingface.co/StemSplitio/htdemucs-onnx) of about 158 MiB. Set `SCORA_NO_DEMUCS=1` to skip this optional download. Local analysis, playback, editing, and exports work offline once installed. Opening YouTube or a linked historical reference requires a connection.

## Accuracy and alignment

Use the **Accuracy** control in the evaluation panel. The historical score summarizes open rule findings. It cannot establish how many notes are correct. The [six-phase measurements and the Pergolesi comparison](analysis/accuracy/RESULTS.md) provide the results and limitations of this build.

1. **Verified project** compares a draft with independently checked Scora JSON for the same performance and bar order. Export the checked project from Accuracy first. The comparison counts a tied chain once, preserves unisons and checks pitch, performed bar, attack, duration and staff. Confidence bins show where estimates disagree with the reference. Missing attacks have no confidence. For blind validation see the [corpus protocol](analysis/accuracy/CORPUS.md).
2. **MusicXML edition** accepts partwise XML or compressed MXL. Map the four lines, check the transposition, repeat order and cuts, then choose **Compare edition** or **Align to recording**. Supply a first downbeat and later bar anchors if needed. Listen to low-agreement bars and save the aligned edition as a new project. The source edition and draft remain separate. Edition agreement measures differences from print and includes no independent guarantee of performance accuracy.
3. **Import audio → Preview tempo, tuning and downbeats** analyzes the first minute locally. Listen to the recording, choose among octave or meter alternatives and enter the preferred settings. The first bar time and optional later bar number and time constrain the adaptive clock. To omit a lead-in, set the first bar after it. Under **Ornaments & timing**, mark an opening pickup from shared leading rests, tie adjacent equal pitches or convert a quarter span to three eighth-note triplets. Ties remain a single attack in playback and MIDI.
4. **Recording evidence** lists possible missed attacks, disagreements between the vocal contour and the score, and quiet-stem outliers. Filter by staff and audition the full mix. New imports keep stereo audio, separated signals when requested, and local frame and event estimates. Older projects lack the evidence archive. The decoder follows bass octaves and two violin lines and allows crossings, unisons and vocal doubling with supporting evidence. Check the two violin identities by ear, especially on mono sources.
5. **Local ensemble model** uses a small trained classifier to refine violin identity and repeated attacks. [Training code](analysis/accuracy/train.py) takes generated signals and optional verified train-split recordings. The included weights used 128 generated exercises and zero verified recordings. Rebuild in a separate location with `.venv/bin/python -m analysis.accuracy.train --output .data/candidate.npz`. The study and the aria are excluded from training. Confidence remains an editing priority until validated on comparable real recordings.
6. **Figure readings** shows the current bar’s structural sonorities, suspensions and resolutions. Select a reading to hear its location. Explicit figures and intentional blank edits are protected during reanalysis. A derived figure stack alone no longer earns the figured-bass metric. Optional Astra review supports structural diffs and undo as described below. A model-assisted edit remains provisional until checked independently.

Run `.venv/bin/python -m pytest -q tests analysis/accuracy` and `npm run test:ui` for the complete Python and browser suites. The frozen study results in `analysis/accuracy/phases` cover all eight configurations after each phase. Run `.venv/bin/python -m analysis.accuracy.benchmark` to measure the current code without replacing those records. For editorial comparisons against verified references, use `.venv/bin/python -m analysis.accuracy.changes MANIFEST.json` after freezing the manifest. This reports newly recovered events, correct events lost, introduced errors and false changes.

## First pass through an aria

1. Choose **Import audio**. Set the key, meter, approximate tuning and quantization before analysis. An empty tempo requests a rough estimate. A known tempo in quarter notes per minute and a known tuning are preferable. Select **Separate voice and ensemble** for vocal, ensemble and individual violin audition tracks.
2. Use **YouTube sync** for a video reference. A link alone attaches the embedded player to the current score. Add a matching audio file you are authorized to use to create a new transcription. The video position equals score time plus the offset in seconds. The [YouTube player](https://developers.google.com/youtube/iframe_api_reference) controls synchronization. Scora does not extract audio from a URL. Videos with embedding disabled may not play.
3. Click the overview waveform, spectrogram, bar number, or a finding to move the playhead. Pick **Source audio**, a separated stem, **YouTube** or **Score synth** in the spectrogram menu. The lower-right split icon places the spectrogram on the left and the score beside it. The default stacked view leaves room for more bars. The layers menu toggles individual pitch traces.
4. Double-click a measure or press **E**. Correct the bass first, then the other parts. Enter written pitches such as `C#5`, `Bb4`, or `R` for a rest. Durations on each staff must fill the bar. Edit the start or end time to align adjacent bars to rubato. Global tempo changes rescale every bar boundary. They do not reanalyze the recording.
5. Use **Infer from parts** to replace the draft figures for this bar, or enter figures by beat. Separate vertically stacked intervals with a slash. Examples include `6`, `6/4`, `7/#3`, `b5` and `n3`. A lone accidental affects the third. Enter a second figure on a later beat for a resolution. Beat numbers follow the denominator, including eighth-note beats in 6/8. Apply changes to save and rerun all checks.
6. Listen to **Score synth**. M and S mute and solo synthesized staves. These controls select score playback. The continuo combines bowed bass and a harpsichord realization where figures are given. The synthesizer models a vowel, bowed strings, and plucked partials with Web Audio. It uses equal temperament at the selected A4. The timbres are approximations.
7. **Export** produces a five-part General MIDI file, [MusicXML 4.0 with figured bass](https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/figured-bass/) or [LilyPond source](https://lilypond.org/doc/v2.27/Documentation/notation/figured-bass.html). MIDI begins at the first written bar, uses a tempo map for corrected bar lengths and requests pitch-bend tuning. Some players ignore tuning messages. The engraving formats preserve spelled notes and figures. LilyPond uses the project's nominal tempo.

| Shortcut | Action |
| --- | --- |
| Space | Play or pause |
| Left or right arrow | Previous or next bar |
| L | Loop selected measure |
| E | Edit current bar |
| Command Z or Ctrl Z | Undo |
| Shift Command Z or Shift Ctrl Z | Redo |
| Escape | Close the open menu, dialog or expanded view |

On macOS projects live in `~/Library/Application Support/Scora/Projects/<id>/`. Other platforms use `.data/<id>/`. Each contains an editable `project.json`, local playback audio, waveform and spectrum. Imports store a decoded mono working copy plus optional voice, ensemble and string stems. The upload scratch file is removed after processing. Back up the entire project folder to keep audio and notation together. Undo covers the latest 40 edits in the current session. The title menu switches projects. Close the app before manually restoring project files.

## 1. Review string assignments

Choose **Separate voice and ensemble** when importing. For new separated recordings, solo **Violin I estimate** or **Violin II estimate** from the source menu. These are approximate listening aids. Unisons and overlapping harmonics can leak between lines. They reflect the original analysis. **Score synth** plays your edited assignment.

Choose **Review low confidence** in the footer when estimates below 65% exist. Amber marks uncertain notes. The left and right arrows cycle through affected bars. In **Edit bar → Staff assignment**, check each note and the duration-weighted staff average. Confidence combines 60% model activation, 22% spectral evidence and 18% separation from alternatives, with reductions for possible vocal bleed and ambiguous violin positions. For vocals the model activation also supplies the spectral term. Use it to prioritize listening. It is not a calibrated probability. Study notes and older imports may lack estimates.

Select a note and press **1–4** or choose a destination staff. The overlapping span swaps, even across unequal durations. Reassignment keeps syllables on soprano attacks. If an exchange would strand one on a rest, move or clear the syllable first. Both sides are pinned, including rests. Check the figured bass and apply to refresh critique and synthesis. Pin or unpin individual notes in the same panel. In the project menu choose **Reanalyze recording** to update unpinned material using the stored recording and current timing. Review the bar count before applying. Reanalysis preserves pins and edited figures in that project. A new import is independent.

## 2. Align the recording

**Align beats to recorded attacks** uses spectral changes near the nominal grid to estimate a smooth beat map during import. Clear the checkbox for a fixed grid. The adaptive clock follows local tempo and pauses, estimates the number of beats, and then refines attacks. The grid can start after recorded lead-in. A missing pickup, large tempo change or a long stretch of silence can still require correction. Beat positions drive transcription, repeat analysis, pitch overlays, score playback, finding navigation and the MIDI tempo track.

Under **Edit bar → Nudge bar boundaries**, move either shared edge by 10 or 50 ms or type an exact time. Adjacent beat intervals scale with the bar. Apply, listen on loop and undo if needed. Nudging does not rewrite notes. Run another local pass to update unpinned pitches.

For reliable audio-only use, import your own recording or video file and choose **Source audio**. The local copy remains playable offline. YouTube URLs use the embedded player with an optional offset. If embedding fails, Scora pauses and switches back to your local recording. Press Play to resume. Choose **YouTube linked → Use local audio** to keep the link for later. Linking a URL by itself does not supply a recording to the transcription engine.

Hover over or focus the waveform or spectrogram for time controls. Scroll to zoom around a timestamp, Shift-drag to pan, or drag normally to seek. With either view focused, use **+ / −** to zoom, **← / →** to pan, **Shift + ← / →** to seek 10 ms and **0** to reset. The two views can use different scales.

## 3. Shape ornaments and timing

From the project menu choose **Next possible ornament**, when available, or **Edit bar → Ornaments & timing**. The detector looks for short alternating notes, upper and lower neighbors, and accented short notes resolving by step. These notation patterns are suggestions. A written-out passage can be intentional. **Condense** replaces that group with a single marked note for the same duration. Select a staff and note to insert a trill, turn, lower mordent or appoggiatura directly. A grace pitch can override the upper neighbor. Check the editorial spelling by ear.

Choose **Measured**, **Florid** or **Restrained** for the project. **Custom** saves a personal trill rate of 4–18 notes per second and an appoggiatura duration of 10–75% of the principal note. The realization uses diatonic neighbors in the project key and varies the speed or length of the embellishment. The **Free timing** slider moves each interior onset up to 49% of a sixteenth earlier or later in 1% steps. The preceding note adjusts automatically. Use bar edges for larger timing changes. These expressive offsets and realized ornaments play in Score synth and MIDI. Printed parts retain metered durations and ornament marks. The critique checks the written principal notes.

## 4. Edit the continuo independently

Choose **Edit bar → Continuo realization**. The timeline shows the generated right hand over the bass. Choose a beat and enter up to six pitches separated by spaces. **Set chord** overrides that span, **Silence** rests it and **Reset** restores generation. An override lasts to the next bass note, figure or override. Changing the project style preserves manual chords. The bowed bass retains its own notation.

| Preset | Editorial treatment |
| --- | --- |
| Simple | Realize written figures only, as in the original study. |
| Sparse | Retain explicit intervals, omit implicit fifths and use a third over plain unfigured bass. |
| Full | Play block chords with octave reinforcement on consonant root-position triads. |
| French | Favor compact voicings and common tones, with a light upward roll. |
| Italian | Choose a wider register and more distinct broken attacks. |

Scora checks keyboard overrides against the figures and reviews density or span under the selected preset. The number of parts draws on [Heinichen, pp. 130–132](https://essaysonmusic.com/heinichens-general-bass-triads-and-number-of-parts/). For lightly spread chords see [Gasparini, ch. IX, p. 79 in translation](https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf#page=93) and [Mattax, §§4.1–4.4](https://sscm-jscm.org/v11/no1/mattax.html). The national labels, attack delays and limits are modern editorial choices. Score synth and MIDI play the realization. Both engraved exports add the keyboard staff for a custom chord, a non-simple style or the print option.

## 5. Optional GPT-6.3 Astra · Ultra review

Select the first measure and choose **GPT review**. Use **Through bar** to select up to eight consecutive measures. Scora checks for a local [Codex app server](https://learn.chatgpt.com/docs/app-server) signed in with ChatGPT and verifies that it offers `gpt-6.3-astra` with [Ultra reasoning](https://help.openai.com/en/articles/20001354-choosing-a-model-in-chatgpt). If unavailable, Scora displays the reason and keeps local editing available. It never substitutes another model. No separate API key is required.

**Review bar** or **Review bars** requires a network connection and uses your ChatGPT allowance. Scora sends the selected range’s draft notation, including manual keyboard chords, up to one neighboring measure on each side, key, meter, tuning, tempo and local rule evidence. The model also receives confidence, tie and triplet markings, plus aggregate alternative pitches in similar passages. Your title and YouTube link stay local. **Include bar audio** also shares just the selected range of the local recording, up to 30 seconds, and candidate pitch and attack evidence from that interval. Audio is off by default.

Read the advice alongside each historical reference. Use **Stage figure** or **Stage pitch** to put individual corrections in the draft. Check the bar number, beat and before/after value on each suggestion. **Apply changes** saves all staged bars together and reruns the local checks. **Undo** restores them together. With audio enabled, proposals can also split, join, add, tie, move or retime notes within one or two complete staff spans. Review the before and after readings. Stage linked changes together. Local validation rejects overlaps, broken ties, damaged lyrics, protected notes and edits that do not fill the selected interval. The model can misinterpret a performance. The original transcription, stem separation and numerical score all use local processing.

## 6. Record editorial decisions

Use **Filter findings** to narrow by category and severity. Weights 1, 2 and 3 correspond to low, medium and high. Filtering leaves the score unchanged. Open a finding to seek to the beat, highlight the corresponding spectrogram interval and see the reasoning, suggested fix and source.

**Accept as stylistic choice** excludes that finding while its musical evidence matches. **Ignore for this project** excludes every occurrence of that rule in this project. Restore choices in Findings or use Undo. The score and editorial report count only open findings, so a higher number can reflect your judgments as well as corrections. **Editorial report → Save report** saves a local text summary with totals and up to eight prioritized issues and citations.

| New prompt | Scope |
| --- | --- |
| [Fux, first species, fig. 10](https://playablebook.com/fux-counterpoint/sections/02-first-species-counterpoint-note-against-note/) | Check a sung augmented fourth between adjacent attacks without a rest. |
| [Gasparini, Stillings translation, p. 49](https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf#page=63) | Listen for a figured ninth resolving to the octave over a stationary bass. |
| [Heinichen, pp. 142–143, note c](https://essaysonmusic.com/heinichens-general-bass-sixth-chords/) | Inspect a chromatically raised major third doubled in a four-part root-position triad. |

## 7. Prepare a performance score

Enter supplied text in **Edit bar → Lyrics**, one syllable per pitched soprano note. Tab moves to the next field. Leave continuation notes blank. Scora pins edited notes. The score may shorten long syllables on screen. The editor and engraved exports retain the full text.

**Export → Page layout & PDF** offers A4, US Letter and A3 paper, a staff size of 12–24 points, automatic or fixed bars per system and optional extra breaks. Enter the numbers of bars after which a new system should begin. With a fixed interval, additional breaks do not restart the interval. Save the layout before using the direct LilyPond or MusicXML menu items. **Preview PDF** renders the draft locally. **Save PDF** saves exactly that preview. Reduce bars per system or staff size if densely ornamented music is crowded.

LilyPond groups short notes by beat, splits vocal beaming at new syllables, spaces the figure lane under the bass and includes the keyboard when requested. MusicXML 4.0 conveys page and staff dimensions, new systems, instrument mappings, accidental changes, beam levels, ornaments, slurs, lyrics, stacked figures and keyboard ties. Importers can reinterpret spacing and continuo conventions, so proofread the destination score.

On Apple Silicon, setup installs a private [LilyPond 2.26.0](https://lilypond.org/) build if needed. Set `SCORA_NO_PDF=1` to skip the download. On other platforms install LilyPond on the application path to enable PDF preview. Source and MusicXML exports work without a compiler.

## How evaluation works

Open the information icon next to **Evaluation** for the tests and weights, or expand a finding for its bar, beat, pitches, recommendation and source. The rules apply narrow interpretations of the treatises. Review ornamental dissonance, intentional doubling, incomplete accompaniment and local changes of key by ear.

| Evidence | Interpretation in Scora |
| --- | --- |
| Fux, *Gradus ad Parnassum* (1725), [first species](https://playablebook.com/fux-counterpoint/sections/02-first-species-counterpoint-note-against-note/) | Check moving pairs for successive perfect fifths, unisons and octaves. |
| Fux, [second species](https://playablebook.com/fux-counterpoint/sections/03-second-species-counterpoint-two-notes-against-one/) and [fourth species](https://playablebook.com/fux-counterpoint/sections/05-fourth-species-counterpoint-syncopation-and-suspensions/) | Screen accented bass-relative dissonances with exceptions for passing motion and prepared resolutions. |
| Gasparini, *L’armonico pratico al cimbalo* (1708), [chapter II](https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf#page=31) | Compare explicit figures with written intervals, preserving the key and accidentals. A keyboard-only interval can explain a mismatch. |
| Gasparini, [example 95](https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf#page=72) and [chapter VI, example 61](https://www.petruccilibrary.us/files/imglnks/music_files/PMLUS04667-Gasparini_-_tr_Stillings_-_The_Practical_Harmonist_at_the_Harpsichord.pdf#page=55) | Inspect seventh resolutions and the major third before candidate simple cadences by leap. |
| Heinichen, *Der General-Bass in der Composition* (1728), [p. 742, special rule 3 in translation](https://essaysonmusic.com/heinichens-general-bass-sixth-chords/) | Check for a sixth above an unfigured leading bass note ascending to the global tonic. |

The score is a review aid. For each available category, subtract `round(96 × sum of weights / max(8, bars))` from 100, with a floor of zero. The overall result averages the available categories after editorial choices. Missing evidence can yield a dash. The formula is a modern design choice. A high score does not establish similarity to the recorded performance.

Add a rule to [server/rules.py](server/rules.py) with `@check(category, author, work, locator, url, procedure, weight)`. Its function receives the validated project and an ordered collection of simultaneous pitch slices. Yield `finding(slice, title, voice_indices, detail, advice)` for each review. Use an existing category or also update the metric availability logic. Add both a flagged case and a counterexample to [tests/test_scora.py](tests/test_scora.py).

## Baroque boundaries and verification

- The audio pipeline uses FFmpeg, CPU ONNX inference and a metered grid with adjustable beat and note timing. Demucs separates the vocal from the ensemble. The violin and bass decoder combines Basic Pitch activity with a joint fit of overlapping harmonic templates and melodic continuity. Time-frequency masks of the ensemble yield the two additional violin audition files. The four written parts remain a reduction of the texture. Additional strings can bleed into these lines. The spectrogram always represents the reference mix. The colored pitch guides follow the score and nearby spectral peaks.
- The initial grid assumes one key, meter and nominal tempo. Supported meters are 2/4, 3/4, 4/4 and 6/8. Use separate projects for changes of meter or key signature. Pickup padding, eighth-note triplet groups and ties across bars can be edited. Automatic transcription still starts on a regular subdivision grid and free recitative or dense polyphony needs editorial review. There are four monophonic written lines plus a chordal keyboard realization. The model cannot establish the historical continuo realization from audio alone.
- Use `npm test` for interval, rule, model, export and persistence tests. Run `npm run test:ui` with Chrome installed for a temporary isolated project, workflow tests, model reimport and a simulated YouTube player contract. Both suites simulate GPT review responses and consume no ChatGPT allowance. When Chrome is unavailable, install Playwright Chromium and set `PW_CHANNEL=chromium`. The network video path depends on the individual video and browser environment. The PDF integration test runs when LilyPond is installed.


### Verification by feature

| Feature | Backend tests | Browser coverage under `tests/` |
| --- | --- | --- |
| String estimates, confidence and pins | `test_separation.py`, `test_assignment.py` | `workflow.mjs`, `assignment.mjs` |
| Timing, player and chart | `test_alignment.py` | `timing.mjs`, `sync.mjs`, `chart.mjs` |
| Ornaments and expressive timing | `test_ornaments.py` | `expression.mjs` |
| Continuo | `test_continuo.py`, `test_texture.py`, `test_continuo_export.py` | `continuo.mjs` |
| Model review | `test_ultra.py` | `ultra.mjs`, `review_range.mjs` |
| Evaluation and reports | `test_historical.py`, `test_editorial.py` | `region.mjs`, `editorial.mjs`, `report.mjs` |
| Engraving and print | `test_engraving.py`, `test_preview.py` | `lyrics.mjs`, `print.mjs` |

## Ensemble studio

1. **Flexible scores** · Select **Ensembles** in the header. Create a score, open ensemble JSON or choose **Copy current aria**. The version 2 editor handles up to 64 ordered tracks with independent voices, simultaneous notes, transposing instruments, cents, percussion and string positions. Times in notes are quarter units. Measure boundaries are recording seconds. Gaps are rests. Save before leaving and use JSON to transfer a score. MIDI, MusicXML and LilyPond represent different subsets of the data. The copy includes the four written lines and original recording. Use the Baroque studio to retain the full continuo, historical apparatus, beat mapping, slurs and ornament detail. Original projects and rehearsal copies use separate stores.
2. **Profiles and review** · Choose a starting instrumentation for general writing, a solo line, piano, chamber, SATB, Renaissance, Romantic, pop, rock, jazz, folk, electronic or orchestra. The original Baroque studio remains available from the library. In **Review**, change the analytical profile without rewriting the parts. Filter findings and accept individual choices. Compare an independently verified ensemble JSON in the same bar and staff order for exact written-note F1. Audio agreement measures support in the spectrum and cannot establish performer identity. Style and notation use advisory rules, with an explanation and proposed fix per finding. A missing measurement stays blank.
3. **Rhythm and harmony** · Select **Rhythm** to set meter, key, tempo, swing, sections and chord symbols. Apply changes to one bar or a range. Meter reductions reject material that would be cut off. Recording anchors stay fixed, while blank scores retime later bars. Quantization can move attacks and releases partway toward the grid. Unlock a note first to include it. Tied notes are protected. Chord inference uses observed pitches, including inversions, and skips percussion. Check any inferred chord before printing. A note's tuplet count describes its grouping. Set its actual start and length in quarter units.
4. **Transcribe a recording** · In **Ensembles**, select a recording profile and local audio, then check key, meter, first downbeat, tuning and quantization. Leave tempo empty to estimate it. The local engine accepts up to 30 minutes and 1 GiB per import. Solo combines pitch evidence and periodicity. Piano groups overlapping attacks into hands according to reach and recent register. Inspect low-confidence assignments in the synchronized score. A possible pedal is a listening cue. Set a piano note’s technique to `pedal` to send a sustain controller on both hands for the written span. The score stores concert pitches and displays written transpositions.
5. **Small ensembles** · Choose chamber, SATB, Renaissance or Romantic for local multi-part transcription. Scora matches simultaneous attacks to staves using pitch range, active notes, stereo location, register and timbre. It can miss unisons and string crossings. The vocal profiles check for a fresh amplitude change before splitting sustained vowels. In **Assist**, step through unpinned estimates below 65% and audition them. Optional GPT-6.3 Astra Ultra review sends the selected bar’s audio and compact note and instrument data through your own signed-in Codex. Titles, lyrics and paths are omitted. Preview changes and apply only the ones you want, then undo or save. Model responses cannot write a score directly.
6. **Band sessions** · The pop, rock, jazz, folk and electronic profiles add role-specific lead, bass, keyboard and guitar estimates. Kit detection handles kick, snare and closed hi-hat. Simultaneous snare and hat hits can merge. The optional [four-stem Demucs model](https://huggingface.co/StemSplitio/htdemucs-onnx) provides drums, bass, other and vocals. Switch listening sources above the spectrum. The spectrum always represents the mix. Instrument names outside those four sources are estimates. Confirm string and fret suggestions by ear. Select **Rhythm** to review harmonic labels or set swing. Use a straight playback grid if swing is already written as delayed onsets.
7. **Score playback** · Press **Play score** to follow the transcription. Loop one bar or solo the selected staff. Switching to the recording stops the synthesized score. Playback follows bar boundaries, swing, offsets, ties and marked piano pedal. The built-in instruments are synthesized approximations. For your own sounds open **Parts → Sample library**. Load isolated A440 notes, specifying their MIDI root. Local browser storage holds up to 32 samples of up to 20 seconds and 8 MiB each. Staves with the same family and program share the nearest sample within one octave. Drum keys require an exact match. Other notes use the built-in synth. Samples play once and can finish before a long note ends. They stay at this browser address and are excluded from exports and model requests.
8. **Orchestral parts** · Choose **Orchestra** under **Recording profile** and select the players in the mix. A section button narrows the roster. The mixed recording mode estimates parts from register, timbre, attack, sustain and stereo evidence. Listen for missing doublings and swapped players. Use **Notes → Double this note on** to add a locked unison at sounding pitch, or change the staff to reassign it. This copies one note, without its lyric, playing technique, fingering or outgoing tie. Use **Export** for the whole score, selected staff or its section. Transposed parts use written pitch in MusicXML and sounding pitch in MIDI.

### When individual orchestral recordings are available

Choose the mix for the common timeline. Enable **Use separate recordings for every selected part**, then assign each file. Use the same start, initial silence and end as the mix, within 80 ms of its duration. Scora checks length and cannot detect a shifted take of identical length. The import limit is 1 GiB total. Each part is analyzed separately, which can preserve unison doublings and chords. Switch listening sources to verify individual tracks against the mix. Scora does not produce independent orchestral stems from a stereo mix.

### Testing the ensemble workflow

Run `npm run test:ui` for the Baroque workflow and the ensemble editor, synthesis, private sample mapping, staff selection, exports, undo and recording comparisons. Run `.venv/bin/python -m pytest -q tests analysis/accuracy` for backend and benchmark tests. The [benchmark guide](analysis/accuracy/genres/README.md) explains the reference material, eight release snapshots and remaining sources of error. A real performance needs an independent reference for an accuracy claim.

## From a single mix to a score

1. **Check accuracy independently** · The [ensemble validation guide](analysis/accuracy/ENSEMBLE_CORPUS.md) explains how to freeze performance-specific references and test local recordings. Keep individual recordings and reference scores out of automatic inference. The [release benchmarks](analysis/accuracy/mixes/README.md) report controlled tests separately from the Baroque study. These tests include an independent stereo generator, a mono fold-down, a second instrument bank, timing estimated from the waveform and a labeled-track control. No concert recording is included.
2. **Check the clock** · New imports retain a local original-rate stereo FLAC, a compact analysis mix and unquantized detections. Select the stereo master in the recording source menu. Automatic tuning estimates A4 within a semitone of 440. Enter a known historical pitch such as 415 Hz directly. If the tempo is ambiguous, give a later bar number and its starting time. In **Rhythm**, compare possible clocks and rebuild the notation from the saved attacks. Regridding protects hand edits. Do it before correcting notes. The beat map also drives the spectrogram, playback and MIDI timing.
3. **Instrument evidence** · On orchestral imports, **Learned** combines partials, transients and changes over a note with short-term instrument activity. Inspect a selected note’s alternative assignments. Click a different staff to pin it, and use Undo to compare. Support is relative evidence. Two violin staves can share the same sound. **Classic** keeps the earlier assignment costs. The included compact model was trained on 7,168 independent synthetic calibration examples. It correctly classified 69.6% of 896 separately generated targets in that domain. This is a classification test with known pitch and timing, separate from transcription. Reproduce with `.venv/bin/python -m analysis.accuracy.train_instruments --output /tmp/candidate.npz`. Add `--manifest /path/to/manifest.json` for locally authorized, verified orchestral training performances using the standard part IDs. Only the train split is used. Set `SCORA_INSTRUMENT_MODEL` to the candidate path to compare it before deployment.
4. **Follow independent parts** · Select up to four desks per orchestral instrument plus optional voice and kit. Each receives a separate staff. Learned mode follows connected lines across attack groups. **Follow all phrases** considers competing assignments even in sparse passages. Check suggested unisons carefully. Scora looks for independent motion of partials across stereo channels or sustained, slightly detuned pairs of harmonics with melodic evidence in mono. Identical unisons remain ambiguous. Corrections, including **Double this note on**, are under editorial control.
5. **Listen by section** · For a single orchestral recording choose **Mix with listening tracks**. Use the recording source menu to hear estimated strings, woodwinds, brass, percussion, voices where present or the residual. The local separator shares overlapping harmonics using timing, stereo cues and the competing staff estimates. **Mix + section estimates** retranscribes the families and checks proposed changes against the mix. **Estimated sections only** is experimental. Leakage, lost notes and shifted attacks are possible. **Mix only** saves processing time and disk space.
