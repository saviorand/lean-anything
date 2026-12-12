"""A small module for lean-anything's selftest."""


def clamp(x: int, lo: int, hi: int) -> int:
    """x, limited to the range from lo to hi."""
    if lo > hi:
        raise ValueError("lo must not be greater than hi")
    return max(lo, min(x, hi))


def describe(n: int) -> str:
    """A word for the sign of n."""
    if n < 0:
        return "negative"
    if n == 0:
        return "zero"
    return "positive"
