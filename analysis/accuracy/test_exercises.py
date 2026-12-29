import numpy as np
import pytest

from analysis.accuracy.exercises import SR, render


@pytest.mark.parametrize("seed,tuning", list(enumerate((392.0, 415.0, 430.0, 440.0))))
def test_rendered_audio_and_labels(seed, tuning):
    mix, voice, targets, attacks, edges, hz = render(seed)
    assert hz == tuning
    assert mix.dtype == voice.dtype == np.float32
    assert mix.shape == voice.shape == (round(edges[-1] * SR),)
    assert np.isfinite(mix).all() and np.max(np.abs(mix)) < 1
    assert np.std(voice) > 0.01 and np.std(mix - voice) > 0.01
    assert edges.shape == (49,) and edges[0] == 0 and np.all(np.diff(edges) > 0)
    np.testing.assert_allclose(edges * SR, np.rint(edges * SR), atol=1e-6)
    assert attacks.shape == targets.shape == (48, 4)
    assert np.all((attacks == 0) | (attacks == targets))
    changed = np.diff(targets, axis=0, prepend=0) != 0
    np.testing.assert_equal(attacks[changed], targets[changed])
    assert (targets[:, 0] == 0).any()
    assert ((targets[1:] == targets[:-1]) & (attacks[1:] > 0)).any()
    _, a, b, _ = targets.T
    assert ((a == b) & (a > 0)).any() and ((a < b) & (a > 0)).any()
    assert np.all((a == 0) | (a >= 55)) and np.all((b == 0) | (b >= 55))


def test_seed_is_local_and_reproducible():
    first = render(35)
    assert not np.array_equal(first[2], render(39)[2])
    for x, y in zip(first, render(35), strict=True):
        np.testing.assert_equal(x, y)
