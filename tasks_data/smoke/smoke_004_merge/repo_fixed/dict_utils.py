import copy


def merge_dicts(a, b):
    """Recursively merge dict b into dict a, returning the merged result."""
    result = copy.deepcopy(a)
    for k, v in b.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = merge_dicts(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result
