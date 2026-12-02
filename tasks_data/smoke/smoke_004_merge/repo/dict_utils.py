def merge_dicts(a, b):
    """Recursively merge dict b into dict a, returning the merged result."""
    for k, v in b.items():
        a[k] = v
    return a
