FLAGS = {"dark_mode": True, "beta": False}


def feature_enabled(name, flags=FLAGS):
    if name in flags:
        return flags[name]
    return False
