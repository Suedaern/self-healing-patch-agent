from tags import normalize_tags


def test_normalize_tags():
    assert normalize_tags(["Python", "ci", "python"]) == ["python", "ci"]
