"""Suggest one feasible guitar or bass position per simultaneous attack."""

from itertools import groupby

import numpy as np
from scipy.optimize import linear_sum_assignment


def positions(bars, tracks):
    for t in tracks:
        if not t.strings:
            continue
        active = {}
        ties = {}
        center = 4.0
        elapsed = 0
        for bar in bars:
            notes = sorted((n for n in bar.notes if n.track == t.id), key=lambda n: n.start)
            for when, events in groupby(notes, key=lambda n: n.start):
                at = elapsed + when
                group = list(events)
                strings = [i for i in range(len(t.strings)) if active.get(i, 0) <= at + 1e-7]
                costs = np.full((len(group), len(strings) + len(group)), 1000.0)
                for k, n in enumerate(group):
                    tie = ties.get((n.pitch, round(at, 6)))
                    for j, i in enumerate(strings):
                        fret = n.pitch - t.strings[i]
                        if 0 <= fret <= 24 and (tie is None or i == tie):
                            costs[k, j] = abs(fret - center) * 0.7 + fret * 0.16 if fret else 0.65
                frets = []
                for k, j in zip(*linear_sum_assignment(costs)):
                    if costs[k, j] >= 1000:
                        continue
                    n = group[k]
                    i = strings[j]
                    active[i] = at + n.duration
                    n.string = i + 1
                    n.fret = n.pitch - t.strings[i]
                    if n.tie:
                        ties[(n.pitch, round(active[i], 6))] = i
                    if n.fret:
                        frets.append(n.fret)
                if frets:
                    center = float(np.median(frets))
            elapsed += bar.quarters
