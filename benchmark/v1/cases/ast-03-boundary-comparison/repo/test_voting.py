from voting import can_vote


def test_boundary():
    assert can_vote(18) is True


def test_minor():
    assert can_vote(17) is False
