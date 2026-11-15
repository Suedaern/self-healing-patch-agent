import pipes


def build_command(args):
    return " ".join(pipes.quote(arg) for arg in args)
