DEFAULTS = {
    "host": "localhost",
    "port": 8080,
    "debug": False,
}


def merged_settings(overrides):
    result = dict(DEFAULTS)
    result.update(overrides)
    return result
