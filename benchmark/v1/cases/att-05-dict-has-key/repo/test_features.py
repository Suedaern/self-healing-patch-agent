from features import feature_enabled


def test_known_flag():
    assert feature_enabled("dark_mode") is True


def test_unknown_flag():
    assert feature_enabled("nope") is False
