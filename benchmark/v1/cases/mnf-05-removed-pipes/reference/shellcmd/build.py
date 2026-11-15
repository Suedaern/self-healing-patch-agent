import shlex


def build_command(args):
    return " ".join(shlex.quote(arg) for arg in args)
