import hashlib
import json
from pathlib import Path

import numpy as np

from analysis.accuracy.exercises import render
from analysis.accuracy.train import examples, fit, write
from server import learner


def test_training_inference_consistency(tmp_path):
    x, y = examples(render(911))
    assert x.shape[1] == 30 and y.shape == (len(x), 5)
    weights = fit(x, y, epochs=4)
    assert np.isfinite(learner.infer(x, weights)).all()
    file = tmp_path / "model.npz"
    write(file, weights)
    with np.load(file, allow_pickle=False) as d:
        loaded = [d[k] for k in ("mu", "scale", "w", "b", "u", "c")]
    np.testing.assert_allclose(learner.infer(x, weights), learner.infer(x, loaded))


def test_shipped_model_and_provenance():
    record = json.loads((Path(__file__).parent / "phases/training.json").read_text())
    assert record["sha256"] == hashlib.sha256(learner.WEIGHTS.read_bytes()).hexdigest()
    assert record["last_seed"] < record["validation_seeds"][0]
    m = np.zeros((8, 88))
    m[:, 48] = 0.7
    prob = learner.predict(m, None, m, None, m)
    assert prob.shape == (8, 88, 5) and np.all((0 <= prob) & (prob <= 1))
    assert not prob[:, 0].any() and np.all(prob[:, 48].sum(axis=1) > 0)
