from labels import label


def test_label():
    assert label("issues", 3) == "issues (3)"
