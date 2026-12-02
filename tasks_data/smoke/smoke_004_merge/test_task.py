from dict_utils import merge_dicts


def test_flat_merge():
    assert merge_dicts({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_override_scalar():
    assert merge_dicts({"a": 1}, {"a": 2}) == {"a": 2}


def test_nested_merge_not_overwrite():
    assert merge_dicts({"x": {"p": 1, "q": 2}}, {"x": {"q": 3, "r": 4}}) == \
        {"x": {"p": 1, "q": 3, "r": 4}}


def test_inputs_not_mutated():
    a, b = {"x": {"p": 1}}, {"x": {"q": 2}}
    merge_dicts(a, b)
    assert a == {"x": {"p": 1}}
    assert b == {"x": {"q": 2}}


def test_deep_nested():
    assert merge_dicts({"a": {"b": {"c": 1}}}, {"a": {"b": {"d": 2}}}) == \
        {"a": {"b": {"c": 1, "d": 2}}}
