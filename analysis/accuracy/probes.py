"""Synthetic single-tone and decoder tests for the accuracy assessment. No file writes."""

from io import BytesIO
from xml.etree.ElementTree import fromstring

import numpy as np
from mido import MidiFile

from server import audio
from server.exports import export_midi, musicxml
from server.music import Project, grid


def held_tone(cents):
    # One continuous test signal, no new attacks. Route it to the singing-voice input.
    sr = audio.SR
    t = np.arange(8 * sr) / sr
    hz = 440 * 2 ** (cents * np.sin(2 * np.pi * 5.6 * t) / 1200)
    waveform = (0.5 * np.sin(2 * np.pi * np.cumsum(hz) / sr) * np.minimum(1, t * 20)).astype("float32")
    vocal = audio.predict(waveform, 440, lambda *_: None, 0, 1)
    empty = (np.zeros_like(vocal[0]), np.zeros_like(vocal[1]), vocal[2])
    bars = audio.quantize(empty, vocal, 8, 8, 0.125, 1, "A major")
    p = Project(
        id="study",
        title="Signal test",
        key="A major",
        meter="2/4",
        tuning=440,
        bpm=120,
        bars=bars,
        duration=8,
        starts=list(range(9)),
    )
    root = fromstring(musicxml(p))
    mid = MidiFile(file=BytesIO(export_midi(p)))
    return dict(
        vibrato_cents=cents,
        rests_in_64_slots=sum(grid(b)[0].count("R") for b in bars),
        attacks=sum(m.type == "note_on" and m.velocity > 0 for m in mid.tracks[1]),
        tie_elements=len(root.findall(".//tie")),
    )


def bass_pair():
    candidates = np.zeros((1, 88))
    candidates[0, 36 - 21] = 0.20
    candidates[0, 48 - 21] = 0.46
    return audio.separate_parts(candidates, np.zeros_like(candidates))[0][3]


if __name__ == "__main__":
    for cents in (0, 90):
        print(held_tone(cents))
    print("Selected bass MIDI pitch when 36 scores 0.20 and 48 scores 0.46", bass_pair())
