from io import BytesIO

import mido
import numpy as np
import pytest
from pydantic import ValidationError

from server.alignment import align, edges_for
from server.exports import export_midi
from server.music import Project
from server.study import study


def test_rubato_clicks_and_silence():
    y = np.zeros(40000, dtype="float32")
    starts = [0, 2, 4]
    assert align(y, 10000, starts, 4)[0] == starts
    for t in [0.54, 1.04, 1.56, 2.06, 2.56, 3.03, 3.53]:
        y[round(t * 10000)] = 1
    starts, pulses = align(y, 10000, starts, 4)
    assert abs(starts[1] - 2.06) < 0.018
    grid = edges_for(starts, pulses, 8)
    assert abs(grid[2] - 0.54) < 0.018
    assert np.all(np.diff(grid) > 0)
    assert grid[-1] == 4


def test_beat_tempo_map_and_validation():
    p = study()
    p.bars[0].pulse = [0.28, 0.5, 0.74]
    f = mido.MidiFile(file=BytesIO(export_midi(p)))
    assert len([m for m in f.tracks[0] if m.type == "set_tempo"]) == 5
    assert abs(f.length - p.duration) < 0.001
    p.bars[0].pulse = [0.32, 0.3, 0.9]
    with pytest.raises(ValidationError):
        Project.model_validate(p.model_dump())
