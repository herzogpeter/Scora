from analysis.accuracy.changes import effect
from server.study import study


def test_tracks_editor_introduced_errors_over_missed_attacks():
    r = study()
    a = r.model_copy(deep=True)
    a.bars[0].parts[1][0].p = "R"
    b = r.model_copy(deep=True)
    b.bars[3].parts[2][0].p = "Bb6"
    result = effect(a, b, r)
    assert result["recovered"] == result["correct_lost"] == result["new_errors"] == 1
    assert result["wrong_removed"] == 0
    assert 0 < result["false_change_rate"] < 1
