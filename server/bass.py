"""Decode the *sounding* continuo line, without an editorial octave shift.

The neural and NNLS activations are relative evidence, not calibrated likelihoods.
Each slot has a silent state and one state per playable pitch. An unsupported
fundamental cannot be manufactured by dividing an upper pitch by two.
"""

import numpy as np

_PITCHES = np.arange(30, 61)
_COL = _PITCHES - 21


def _emissions(inst, spectrum, onset, vocal):
    direct = inst[:, _COL]
    # An independently traced singer cannot also win the same bass assignment.
    available = _PITCHES != vocal[:, None]
    attacks = onset[:, _COL] if onset is not None else np.zeros_like(direct)
    if spectrum is None:
        strength = direct
        valid = direct >= 0.12
    else:
        # NNLS has already allocated the shared partials. Treat remaining energy
        # at 2f as ambiguous: 3f distinguishes a lower harmonic series from the
        # series of its upper octave. Reward the pair only with direct support.
        fundamental = spectrum[:, _COL]
        pair = np.minimum(spectrum[:, _COL + 12], spectrum[:, _COL + 19])
        coherence = np.minimum(fundamental, pair)
        strength = 0.75 * direct + 0.29 * fundamental + 0.15 * coherence
        valid = (direct >= 0.12) | ((direct >= 0.055) & (fundamental >= 0.36))

    valid &= available
    # Once a lower candidate is independently convincing, an upper competitor
    # is more likely an inner voice. Do not reward arbitrary downward distance.
    floor = np.where(valid, np.clip((strength - 0.22) * 3, 0, 1), 0)
    lower = np.maximum.accumulate(floor, axis=1)
    penalty = np.zeros_like(strength)
    penalty[:, 4:] = 0.10 * lower[:, :-4]
    penalty[:, 12:] += 0.11 * floor[:, :-12]
    if spectrum is not None:
        # A strong lower fundamental also explains energy one octave above,
        # particularly when the upper octave lacks its own attack.
        lower_f0 = np.where(valid, fundamental, 0)
        penalty[:, 12:] += 0.14 * lower_f0[:, :-12] * (1 - attacks[:, 12:])
    # Modest overlap penalty for the shared violin/continuo register.
    register = 0.014 * np.maximum(0, _PITCHES - 51)
    score = strength - 0.20 + 0.15 * attacks - penalty - register
    return np.where(valid, score, -np.inf), attacks


def bass_line(inst, evidence=None, ons=None, vocal=None) -> list[int | None]:
    """Viterbi path from [slot, MIDI-21] activations and optional vocal MIDI."""
    inst = np.asarray(inst)
    if inst.ndim != 2 or inst.shape[1] != 88:
        raise ValueError("Expected a matrix of 88 instrument probabilities per slot.")
    for x in (evidence, ons):
        if x is not None and np.shape(x) != inst.shape:
            raise ValueError("Bass evidence and onsets must match the instrument matrix.")
    count = len(inst)
    singer = np.asarray(vocal if vocal is not None else np.zeros(count))
    if singer.shape != (count,):
        raise ValueError("Expected one vocal pitch or rest per slot.")
    if not count:
        return []
    states = len(_PITCHES) + 1
    rest = states - 1
    leaps = np.abs(_PITCHES[:, None] - _PITCHES)
    costs = np.full((states, states), 0.06, dtype=np.float32)
    costs[:-1, :-1] = 0.06 + 0.01 * np.minimum(leaps, 12) + 0.06 * (leaps == 12)
    np.fill_diagonal(costs, 0)
    previous = np.zeros(states, dtype=np.float32)
    trace = np.empty((count, states), np.uint8)
    columns = np.arange(states)
    # Bound scratch allocations for long takes. The path runs across blocks.
    for a in range(0, count, 512):

        def block(x):
            if x is None:
                return None
            return np.clip(np.asarray(x[a : a + 512], dtype=np.float32), 0, 1)

        scores, attacks = _emissions(block(inst), block(evidence), block(ons), singer[a : a + 512])
        for i, (score, attack) in enumerate(zip(scores, attacks), a):
            transition = costs.copy()
            # A fresh attack can justify an otherwise unlikely leap. Silence
            # remains reachable even when the previous line was very strong.
            transition[:, :-1] *= 1 - 0.88 * attack
            options = previous[:, None] - transition
            trace[i] = options.argmax(axis=0)
            previous = options[trace[i], columns]
            previous[:-1] += score
            previous -= previous.max()
    state = previous.argmax()
    line = [None] * count
    for i in reversed(range(count)):
        if state != rest:
            line[i] = int(_PITCHES[state])
        state = trace[i, state]
    return line
