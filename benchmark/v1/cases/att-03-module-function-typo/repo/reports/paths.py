import os


def report_path(root, name):
    return os.path.joinn(root, "reports", f"{name}.csv")
