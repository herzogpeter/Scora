"""Transparent editorial prompts for v2 ensembles. These are Scora's own checks.

Never treat a genre heuristic as evidence that a performance has a wrong note.
The historical sources and Baroque rubric remain in rules.py.
"""

from collections import defaultdict
from hashlib import blake2s
from itertools import combinations
from re import fullmatch

from .ensemble import EnsembleScore

WEIGHTS = {"high": 3, "medium": 2, "low": 1}
SCORING = (
    "Count the strongest open finding per checked staff and bar. Low costs 1 point, "
    "medium 2 and high 3. Subtract the total from three times the number of checked "
    "staff-bars, then express the remainder as a percentage. Accepted choices cost "
    "nothing. No score appears without an applicable check. This is an editorial "
    "rubric and cannot establish transcription accuracy."
)


def _pc(name):
    natural = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    return (natural[name[0]] + {"": 0, "#": 1, "b": -1}[name[1:]]) % 12


class _Review:
    def __init__(self, score):
        self.profile = score.profile
        self.tracks = {t.id: t for t in score.tracks}
        self.findings = []
        self.seen = set()
        self.checked = {"style": set(), "notation": set()}

    def check(self, i, track, category="style"):
        self.checked[category].add((i, track))

    def flag(self, i, n, severity, title, reason, fix, category="style"):
        self.check(i, n.track, category)
        # An unrelated insertion must not invalidate an editorial disposition.
        evidence = (
            self.profile,
            category,
            i,
            n.track,
            n.id,
            n.start,
            n.duration,
            n.pitch,
            n.cents,
            title,
            reason,
        )
        key = blake2s(repr(evidence).encode(), digest_size=12).hexdigest()
        if key in self.seen:
            return
        self.seen.add(key)
        self.findings.append(
            dict(
                id=key,
                bar=i,
                track=n.track,
                note=n.id,
                severity=severity,
                category=category,
                title=title,
                reason=reason,
                fix=fix,
                source=f"Scora editorial checks · {self.profile if category == 'style' else 'notation'} · {title}",
            )
        )

    def notation(self, i, bar, following):
        def address(n, start):
            return n.track, n.voice, n.pitch, n.cents, round(start, 6)

        attacks = {address(n, n.start) for n in bar.notes}
        next_bar = {address(n, n.start) for n in following.notes} if following else set()
        seen = set()
        for n in bar.notes:
            track = self.tracks[n.track]
            self.check(i, n.track, "notation")
            identity = address(n, n.start)
            if identity in seen:
                self.flag(
                    i,
                    n,
                    "medium",
                    "Duplicate written attack",
                    f"{track.name} voice {n.voice} repeats the same pitch at the same position.",
                    "Remove a duplicate or place an intentional unison in a separate voice.",
                    "notation",
                )
            seen.add(identity)
            if n.tie:
                end = n.start + n.duration
                continuation = (
                    address(n, 0) in next_bar
                    if abs(end - bar.quarters) < 1e-6
                    else address(n, end) in attacks
                )
                if not continuation:
                    self.flag(
                        i,
                        n,
                        "high",
                        "Tie without continuation",
                        "No matching pitch, tuning and voice begins at the end of this note.",
                        "Remove the tie or add its continuation.",
                        "notation",
                    )
            if n.offset >= n.duration:
                self.flag(
                    i,
                    n,
                    "high",
                    "Attack past release",
                    "The performed onset reaches or passes the written note end.",
                    "Reduce the onset offset or lengthen the note.",
                    "notation",
                )
            if track.clef == "tab" and not n.string:
                self.flag(
                    i,
                    n,
                    "medium",
                    "Missing string position",
                    "The tablature pitch has no assigned string or fret.",
                    "Choose a playable string and fret for the sounding pitch.",
                    "notation",
                )
            if track.low or track.high < 127:
                self.check(i, n.track)
                if not track.low <= n.pitch <= track.high:
                    self.flag(
                        i,
                        n,
                        "high",
                        "Outside configured range",
                        f"{track.name} uses sounding MIDI {n.pitch}. Its selected range is {track.low}–{track.high}.",
                        "Check the octave, part assignment or instrument range.",
                    )

    def line(self, i, track, notes):
        family = track.family
        profile = self.profile
        by_time = defaultdict(list)
        for n in notes:
            by_time[round(n.start, 6)].append(n)

        if profile == "solo" and family not in {"drums", "piano", "guitar", "synth"}:
            for a, b in zip(notes, notes[1:]):
                if a.voice != b.voice or abs(a.start + a.duration - b.start) > 1e-5:
                    continue
                self.check(i, track.id)
                if abs(a.pitch - b.pitch) > 12:
                    self.flag(
                        i,
                        b,
                        "low",
                        "Wide solo leap",
                        f"The line jumps {abs(a.pitch - b.pitch)} semitones with no written rest.",
                        "Listen for a missed octave or retain the expressive leap.",
                    )

        if profile in {"folk", "rock", "pop", "jazz", "solo"} and track.strings:
            release = {}
            for n in notes:
                if n.string is None:
                    continue
                self.check(i, n.track)
                if release.get(n.string, 0) > n.start + 1e-6:
                    self.flag(
                        i,
                        n,
                        "high",
                        "String already occupied",
                        f"String {n.string} has another note still ringing at this attack.",
                        "Shorten the first note or change the string assignment.",
                    )
                release[n.string] = max(release.get(n.string, 0), n.start + n.duration)

        if profile == "electronic" and family == "drums":
            previous = {}
            for n in notes:
                t = n.start + n.offset
                if n.pitch in previous:
                    self.check(i, n.track)
                    gap = abs(t - previous[n.pitch])
                    if 0 < gap < 1 / 32:
                        self.flag(
                            i,
                            n,
                            "low",
                            "Very close drum triggers",
                            f"The same kit pitch retriggers after {gap:.3f} quarter notes.",
                            "Check for duplicate triggers or keep a deliberate flam.",
                        )
                previous[n.pitch] = t

        for chord in by_time.values():
            if len(chord) < 2:
                continue
            lowest = min(chord, key=lambda n: n.pitch)
            highest = max(chord, key=lambda n: n.pitch)
            span = highest.pitch - lowest.pitch
            if profile in {"chamber", "orchestra"} and family == "strings":
                self.check(i, track.id)
                strings = len(track.strings) or 4
                pitches = len({n.pitch for n in chord})
                if pitches > strings and len({n.voice for n in chord}) == 1:
                    self.flag(
                        i,
                        highest,
                        "medium",
                        "Check string division",
                        f"{track.name} sounds {pitches} simultaneous pitches in one voice. "
                        f"The working limit is {strings} strings.",
                        "Check for a merged part, divide the line or retain an intentional section chord.",
                    )
            if profile in {"piano", "romantic"} and family == "piano":
                self.check(i, track.id)
                if span > 12 and not any(
                    n.technique.lower() in {"roll", "rolled", "arpeggio", "arpeggiate"} for n in chord
                ):
                    self.flag(
                        i,
                        highest,
                        "medium",
                        "Wide keyboard span",
                        f"A simultaneous attack covers {span} semitones on {track.name}.",
                        "Check hand distribution or mark the chord as rolled if spread.",
                    )
            if (
                profile in {"chamber", "orchestra", "solo"}
                and family in {"woodwind", "brass"}
                or profile in {"satb", "renaissance", "solo"}
                and family == "voice"
            ):
                self.check(i, track.id)
                if span and len({n.voice for n in chord}) == 1:
                    self.flag(
                        i,
                        highest,
                        "medium",
                        "Multiple pitches on one line",
                        f"One voice in {track.name} has {len(chord)} simultaneous notes.",
                        "Check the part assignment or keep a deliberate division or extended technique.",
                    )

    def voices(self, i, bar):
        # Compare simultaneous attacks in independent, single-note lines. Do
        # not infer a parallel from a suspension or from ambiguous chord voices.
        by_time = defaultdict(lambda: defaultdict(list))
        for note in bar.notes:
            if self.tracks[note.track].family == "voice":
                by_time[round(note.start, 6)][note.track].append(note)
        prev = {}
        for t, voices in sorted(by_time.items()):
            current = {track: notes[0] for track, notes in voices.items() if len(notes) == 1}
            for (x, a), (y, b) in combinations(current.items(), 2):
                if x not in prev or y not in prev:
                    continue
                u, v = prev[x], prev[y]
                if (
                    any(abs(n.start + n.duration - t) > 1e-5 or n.cents for n in (u, v))
                    or a.cents
                    or b.cents
                ):
                    continue
                self.check(i, x)
                self.check(i, y)
                distance = abs(a.pitch - b.pitch) % 12
                if (
                    distance in (0, 7)
                    and abs(u.pitch - v.pitch) % 12 == distance
                    and (a.pitch - u.pitch) * (b.pitch - v.pitch) > 0
                ):
                    self.flag(
                        i,
                        a,
                        "medium",
                        "Parallel perfect intervals",
                        f"{self.tracks[x].name} and {self.tracks[y].name} move together through consecutive "
                        + ("fifths." if distance else "octaves or unisons."),
                        "Check for an unintended doubled line or retain a deliberate doubling.",
                    )
            prev = current

    def harmony(self, i, bar):
        for symbol in bar.chords:
            pitched = [
                n
                for n in bar.notes
                if self.tracks[n.track].family != "drums"
                and n.start <= symbol.start + 1e-6 < n.start + n.duration
                and not n.cents
            ]
            if not pitched:
                continue
            slash = fullmatch(r"[^/]+/([A-G][#b]?)", symbol.symbol)
            bass = [n for n in pitched if self.tracks[n.track].family == "bass"]
            if slash and bass:
                n = min(bass, key=lambda x: x.pitch)
                self.check(i, n.track)
                if _pc(slash[1]) != n.pitch % 12:
                    self.flag(
                        i,
                        n,
                        "medium",
                        "Slash bass mismatch",
                        f"The bass at {symbol.symbol} does not sound the indicated {slash[1]}.",
                        "Check the inversion, bass anticipation or a passing tone.",
                    )
            if self.profile != "jazz" or len({n.pitch % 12 for n in pitched}) < 3:
                continue
            seventh = fullmatch(r"([A-G][#b]?)(m7|maj7|7)", symbol.symbol)
            if not seventh:
                continue
            intervals = {(n.pitch - _pc(seventh[1])) % 12 for n in pitched}
            guides = {"7": {4, 10}, "m7": {3, 10}, "maj7": {4, 11}}[seventh[2]]
            n = max(pitched, key=lambda x: x.pitch)
            self.check(i, n.track)
            if not guides.intersection(intervals):
                self.flag(
                    i,
                    n,
                    "low",
                    "Check guide tones",
                    f"No sounding third or seventh of {symbol.symbol} appears at the chord change.",
                    "Check the symbol against the comping part or retain an intentional substitution.",
                )

    def result(self, accepted):
        accepted = set(accepted)
        result = {"findings": self.findings, "scoring": SCORING, "coverage": {}}
        for category, checked in self.checked.items():
            cost = defaultdict(int)
            for f in self.findings:
                if f["category"] == category and f["id"] not in accepted:
                    address = f["bar"], f["track"]
                    cost[address] = max(cost[address], WEIGHTS[f["severity"]])
            result["coverage"][category] = len(checked)
            result[category] = (
                round(100 * (1 - sum(cost.values()) / (3 * len(checked)))) if checked else None
            )
        return result


def assess(score: EnsembleScore) -> dict:
    r = _Review(score)
    for i, bar in enumerate(score.bars, 1):
        following = score.bars[i] if i < len(score.bars) else None
        r.notation(i, bar, following)
        parts = defaultdict(list)
        for n in sorted(bar.notes, key=lambda x: (x.start, x.track, x.voice, x.pitch, x.id)):
            parts[n.track].append(n)
        for track, notes in parts.items():
            r.line(i, r.tracks[track], notes)
        if score.profile in {"satb", "renaissance"}:
            r.voices(i, bar)
        if score.profile in {"pop", "rock", "jazz", "folk", "romantic"}:
            r.harmony(i, bar)
    return r.result(getattr(score, "accepted", []))
