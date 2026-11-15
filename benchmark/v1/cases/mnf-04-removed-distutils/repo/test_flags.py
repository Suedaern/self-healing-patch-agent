import pytest

from flags import parse_flag


def test_truthy():
    assert parse_flag("yes") is True
    assert parse_flag("On") is True


def test_falsy():
    assert parse_flag("0") is False


def test_invalid():
    with pytest.raises(ValueError):
        parse_flag("maybe")
