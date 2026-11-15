import imp


def load_value(path, name):
    module = imp.load_source("plugin", str(path))
    return getattr(module, name)
