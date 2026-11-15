from distutils.util import strtobool


def parse_flag(value):
    return bool(strtobool(value))
