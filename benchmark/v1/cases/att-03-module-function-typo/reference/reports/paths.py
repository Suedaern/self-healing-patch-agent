import os


def report_path(root, name):
    return os.path.join(root, "reports", f"{name}.csv")
