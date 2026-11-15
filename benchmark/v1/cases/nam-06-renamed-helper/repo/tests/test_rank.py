from scoring.rank import score


def test_score():
    assert score(50) == 0.5
    assert score(1, 3) == 0.333
