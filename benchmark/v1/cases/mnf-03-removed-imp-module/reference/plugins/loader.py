import importlib.util


def load_value(path, name):
    spec = importlib.util.spec_from_file_location("plugin", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)
