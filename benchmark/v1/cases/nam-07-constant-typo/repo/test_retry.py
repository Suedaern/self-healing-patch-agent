from retry import should_retry


def test_should_retry():
    assert should_retry(2) is True
    assert should_retry(3) is False
