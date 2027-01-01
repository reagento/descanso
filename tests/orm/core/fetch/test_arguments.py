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


def search(body: object, include: str = "") -> None:
    """Method receiving filters packed into one argument."""


def variadic(*ids: int) -> None:
    """Method with variadic positional arguments."""


def test_passed_arguments_and_keywords():
    call = CallSignature(signature(by_ids))

    arguments = call.bind([[1]], {"active": True})

    assert arguments == {"ids": [1], "active": True}


def test_defaults():
    assert CallSignature(signature(by_ids)).defaults() == {"tenant": "public"}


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


def keywords(body: object, **options: object) -> None:
    """Method accepting any keyword arguments."""


def test_accepted_names():
    assert CallSignature(signature(search)).accepts("include")
    assert not CallSignature(signature(search)).accepts("ids")
    assert CallSignature(signature(keywords)).accepts("ids")
