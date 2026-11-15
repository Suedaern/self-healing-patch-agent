from .ops import add, mul, sub

OPERATIONS = {"+": add, "-": sub, "*": mul}


def evaluate(a, op, b):
    return OPERATIONS[op](a, b)
