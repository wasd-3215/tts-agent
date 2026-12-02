import pytest

from math_utils import fib


def test_base_cases():
    assert fib(0) == 0
    assert fib(1) == 1


def test_small_values():
    assert fib(2) == 1
    assert fib(3) == 2
    assert fib(5) == 5
    assert fib(10) == 55


def test_negative_raises():
    with pytest.raises(ValueError):
        fib(-1)
