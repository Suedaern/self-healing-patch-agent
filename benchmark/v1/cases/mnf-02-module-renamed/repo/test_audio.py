from audio import set_volume


def test_clamps():
    assert set_volume(150) == 100
    assert set_volume(-5) == 0
    assert set_volume(42) == 42
