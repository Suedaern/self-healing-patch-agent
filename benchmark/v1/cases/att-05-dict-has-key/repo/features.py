FLAGS = {"dark_mode": True, "beta": False}


def feature_enabled(name, flags=FLAGS):
    if flags.has_key(name):
        return flags[name]
    return False
