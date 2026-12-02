def clamp(value, lo, hi):
    """Constrain value to the inclusive range [lo, hi]."""
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value
