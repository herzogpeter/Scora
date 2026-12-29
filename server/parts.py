"""Joint decoding of two violin lines from imperfect ensemble observations."""

import numpy as np


def _observations(inst, voice, evidence, outer, ons, pan, other):
    # Harmonic support can rescue a quiet line, but not introduce a pitch
    # unsupported by the neural model.
    fused = inst.astype(float, copy=True)
    if evidence is not None:
        fused = np.where(inst > 0.045, 0.81 * inst + 0.33 * np.sqrt(np.clip(evidence * 1.65, 0, 1)), 0)
    if voice is not None:
        fused *= 1 - np.clip(0.8 * (voice - 0.22), 0, 0.4)
    if other is not None:
        fused *= 1 - np.clip(other, 0, 1)
    for k, (soprano, _, _, bass) in enumerate(outer):
        fused[k, : max(55, (bass or 0) + 1) - 21] = 0
        fused[k, 94 - 20 :] = 0
        if soprano:
            i = soprano - 21
            # Repeated neural activation in both stems alone is consistent
            # with vocal leakage. Require an independent accompaniment fit.
            # Prefer two distinct instrumental pitches when both are
            # credible. A separated stereo image can overrule this prior.
            lateral = pan is not None and abs(pan[k, i]) > 0.3
            rivals = np.count_nonzero(fused[k] > 0.195) - int(fused[k, i] > 0.195)
            if not (
                (lateral or rivals < 2)
                and voice is not None
                and evidence is not None
                and evidence[k, i] >= 0.35
                and inst[k, i] >= 0.48
                and (inst[k, i] >= 0.70 or (ons is not None and ons[k, i] > 0.45) or lateral)
            ):
                fused[k, i] = 0
    return [
        sorted((int(i) + 21 for i in np.flatnonzero(row > 0.195)), key=lambda n: -row[n - 21])[:6]
        for row in fused
    ], fused


def _join(notes, k, pitch):
    """Only infer a shared pitch inside two closely converging lines."""
    for direction in (-1, 1):
        j = k + direction
        while 0 <= j < len(notes) and notes[j] == [pitch] and abs(j - k) < 3:
            j += direction
        if not 0 <= j < len(notes) or len(notes[j]) < 2:
            return False
        a, b = notes[j][:2]
        if not min(a, b) < pitch < max(a, b) or max(abs(a - pitch), abs(b - pitch)) > 4:
            return False
    return True


def violins(inst, voice, evidence, outer, ons=None, pan=None, other=None, learned=None):
    """Decode bounded pairs, keeping motion and stereo cues along each winning path.

    Inputs contain slots by 88 pitches starting at MIDI 21. Optional pan is
    signed (+1 right), other is a probability of a non-string source.
    This is a heuristic identity estimate, especially for mono unisons.
    """
    notes, support = _observations(inst, voice, evidence, outer, ons, pan, other)
    history = []
    prev = np.zeros((1, 2), dtype=int)
    velocity = balance = np.zeros((1, 2))
    score = np.zeros(1)
    for k, row in enumerate(notes):
        options = row + [0]
        pairs = [(a, b) for a in options for b in options if a != b or not a]
        shared = len(row) == 1 and support[k, row[0] - 21] > 0.42 and _join(notes, k, row[0])
        if shared:
            pairs.append((row[0], row[0]))
        current = np.asarray(pairs)
        idx = np.maximum(0, current - 21)
        active = current != 0
        # Staff-specific tessitura is an informative prior for both duets
        # and solo entries, especially on centered recordings.
        reward = 0.92 * support[k, idx] - 0.11 - 0.014 * abs(current - [72, 64])
        reward += 0.005 * (current - 65)
        if ons is not None:
            reward += 0.05 * ons[k, idx]
        if learned is not None:
            # Bound the learned prior. Genuine pitch evidence and continuity
            # can still override it on unseen timbres and crossed voices.
            reward += 0.18 * (learned[k, idx, [1, 2]] - 0.30)
        emission = (reward * active).sum(axis=1)
        if shared:
            # Count the observed pitch once, with a modest convergence bonus.
            emission[-1] = reward[-1, 0] + 0.05
        crossed = active.all(axis=1) & (current[:, 0] < current[:, 1])

        # Cost matrix indexed by prior pair, proposed pair, and violin.
        delta = current[None, :, :] - prev[:, None, :]
        moving = (prev[:, None, :] != 0) & active
        cost = np.where(
            moving, 0.029 * np.minimum(15, abs(delta)) + 0.045 * (delta != 0), 0.13 * (delta != 0)
        )
        # Mono demands positive evidence before overriding normal part
        # order: both approaching motions should continue through the join.
        ordered = (prev[:, 0] >= prev[:, 1]) | (prev[:, 0] == 0)
        entering = ordered[:, None] & crossed
        approach = (velocity[:, 0] < 0) & (velocity[:, 1] > 0) & ((prev[:, 0] - prev[:, 1]) <= 5)
        straight = (
            (abs(delta - velocity[:, None, :]) <= 1).all(axis=2)
            & (delta[:, :, 0] < 0)
            & (delta[:, :, 1] > 0)
        )
        crossing = approach[:, None] & straight
        if pan is not None:
            stereo = pan[k, idx]
            # A shared pitch has a blended pan. Carry the two previous
            # positions across it rather than resetting both to the center.
            stereo_cost = np.maximum(0, abs(stereo - balance[:, None, :]) - 0.09)
            if shared:
                stereo_cost[:, -1, :] = 0
            cost += 0.40 * stereo_cost * moving
        values = score[:, None] - cost.sum(axis=2)
        values -= 0.46 * entering
        values += 0.95 * (entering & crossing)
        values -= 0.09 * crossed
        values += 0.25 * (~ordered[:, None] & crossed & straight)
        source = values.argmax(axis=0)
        score = values.max(axis=0) + emission
        velocity = np.where(active & (prev[source] != 0), current - prev[source], 0)
        if pan is not None:
            balance = np.where((current[:, 0] == current[:, 1])[:, None], balance[source], stereo)
        history.append((pairs, source))
        prev = current
    best = int(score.argmax())
    path = []
    for pairs, source in reversed(history):
        a, b = pairs[best]
        path.append((a or None, b or None))
        best = int(source[best])
    return path[::-1]
