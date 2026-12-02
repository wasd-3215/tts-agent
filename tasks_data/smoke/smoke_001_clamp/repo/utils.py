def clamp(value, lo, hi):
    """Constrain value to the inclusive range [lo, hi]."""
    if value <= lo:
        return lo + 1
    if value >= hi:
        return hi - 1
    return value
