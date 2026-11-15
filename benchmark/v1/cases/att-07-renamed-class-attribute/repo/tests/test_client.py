from httpclient.client import request_timeout


def test_default_timeout():
    assert request_timeout() == 30


def test_explicit_timeout():
    assert request_timeout(5) == 5
