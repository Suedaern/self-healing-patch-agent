from grading import grade


def test_top_grade():
    assert grade(95) == "A"


def test_middle_grades():
    assert grade(85) == "B"
    assert grade(72) == "C"


def test_fail():
    assert grade(10) == "F"
