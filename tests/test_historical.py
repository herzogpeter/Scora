"""Historical comparisons respect spelling, figure evidence and phrase breaks."""

import pytest

from server.music import Bar, Note, Project
from server.rules import evaluate
from server.study import study


def bar(voice, bass="C3", v1="R", v2="R", figures=None):
    def line(text):
        pitches = text.split()
        return [Note(p=p, d=16 // len(pitches)) for p in pitches]

    return Bar(parts=[line(text) for text in (voice, v1, v2, bass)], figures=figures or {})


def flags(rule, *bars, key="C major"):
    score = Project(
        id="study",
        title="Rule example",
        key=key,
        meter="4/4",
        tuning=415,
        bpm=60,
        duration=len(bars) * 4,
        starts=[i * 4 for i in range(len(bars) + 1)],
        bars=list(bars),
    )
    result = evaluate(score)
    assert result["rules"][rule]["locator"] and result["rules"][rule]["url"].startswith("https://")
    return [f for f in result["flags"] if f["rule"] == rule]


def test_sung_augmented_fourth_across_barline():
    (issue,) = flags("vocal_fourth", bar("F4"), bar("B4"))
    assert (issue["bar"], issue["tick"], issue["voices"]) == (1, 0, [0])
    assert flags("vocal_fourth", bar("B4 F4"))
    assert not flags("vocal_fourth", bar("F4 Cb5"))  # Diminished fifth
    assert not flags("vocal_fourth", bar("F4 R B4 B4"))
    assert not flags("vocal_fourth", bar("C4", v1="F4 B4"))


def test_ninth_follows_only_the_voice_above_a_stationary_bass():
    (issue,) = flags("ninth", bar("E4", v1="D4", figures={8: "9"}), bar("G4", v1="E4"))
    assert (issue["bar"], issue["tick"], issue["voices"]) == (0, 8, [1, 3])
    assert flags("ninth", bar("Db4 E4", figures={0: "b9"}))
    assert not flags("ninth", bar("D4 C4", figures={0: "9"}))
    assert not flags("ninth", bar("D4 E4", bass="C3 A2", figures={0: "9"}))
    assert not flags("ninth", bar("D4 R", figures={0: "9"}))
    assert not flags("ninth", bar("D4", figures={0: "9"}))
    assert not flags("ninth", bar("D4 E4", figures={0: "b9"}))
    assert not flags("ninth", bar("D3 E3", figures={0: "9"}))


@pytest.mark.parametrize(
    "third, fifth, bass, key",
    [("C#", "E4", "A2", "D minor"), ("B", "D4", "G2", "C minor")],
)
def test_raised_third_depends_on_signature_and_inversion(third, fifth, bass, key):
    triad = bar(third + "5", bass, fifth, third + "4")
    (issue,) = flags("doubled_third", triad, key=key)
    assert issue["voices"] == [0, 2, 3]
    assert not flags("doubled_third", triad, key=key.replace("minor", "major"))
    triad.figures[0] = "6"
    assert not flags("doubled_third", triad, key=key)
    assert not flags("doubled_third", bar(third + "5", bass, "R", third + "4"), key=key)


def test_unedited_study_preserves_six_diagnostic_findings():
    assert [f["rule"] for f in evaluate(study())["flags"]] == [
        "parallel",
        "figures",
        "dissonance",
        "dissonance",
        "leading",
        "cadence",
    ]
