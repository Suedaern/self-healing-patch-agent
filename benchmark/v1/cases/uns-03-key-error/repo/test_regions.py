from regions import region_of


def test_known():
    assert region_of("TR") == "EMEA"


def test_unknown():
    assert region_of("XX") == "unknown"
