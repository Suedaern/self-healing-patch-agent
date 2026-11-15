from helpers import clamp


def set_volume(level):
    return clamp(level, 0, 100)
