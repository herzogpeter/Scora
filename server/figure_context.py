"""Conservative continuo reduction. No candidate is independent score evidence."""

from .music import LETTERS, degree, grid, infer_figure, intervals, midi, offsets, signature


def _step(a, b):
    return "R" not in (a, b) and abs(degree(b) - degree(a)) == 1 and abs(midi(b) - midi(a)) in (1, 2)


def _short_motion(row, i):
    """An approach and exit by step through a passing or neighboring note."""
    if not i or i + 1 >= len(row) or not _step(row[i - 1], row[i]):
        return False
    end = next((j for j in range(i + 1, min(i + 3, len(row))) if row[j] != row[i]), None)
    return end is not None and _step(row[i], row[end])


def _third(bass, key):
    """Spell a prospective major third relative to the signature."""
    letter = LETTERS[(degree(bass) + 2) % 7]
    alter = (midi(bass) + 4 - midi(letter + "4") + 6) % 12 - 6
    if abs(alter) > 1:
        return ""
    accidental = {-1: "b", 0: "n", 1: "#"}[alter]
    return "3" if accidental == signature(key).get(letter, "n") else accidental + "3"


def _resolutions(rows, i):
    """Distinguish prepared suspensions from other downward resolutions."""
    bass = rows[3]
    for v, row in enumerate(rows[:3]):
        pitch = row[i]
        if pitch == "R" or midi(pitch) <= midi(bass[i]):
            continue
        span = degree(pitch) - degree(bass[i])
        interval = {1: 9, 3: 4, 6: 7}.get(span % 7)
        if not interval or (interval == 9 and span < 8):
            continue
        for j in range(i + 1, len(row)):
            if bass[j] != bass[i]:
                break
            if row[j] == pitch:
                continue
            if _step(pitch, row[j]) and midi(row[j]) < midi(pitch):
                prepared = (
                    i > 0
                    and row[i - 1] == pitch
                    and bass[i - 1] != "R"
                    and (midi(pitch) - midi(bass[i - 1])) % 12 in (0, 3, 4, 7, 8, 9)
                )
                yield v, j, interval, prepared
            break


def describe(bars, key, index):
    """Explain editable figure candidates at zero-based offsets in a single bar.

    Use adjacent bars for preparations, passing motions, and delayed resolutions.
    Explicit figures are deliberately never used to generate the candidates.
    """
    bar = bars[index]
    before = grid(bars[index - 1]) if index else [[]] * 4
    after = grid(bars[index + 1]) if index + 1 < len(bars) else [[]] * 4
    rows = [p + q + r for p, q, r in zip(before, grid(bar), after)]
    left = len(before[3])
    right = len(rows[3]) - len(after[3])
    bass = rows[3]
    events = {}
    # A held bass can support a second harmony. Require multiple changed
    # parts on a beat to avoid treating every flourish as a new chord.
    attacks = {left + t for t, n in offsets(bar.parts[3]) if n.p != "R"}
    changes = {
        j
        for j in range(left + 4, right, 4)
        if bass[j] != "R" and sum(r[j] != r[j - 1] and r[j] != "R" for r in rows[:3]) >= 2
    }
    resolutions = {}
    prior = {t for t, n in offsets(bars[index - 1].parts[3]) if n.p != "R"} if index else set()
    for i in sorted(prior | attacks | changes):
        for v, j, n, prepared in _resolutions(rows, i):
            if left <= j < right:
                resolutions.setdefault(j, []).append(n)
            if i >= left and prepared:
                events[i] = ("suspension", f"Prepared {n}–{n - 1} in part {v + 1} over a held bass.")
    tonic = midi(key.split()[0] + "4") % 12
    result = []
    for i in sorted(attacks | changes | set(resolutions)):
        t = i - left
        note = bass[i]
        upper = [r[i] for r in rows[:3]]
        literal = infer_figure(note, upper, key)
        actual = intervals(note, upper, key)
        stack = "/".join(a + str(n) for n in sorted(actual, reverse=True) for a in sorted(actual[n]))
        alternatives = [literal, stack]
        kind, reason = events.get(
            i,
            (
                "bass",
                "Written intervals above a bass attack."
                if i in attacks
                else "Several upper parts change over the held bass.",
            ),
        )
        weak = t % 4 != 0 and not (right - left == 12 and t == 6)
        if weak and kind != "suspension" and i not in resolutions:
            for v, r in enumerate(rows[:3]):
                if _short_motion(r, i) and (midi(r[i]) - midi(note)) % 12 in (1, 2, 5, 6, 10, 11):
                    upper[v] = "R"
                    kind, reason = (
                        "passing-tone",
                        "A short dissonant step is omitted from the reduction.",
                    )
        figure = infer_figure(note, upper, key)
        if i in resolutions:
            kind, reason = "resolution", "Stepwise resolution over the same bass."
            if 9 in resolutions[i] and actual.get(8) == {""}:
                figure = "8/" + figure if figure else "8"
        elif weak and _short_motion(bass, i) and kind != "suspension":
            figure = ""
            kind, reason = "passing-bass", "A weak passing bass can be left unfigured."
        following = next((n for n in bass[i + 1 :] if n != note), "R")
        if following != "R" and midi(following) % 12 == tonic and kind == "bass":
            motion = midi(following) - midi(note)
            if motion in (-7, 5):
                kind, reason = "cadence", "Dominant to tonic. Check the major third before arrival."
                if not {4, 6} <= actual.keys():
                    alternatives.append(_third(note, key))
            elif motion == 1:
                kind, reason = "leading-note", "A rising leading bass can support a sixth."
                alternatives.append("6")
        choices = list(dict.fromkeys(a for a in alternatives if a and a != figure))
        result.append(dict(tick=t, figure=figure, alternatives=choices, kind=kind, reason=reason))
    return result


def contextual_suggestions(bars, key, index):
    return {r["tick"]: r["figure"] for r in describe(bars, key, index) if r["figure"]}


def populate(bars, key):
    """Fill fresh transcription bars only. An explicitly empty edit is binding."""
    for i, b in enumerate(bars):
        if not b.figures and not b.figures_edited and b.source_measure is None:
            b.figures = contextual_suggestions(bars, key, i)
