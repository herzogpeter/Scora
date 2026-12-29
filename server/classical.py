"""Phrase context for acoustic quartets, vocal lines and bowed solo over piano."""

from dataclasses import replace

from . import keyboard, legato, lines, phrases


def articulations(hits, y, tuning):
    """Remove weak lead-in ghosts and distinguish sustained notes from fresh attacks."""
    following = {}
    retained = []
    for h in sorted(hits, key=lambda n: n.start, reverse=True):
        next_hit = following.get(h.pitch)
        if (
            next_hit
            and next_hit.confidence > h.confidence + 0.18
            and h.confidence < 0.55
            and abs(h.end - next_hit.start) < 0.026
            and h.end - h.start < 0.16
            and keyboard._strength(y, h.start, h.end, h.pitch, tuning) < 0.035
        ):
            continue
        following[h.pitch] = h
        retained.append(h)
    # Repeated estimates of the same pitch need a fresh acoustic attack.
    merged = legato.smooth(retained[::-1], y, tuning)
    sounding = []
    result = []
    for h in merged:
        sounding = [n for n in sounding if n.end > h.start]
        if (
            h.confidence < 0.49
            and any(
                h.pitch - n.pitch in {12, 19, 24, 28, 31, 34, 36, 38, 40}
                and n.confidence > h.confidence + 0.22
                and n.start < h.start - 0.1
                and n.end > h.end + 0.1
                for n in sounding
            )
            and not legato.attack(y, h.start, tuning * 2 ** ((h.pitch - 69) / 12))
        ):
            continue
        result.append(h)
        sounding.append(h)
    return result


def quartet(hits, tracks, y, tuning, stereo, centers):
    """Use sustained neighbours as soft register evidence even between attacks."""
    rank = {}
    sounding = []
    ordered = sorted(hits, key=lambda h: h.start)
    j = 0
    for h in ordered:
        # Count near-future attacks within a brief sustained span. An entry
        # below two continuing lines is unlikely to be the top voice.
        while j < len(ordered) and ordered[j].start < h.start + 0.22:
            sounding.append(ordered[j])
            j += 1
        sounding = [n for n in sounding if n.end > h.start]
        neighbour = [
            n.pitch
            for n in sounding
            if n is not h and min(n.end, h.end) - max(n.start, h.start) > 0.08 and n.confidence > 0.42
        ]
        rank[id(h)] = sum(p > h.pitch for p in neighbour), sum(p < h.pitch for p in neighbour)
    indices = {t.id: i for i, t in enumerate(tracks)}

    def context(part, h, color):
        high, low = rank[id(h)]
        i = indices[part.id]
        # Treat rank as a soft constraint. Leave crossings possible when the
        # stereo position or phrase trajectory identifies another voice.
        outside = max(0, high - i) + max(0, low - (len(tracks) - i - 1))
        return 0.56 * outside

    return phrases.assign(hits, tracks, y, tuning, stereo, centers=centers, prior=context)


def melody(hits, y, tuning, stereo):
    """Look for a sustained, coherent solo line while allowing piano-only gaps.

    Keep several interpretations of an ambiguous entrance until later attacks
    distinguish the moving solo from a held or decaying keyboard chord.
    """
    paths = [(0.0, None, ())]
    choices = []
    for group in lines.clusters(hits):
        if len(paths[0][2]) >= 6:
            winner = paths[0][2][0]
            choices.append(winner)
            paths = [
                (cost - paths[0][0], last, plan[1:]) for cost, last, plan in paths if plan[0] == winner
            ]
        colors = [lines.features(h, y, tuning, stereo) for h in group]
        options = []
        for cost, last, plan in paths:
            options.append((cost, last, (*plan, None)))
            for i, (h, color) in enumerate(zip(group, colors, strict=True)):
                if not 55 <= h.pitch <= 103 or h.end - h.start < 0.115 or color.sustain < 0.48:
                    continue
                continuity = 0
                if last:
                    prior, shade = last
                    gap = h.start - prior.end
                    if gap < -0.08:
                        continue
                    if gap < 0.6:
                        continuity = (
                            0.14
                            - 0.018 * abs(prior.pitch - h.pitch)
                            - 0.32 * abs(shade.pan - color.pan)
                        )
                quality = color.sustain + 0.09 * color.brightness - 0.07 * i + continuity
                options.append((cost + 0.71 - quality, (h, color), (*plan, id(h))))
        paths = sorted(options, key=lambda p: p[0])[:6]
    selected = set(choices + list(paths[0][2]))
    solo = []
    piano = []
    for h in sorted(hits, key=lambda n: n.start):
        if id(h) in selected:
            if solo and solo[-1].end > h.start:
                solo[-1].end = h.start
            solo.append(replace(h, track="vn1", confidence=0.81 * h.confidence))
        else:
            piano.append(h)
    return sorted(solo + keyboard.hands(piano), key=lambda h: (h.start, h.pitch))
