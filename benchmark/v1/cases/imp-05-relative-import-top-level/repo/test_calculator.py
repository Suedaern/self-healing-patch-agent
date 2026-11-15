from calculator import evaluate


def test_evaluate():
    assert evaluate(6, "*", 7) == 42
    assert evaluate(6, "-", 7) == -1
