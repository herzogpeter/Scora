import numpy as np

from analysis.accuracy.genre_cases import CLOCK, PROBES, fixture
from analysis.accuracy.train_instruments import synthetic
from server import instruments, recognition


def test_bundled_color_model_recognizes_training_domain_out_of_sample():
    x, y = zip(*synthetic(12, np.random.default_rng(70011)))
    probs = instruments.infer(np.asarray(x), instruments.weights(instruments.WEIGHTS))
    assert np.allclose(probs.sum(axis=1), 1)
    assert np.mean(probs.argmax(1) == np.array(y)) > 0.45


def test_composite_exposes_choices_and_classic_remains_available():
    y, _ = fixture(PROBES["orchestra"])

    def options(model):
        score = recognition.decode(y, "orchestra", instrument_model=model, **CLOCK)
        return [n.alternatives for b in score.bars for n in b.notes if n.alternatives]

    assert not options("classic")
    choices = options("learned")
    assert choices and any(len(items) > 1 for items in choices)
    assert all(0 <= item.support <= 1 for items in choices for item in items)
    assert all(items[0].support >= items[-1].support for items in choices)
