"""A small example project for the local task flow: one function has a bug, and its test shows it."""


def add(a, b):
    """The sum of a and b."""
    return a - b


def mean(values):
    """The arithmetic mean of a non-empty list of numbers."""
    return sum(values) / len(values)
