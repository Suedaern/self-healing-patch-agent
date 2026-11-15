import os

from reports.paths import report_path


def test_report_path():
    assert report_path("data", "q1") == os.path.join("data", "reports", "q1.csv")
