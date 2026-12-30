"""Binding arguments of client methods and building them."""

from collections.abc import Mapping
from inspect import signature

import pytest

from descanso.orm import (
    DuplicateArgumentError,
    UnknownArgumentError,
    VariadicArgumentsError,
)
from descanso.orm.core.fetch.arguments import CallBuilder, CallSignature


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


def test_arguments_of_method():
    builder = CallBuilder("search", CallSignature(signature(search)))

    assert builder.call({"body": 1}) == ([], {"body": 1, "include": ""})


def pack(ids: list[int], **page: object) -> Mapping[str, object]:
    return {"body": {"ids": ids, **page}}


def test_build_kwargs():
    builder = CallBuilder("search", CallSignature(signature(search)), pack)

    call = builder.call({"ids": [1], "offset": 0, "include": "all"})

    assert call == ([], {"body": {"ids": [1], "offset": 0}, "include": "all"})


def test_build_kwargs_inputs():
    builder = CallBuilder("search", CallSignature(signature(search)), pack)

    assert builder.inputs.accepts("ids")
    assert builder.inputs.defaults() == {}


def repeat(body: object) -> Mapping[str, object]:
    return {"body": body}


def test_built_argument_passed_directly():
    builder = CallBuilder("search", CallSignature(signature(search)), repeat)

    with pytest.raises(DuplicateArgumentError) as error:
        builder.call({"body": 1})

    assert error.value.argument == "body"


def unknown(ids: list[int]) -> Mapping[str, object]:
    return {"filters": ids}


def test_unknown_built_argument():
    builder = CallBuilder("search", CallSignature(signature(search)), unknown)

    with pytest.raises(UnknownArgumentError) as error:
        builder.call({"ids": [1]})

    assert error.value.argument == "filters"


def only_ids(ids: list[int]) -> Mapping[str, object]:
    return {"body": ids}


def test_unused_argument():
    builder = CallBuilder("search", CallSignature(signature(search)), only_ids)

    with pytest.raises(UnknownArgumentError) as error:
        builder.call({"ids": [1], "offset": 0})

    assert error.value.argument == "offset"


def search_with_options(body: object, **options: object) -> None:
    """Method accepting any options."""


def test_build_kwargs_gets_page_of_method_with_options():
    method = CallSignature(signature(search_with_options))
    builder = CallBuilder("search", method, pack)

    call = builder.call({"ids": [1], "offset": 0})

    assert call == ([], {"body": {"ids": [1], "offset": 0}})


def pack_positional(ids: list[int], /) -> Mapping[str, object]:
    return {"body": ids}


def test_positional_build_kwargs():
    method = CallSignature(signature(search))
    builder = CallBuilder("search", method, pack_positional)

    assert builder.call({"ids": [1]}) == ([], {"body": [1], "include": ""})


def with_states(ids: list[int], states: list[str] = ["published"]) -> None:  # noqa: B006
    """Method with a mutable default."""


class Filter(str):  # noqa: SLOT000
    """String with an attribute changing the filter."""

    include_archived = False


def with_filter(ids: list[int], name: Filter = Filter("a")) -> None:  # noqa: B008
    """Method with a default of a subclass of a built-in type."""


def test_static_calls():
    assert CallBuilder("search", CallSignature(signature(search))).is_static
    assert not CallBuilder(
        "search", CallSignature(signature(with_states)),
    ).is_static
    assert not CallBuilder(
        "search", CallSignature(signature(search)), pack,
    ).is_static
    assert not CallBuilder(
        "search", CallSignature(signature(with_filter)),
    ).is_static
