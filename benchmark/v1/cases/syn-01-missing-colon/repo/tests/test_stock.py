from inventory.stock import restock, total_units


def test_total_units():
    assert total_units([("bolt", 3), ("nut", 4)]) == 7


def test_restock():
    assert restock([("bolt", 1)], "bolt", 5) == [("bolt", 6)]
