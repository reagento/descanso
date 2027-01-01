"""Passing values of keys to arguments."""

import pytest

from descanso.orm import KeyArgument, NonPositiveLimitError, batch, single


def test_batch():
    keys = batch("ids", size=2)

    chunks = keys.chunks([3, 1, 3, 2])

    assert chunks == [[3, 1], [2]]
    assert keys.value(chunks[0]) == [3, 1]


def test_batch_without_size():
    assert batch("ids").chunks([3, 1, 3, 2]) == [[3, 1, 2]]


def test_single():
    keys = single("id")

    chunks = keys.chunks([3, 1, 3])

    assert chunks == [[3], [1]]
    assert keys.value(chunks[0]) == 3


def test_no_values():
    assert batch("ids").chunks([]) == []


def test_non_positive_size():
    with pytest.raises(NonPositiveLimitError):
        batch("ids", size=0)


def test_single_argument_takes_one_value():
    assert KeyArgument("id", single=True).chunks([3, 1]) == [[3], [1]]


def test_size_is_not_integer():
    with pytest.raises(NonPositiveLimitError):
        batch("ids", size=1.5)  # type: ignore[arg-type]


def test_non_positive_size_of_argument():
    with pytest.raises(NonPositiveLimitError):
        KeyArgument("ids", size=-1)
