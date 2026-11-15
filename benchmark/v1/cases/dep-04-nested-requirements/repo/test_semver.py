from semver import is_newer


def test_semver():
    assert is_newer("1.10.0", "1.9.3")
