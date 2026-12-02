from utils import clamp


def test_lower_boundary_preserved():
    assert clamp(0, 0, 10) == 0


def test_upper_boundary_preserved():
    assert clamp(10, 0, 10) == 10


def test_below_range():
    assert clamp(-5, 0, 10) == 0


def test_above_range():
    assert clamp(99, 0, 10) == 10


def test_inside_range():
    assert clamp(5, 0, 10) == 5


def test_floats():
    assert clamp(0.5, 0.0, 1.0) == 0.5
    assert clamp(1.5, 0.0, 1.0) == 1.0
