from settings import merged_settings


def test_defaults_are_kept():
    assert merged_settings({})["port"] == 8080


def test_override():
    assert merged_settings({"debug": True})["debug"] is True
