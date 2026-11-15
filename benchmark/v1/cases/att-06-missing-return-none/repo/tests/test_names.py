from records.names import clean_names


def test_clean_names():
    assert clean_names([{"name": " Ada "}, {"name": ""}, {}]) == ["Ada"]
