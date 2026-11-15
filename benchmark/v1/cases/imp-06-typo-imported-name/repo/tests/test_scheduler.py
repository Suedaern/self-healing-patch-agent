from timeutils.scheduler import total_minutes


def test_total_minutes():
    assert total_minutes(["1h30m", "45m", "2h"]) == 255
