"""Binding arguments of client methods."""

from inspect import signature

import pytest

from descanso.orm import VariadicArgumentsError
from descanso.orm.core.fetch.arguments import CallSignature


def by_ids(
    ids: list[int],
    /,
    tenant: str = "public",
    **filters: object,
) -> None:
    """Method of a client without the client parameter."""


def variadic(*ids: int) -> None:
    """Method with variadic positional arguments."""


def test_defaults_and_keywords():
    call = CallSignature(signature(by_ids))

    arguments = call.bind([[1]], {"active": True})

    assert arguments == {"ids": [1], "tenant": "public", "active": True}


def test_positional_only_are_passed_by_position():
    call = CallSignature(signature(by_ids))

    args, kwargs = call.split({"ids": [1], "tenant": "x"})

    assert (args, kwargs) == ([[1]], {"tenant": "x"})


def test_positional_only_are_bound_by_name():
    call = CallSignature(signature(by_ids))

    assert call.bind([], {"ids": [2]})["ids"] == [2]


def test_variadic_arguments():
    call = CallSignature(signature(variadic))

    with pytest.raises(VariadicArgumentsError):
        call.bind([1, 2], {})
